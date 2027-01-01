"""Self-contained local documents. The visible answer is created after all observations."""
import json


def case(name, expected, program, *, markup="<i></i><b></b>"):
    html = """<!doctype html><meta charset="utf-8"><title>Local API check</title>
    <main id="root">""" + markup + """</main><output></output><script>
    function done(value) {
        const output = document.querySelector("output");
        output.textContent = JSON.stringify(value);
        output.id = "done";
    }
    (async () => {
        const root = document.querySelector("main"), left = root.firstChild, right = root.lastChild;
        const thrown = fn => { try { fn(); return "none"; } catch (e) { return e.name; } };
        const rejected = promise => promise.then(() => "resolved", e => e.name);
    """ + program + """
    })().then(done, e => done(["unexpected", e.name]));
    </script>"""
    return dict(id=name, group=name.partition("-")[0], language="en", selector="output#done",
                exact=True, contains=json.dumps(expected, ensure_ascii=False, separators=(",", ":"))), html.encode()


def cases():
    yield case("mutation-batch", [0, 1, 2, True, "childList", True, True, True, True, True], """
        const mid = document.createElement("em"), batches = [];
        const observer = new MutationObserver((rows, self) => batches.push([rows, self]));
        observer.observe(root, {childList:true});
        root.insertBefore(mid, right);
        root.removeChild(mid);
        const sync = batches.length;
        await Promise.resolve();
        const [[a, b], self] = batches[0];
        return [sync, batches.length, batches[0][0].length, self === observer, a.type, a.target === root,
                a.addedNodes.length === 1 && a.addedNodes[0] === mid && !a.removedNodes.length,
                b.removedNodes.length === 1 && b.removedNodes[0] === mid && !b.addedNodes.length,
                a.previousSibling === left && a.nextSibling === right,
                b.previousSibling === left && b.nextSibling === right];
    """)
    yield case("mutation-filter", [2, "attributes", True, "data-state", "draft", "ready"], """
        left.setAttribute("data-state", "draft");
        const observer = new MutationObserver(() => {});
        observer.observe(root, {subtree:true, attributeOldValue:true, attributeFilter:["data-state"]});
        left.setAttribute("data-other", "ignore");
        left.setAttribute("data-state", "ready");
        left.removeAttribute("data-state");
        const rows = observer.takeRecords(), [a, b] = rows;
        return [rows.length, a.type, a.target === left, a.attributeName, a.oldValue, b.oldValue];
    """)
    yield case("mutation-character", [["characterData", 3, "abc", "def"],
                                       ["characterData", 8, "old", "new"]], """
        const text = document.createTextNode("abc"), note = document.createComment("old");
        left.appendChild(text);
        right.appendChild(note);
        const observer = new MutationObserver(() => {});
        observer.observe(root, {subtree:true, characterDataOldValue:true});
        text.data = "def";
        note.data = "new";
        return observer.takeRecords().map(r => [r.type, r.target.nodeType, r.oldValue, r.target.data]);
    """)
    yield case("mutation-drain", [1, True, True, 0, 0], """
        let calls = 0;
        const observer = new MutationObserver(() => ++calls), item = document.createElement("u");
        observer.observe(root, {childList:true});
        root.replaceChild(item, right);
        const rows = observer.takeRecords();
        await Promise.resolve();
        return [rows.length, rows[0].addedNodes[0] === item, rows[0].removedNodes[0] === right,
                observer.takeRecords().length, calls];
    """)
    yield case("mutation-reobserve", ["childList"], """
        const rows = [];
        const observer = new MutationObserver(items => rows.push(...items));
        observer.observe(root, {childList:true});
        root.removeChild(right);
        observer.disconnect();
        observer.observe(root, {attributes:true});
        observer.observe(root, {childList:true});
        root.setAttribute("title", "ignored");
        root.appendChild(right);
        await Promise.resolve();
        return rows.map(row => row.type);
    """)
    yield case("mutation-options", ["TypeError"] * 5, """
        const o = new MutationObserver(() => {});
        return [thrown(() => o.observe(root, {})),
                thrown(() => o.observe(root, {attributes:false, attributeOldValue:true})),
                thrown(() => o.observe(root, {attributes:false, attributeFilter:["title"]})),
                thrown(() => o.observe(root, {characterData:false, characterDataOldValue:true})),
                thrown(() => o.observe(null, {childList:true}))];
    """)
    yield case("mutation-turns", [[1, None], [1, "one"]], """
        const seen = [];
        const observer = new MutationObserver(rows => {
            seen.push([rows.length, rows[0].oldValue]);
            if (seen.length === 1) root.setAttribute("title", "two");
        });
        observer.observe(root, {attributeOldValue:true});
        root.setAttribute("title", "one");
        await Promise.resolve();
        await Promise.resolve();
        return seen;
    """)
    yield case("mutation-document", [1, True, "title", None], """
        const observer = new MutationObserver(() => {});
        observer.observe(document, {subtree:true, attributes:true});
        root.setAttribute("title", "ready");
        const rows = observer.takeRecords();
        observer.disconnect();
        return [rows.length, rows[0].target === root, rows[0].attributeName, rows[0].oldValue];
    """)

    yield case("response-text", [200, True, "", False, True, "café", "TypeError"], """
        const r = new Response("café"), before = r.bodyUsed;
        const first = r.text(), used = r.bodyUsed, again = rejected(r.json());
        return [r.status, r.ok, r.url, before, used, await first, await again];
    """)
    yield case("response-clone", [201, 7, True, False, "TypeError", '{"n":7}', True], """
        const r = new Response('{"n":7}', {status:201}), copy = r.clone();
        const value = await r.json();
        return [copy.status, value.n, r.bodyUsed, copy.bodyUsed, thrown(() => r.clone()),
                await copy.text(), copy.bodyUsed];
    """)
    yield case("response-bad-json", [False, "SyntaxError", True, "TypeError"], """
        const r = new Response("{", {status:422});
        return [r.ok, await rejected(r.json()), r.bodyUsed, await rejected(r.text())];
    """)
    yield case("response-null", [["", "", "SyntaxError", False]] * 2, """
        const result = [];
        for (const r of [new Response(), new Response(null, {status:204})])
            result.push([await r.text(), await r.text(), await rejected(r.json()), r.bodyUsed]);
        return result;
    """)
    yield case("response-empty", ["", True, "TypeError", "TypeError"], """
        const r = new Response("");
        return [await r.text(), r.bodyUsed, await rejected(r.text()), thrown(() => r.clone())];
    """)
    yield case("response-json", [202, "[object Response]", "雪", True, "TypeError"], """
        const r = Response.json({name:"雪"}, {status:202});
        return [r.status, Object.prototype.toString.call(r), (await r.json()).name, r.bodyUsed,
                thrown(() => Response.json(undefined))];
    """)
    yield case("response-params", ["q=A+B&x=%2B", True], """
        const data = new URLSearchParams();
        data.append("q", "A B");
        data.append("x", "+");
        const r = new Response(data);
        data.set("q", "changed");
        return [await r.text(), r.bodyUsed];
    """)
    yield case("response-status", ["RangeError", "RangeError", "TypeError", "TypeError", "TypeError"], """
        return [199, 600, 204, 205, 304].map(status => thrown(() => new Response("x", {status})));
    """)
