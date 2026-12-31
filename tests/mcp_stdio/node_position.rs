//! Compare live DOM positions through public JavaScript and MCP reads.
use super::keyboard::page;
use serde_json::json;

async fn check(html: &str, expected: &str) {
    let mut client = page(html).await;
    let log = client.call(
        "dashdom_extract",
        json!({"selector":"#log","text_only":true}),
    );
    client.finish();
    assert_eq!(log["texts"][0], expected);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn document_order_follows_moves_across_depths_and_mixed_siblings() {
    check(
        r#"<main><p>A<!--marker--><i>B</i></p><p><b>C</b></p></main><script>
        const main = document.querySelector("main"), [first, second] = main.children;
        const [a, marker, b] = first.childNodes, c = second.firstChild;
        const pos = (left, right) => left.compareDocumentPosition(right);
        const sorted = () => [c, b, a].sort((x, y) =>
            x === y ? 0 : pos(x, y) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1
        ).map(n => n.textContent).join("");
        const log = [pos(document, document), pos(c, c), pos(document, c), pos(c, document),
            pos(first, b), pos(b, first), pos(a, marker), pos(b, marker), pos(first, c), sorted()];
        main.prepend(second);
        log.push(pos(first, c), sorted());
        second.append(b);
        log.push(pos(first, b), pos(second, b), sorted());
        document.getElementById("log").textContent = log.join(" ");
        </script>"#,
        "0 0 20 10 20 10 4 2 4 ABC 2 CAB 2 20 CBA",
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn positions_respect_shadow_template_and_detached_roots() {
    check(
        r#"<div></div><template><b>template</b></template><script>
        const host = document.querySelector("div"), template = document.querySelector("template");
        const root = host.attachShadow({mode:"closed"});
        root.innerHTML = "<i>shadow</i>";
        const shadow = root.firstChild, item = template.content.firstChild;
        const group = document.createDocumentFragment(), other = document.createElement("em");
        const pos = (a, b) => a.compareDocumentPosition(b);
        function separate(a, b) {
            const mask = pos(a, b);
            return (mask === 35 || mask === 37) && mask === pos(a, b) && pos(b, a) === (mask ^ 6);
        }
        const log = [separate(document, shadow), separate(host, root), separate(template, item),
            separate(item, shadow), separate(other, group), pos(root, shadow), pos(template.content, item)];
        group.append(item, other);
        log.push(pos(item, other), pos(other, group), separate(template.content, item));
        host.append(group);
        log.push(pos(document, other), pos(host, item), separate(group, item), separate(shadow, item));
        document.getElementById("log").textContent = log.join(" ");
        </script>"#,
        "true true true true true 20 20 4 10 true 20 20 true true",
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn position_constants_are_read_only_and_comparison_requires_real_nodes() {
    check(
        r#"<script>
        const names = ["DISCONNECTED", "PRECEDING", "FOLLOWING", "CONTAINS",
            "CONTAINED_BY", "IMPLEMENTATION_SPECIFIC"];
        const log = [names.every((name, i) => [Node, Node.prototype].every(target => {
            const d = Object.getOwnPropertyDescriptor(target, "DOCUMENT_POSITION_" + name);
            return d.value === 1 << i && d.enumerable && !d.writable && !d.configurable;
        }))];
        const fake = Object.create(Node.prototype);
        for (const call of [() => document.compareDocumentPosition(),
            () => document.compareDocumentPosition(null),
            () => document.compareDocumentPosition(fake),
            () => fake.compareDocumentPosition(document)]) {
            try { call(); log.push("accepted"); } catch (e) { log.push(e.name); }
        }
        document.getElementById("log").textContent = log.join(" ");
        </script>"#,
        "true TypeError TypeError TypeError TypeError",
    )
    .await;
}
