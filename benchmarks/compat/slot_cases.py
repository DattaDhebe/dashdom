"""Compare slotchange delivery after imperative shadow tree setup."""
from web_api_cases import case


# Leave one promise checkpoint between setup and every listener registration.
DEFAULT = """
    const tree = root.attachShadow({mode:"open"});
    tree.innerHTML = "<slot></slot>";
    const slot = tree.firstChild, log = [];
    await Promise.resolve();
"""


def cases():
    yield case("slot-bulk", [["b", "a"], ["b", "a"], ["a", "b"]], """
        root.replaceChildren();
        left.slot = "a";
        right.slot = "b";
        const tree = root.attachShadow({mode:"open"}), log = [], steps = [];
        tree.innerHTML = '<slot name="a"></slot><slot name="b"></slot>';
        await Promise.resolve();
        tree.onslotchange = e => log.push(e.target.name);
        root.append(right, left);
        await Promise.resolve();
        steps.push(log.splice(0));
        root.replaceChildren();
        await Promise.resolve();
        steps.push(log.splice(0));
        root.innerHTML = '<b slot="a"></b><i slot="b"></i>';
        await Promise.resolve();
        steps.push(log.splice(0));
        return steps;
    """)

    yield case("slot-wrapper", [True, True], """
        const tree = root.attachShadow({mode:"open"}), log = [];
        tree.innerHTML = '<section><slot></slot></section><hr>';
        const group = tree.firstChild, slot = group.firstChild;
        await Promise.resolve();
        slot.onslotchange = () => log.push(left.assignedSlot === slot);
        tree.append(group);
        await Promise.resolve();
        group.append(slot);
        await Promise.resolve();
        return log;
    """)

    yield case("slot-reverse", ["later", "first"], """
        left.slot = "later";
        const tree = root.attachShadow({mode:"open"}), log = [];
        tree.innerHTML = '<slot name="first"></slot><slot name="later"></slot>';
        await Promise.resolve();
        tree.addEventListener("slotchange", event => log.push(event.target.name));
        left.slot = "first";
        await Promise.resolve();
        return log;
    """)

    yield case("slot-server", [True, True, "North", "South"], """
        const tree = left.shadowRoot, slot = tree.querySelector("slot"), values = [];
        await Promise.resolve();
        const log = ["onslotchange" in tree, "onslotchange" in slot];
        tree.onslotchange = () => values.push(slot.assignedNodes()[0].textContent);
        left.textContent = "North";
        await Promise.resolve();
        left.replaceChildren("South");
        await Promise.resolve();
        return [...log, ...values];
    """, markup='<x-board><template shadowrootmode="open"><slot></slot></template></x-board>')

    yield case("slot-board", ["Waiting", "G24 to Kyoto", 1], """
        const tree = root.attachShadow({mode:"open"});
        tree.innerHTML = '<h2>Waiting</h2><slot name="train"></slot>';
        const title = tree.querySelector("h2"), slot = tree.querySelector("slot");
        const row = document.createElement("span");
        row.slot = "train";
        row.textContent = "G24 to Kyoto";
        await Promise.resolve();
        let updates = 0;
        slot.addEventListener("slotchange", () => {
            title.textContent = slot.assignedElements()[0].textContent;
            updates++;
        });
        root.append(row);
        const initial = title.textContent;
        await Promise.resolve();
        return [initial, title.textContent, updates];
    """)

    yield case("slot-transfer", [["now", 0], ["later", 1], ["later", 0]], """
        left.slot = "now";
        const tree = root.attachShadow({mode:"open"}), log = [];
        tree.innerHTML = '<slot name="now"></slot><slot name="later"></slot>';
        await Promise.resolve();
        tree.addEventListener("slotchange", e => {
            log.push([e.target.name, e.target.assignedElements().length]);
        });
        left.slot = "later";
        await Promise.resolve();
        left.remove();
        await Promise.resolve();
        return log;
    """)

    yield case("slot-reorder", [["South", "North"]], """
        left.textContent = "North";
        right.textContent = "South";
    """ + DEFAULT + """
        slot.addEventListener("slotchange", () => {
            log.push(slot.assignedNodes().map(row => row.textContent));
        });
        root.append(left);
        await Promise.resolve();
        return log;
    """)

    yield case("slot-fallback", [["Delayed"], ["On time"]], """
        root.replaceChildren();
    """ + DEFAULT + """
        slot.addEventListener("slotchange", () => {
            log.push(slot.assignedNodes({flatten:true}).map(n => n.textContent));
        });
        const note = document.createElement("i");
        note.textContent = "Delayed";
        slot.append(note);
        await Promise.resolve();
        note.textContent = "Edited";
        await Promise.resolve();
        root.append("On time");
        await Promise.resolve();
        slot.removeChild(note);
        await Promise.resolve();
        return log;
    """)

    yield case("slot-rename", [["west", True], ["north", False]], """
        left.slot = "east";
        right.slot = "west";
        const tree = root.attachShadow({mode:"open"}), log = [];
        tree.innerHTML = '<slot name="east"></slot>';
        const slot = tree.firstChild;
        await Promise.resolve();
        slot.addEventListener("slotchange", () => log.push([slot.name, right.assignedSlot === slot]));
        slot.name = "west";
        await Promise.resolve();
        slot.name = "west";
        await Promise.resolve();
        slot.name = "north";
        await Promise.resolve();
        return log;
    """)

    yield case("slot-coalesce", [0, [True, True, 2]], DEFAULT + """
        slot.addEventListener("slotchange", () => {
            const rows = slot.assignedElements();
            log.push([rows[0] === left, rows[1] === right, rows.length]);
        });
        // Even when the final list equals the initial one, changes were signaled.
        const extra = document.createElement("span");
        left.remove();
        root.append(extra);
        root.insertBefore(left, right);
        extra.remove();
        const immediate = log.length;
        await Promise.resolve();
        return [immediate, ...log];
    """)

    yield case("slot-takeover", [True, 1, 1, True, 2], """
        const tree = root.attachShadow({mode:"open"});
        tree.innerHTML = "<slot></slot><slot></slot>";
        const [first, second] = tree.querySelectorAll("slot");
        const original = left.assignedSlot === first;
        await Promise.resolve();
        let removed = 0, activated = 0;
        first.addEventListener("slotchange", () => removed++);
        second.addEventListener("slotchange", () => activated++);
        first.remove();
        await Promise.resolve();
        return [original, removed, activated, left.assignedSlot === second, second.assignedNodes().length];
    """)

    yield case("slot-insert", [True, 0, 1], """
        const tree = root.attachShadow({mode:"open"});
        const group = document.createElement("section"), slot = document.createElement("slot");
        slot.name = left.slot = "heading";
        group.append(slot);
        await Promise.resolve();
        let changes = 0;
        slot.addEventListener("slotchange", () => changes++);
        tree.append(group);
        const assigned = slot.assignedElements()[0] === left, immediate = changes;
        await Promise.resolve();
        return [assigned, immediate, changes];
    """)

    yield case("slot-filter", [0, 1, "Later"], DEFAULT + """
        slot.addEventListener("slotchange", () => log.push(slot.assignedNodes().length));
        left.textContent = "Nested edit";
        left.setAttribute("title", "Edited");
        root.append(document.createComment("ignored"));
        const other = document.createElement("span");
        other.slot = "missing";
        root.append(other);
        await Promise.resolve();
        const ignored = log.length, text = document.createTextNode("Now");
        root.append(text);
        await Promise.resolve();
        text.data = "Later";
        await Promise.resolve();
        return [ignored, log.length, slot.assignedNodes()[2].data];
    """)

    yield case("slot-observer", ["before", "childList", "slot", "after"], DEFAULT + """
        const observer = new MutationObserver(rows => log.push(rows[0].type));
        observer.observe(root, {childList:true});
        slot.addEventListener("slotchange", () => log.push("slot"));
        Promise.resolve().then(() => log.push("before"));
        root.append("Extra");
        Promise.resolve().then(() => log.push("after"));
        await Promise.resolve();
        observer.disconnect();
        return log;
    """)

    yield case("slot-closed", [["slotchange", True, False, False, 2], [True, True, 3]], """
        const tree = root.attachShadow({mode:"closed"}), log = [];
        tree.innerHTML = "<slot></slot>";
        const slot = tree.firstChild;
        await Promise.resolve();
        slot.addEventListener("slotchange", e => {
            log.push([e.type, e.bubbles, e.cancelable, e.composed, e.eventPhase]);
        });
        tree.addEventListener("slotchange", e => {
            log.push([e.target === slot, e.currentTarget === tree, e.eventPhase]);
        });
        root.addEventListener("slotchange", () => log.push("host"));
        document.addEventListener("slotchange", () => log.push("document"));
        right.remove();
        await Promise.resolve();
        return log;
    """)

    yield case("slot-follow-up", [3, "checkpoint", 4], DEFAULT + """
        slot.addEventListener("slotchange", () => {
            log.push(slot.assignedNodes().length);
            if (log.length === 1) root.append("Second");
        });
        root.append("First");
        await Promise.resolve();
        log.push("checkpoint");
        await Promise.resolve();
        return log;
    """)
