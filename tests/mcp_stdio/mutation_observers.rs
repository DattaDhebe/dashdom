//! Mutation records come from edits to the real page in a single script turn.
use super::Client;
use serde_json::{json, Value};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

pub(super) async fn check(script: &str, expected: Value) {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/", listener.local_addr().unwrap());
    let page = format!(
        r#"<!doctype html><main><i data-state="draft">start</i><b>last</b></main><output></output>
        <script>
        const root = document.querySelector("main"), left = root.firstChild, right = root.lastChild;
        const done = value => document.querySelector("output").textContent = JSON.stringify(value);
        const failure = fn => {{ try {{ fn(); return "none"; }} catch (e) {{ return e.name; }} }};
        {script}
        </script>"#
    );
    let server = tokio::spawn(async move {
        let mut stream = BufReader::new(listener.accept().await.unwrap().0);
        let mut request = String::new();
        while !request.ends_with("\r\n\r\n") {
            assert_ne!(stream.read_line(&mut request).await.unwrap(), 0);
        }
        let reply = format!(
            "HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\n\r\n{page}"
        );
        stream
            .into_inner()
            .write_all(reply.as_bytes())
            .await
            .unwrap();
    });
    let mut client = Client::start(true);
    client.call("dashdom_navigate", json!({"url":url}));
    server.await.unwrap();
    let log = client.call(
        "dashdom_extract",
        json!({"selector":"output","text_only":true}),
    );
    client.finish();
    assert_eq!(log["texts"][0], expected.to_string());
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn mutation_observers_batch_filtered_records_and_nested_microtasks() {
    check(
        r#"
        const text = left.firstChild, log = [];
        const observer = new MutationObserver(function (rows, current) {
            log.push([this === observer && current === observer, rows.length,
                ...rows.map(r => [r.type, r.attributeName, r.oldValue])]);
            if (rows.length === 2) text.nodeValue = "nested";
        });
        observer.observe(document, {subtree:true, attributeFilter:["data-state"], characterDataOldValue:true});
        observer.observe(left, {attributeOldValue:true, attributeFilter:["data-state"]});
        Promise.resolve().then(() => log.push("before"));
        left.dataset.skip = "ignored";
        left.dataset.state = "ready";
        text.data = "first";
        log.push("sync");
        queueMicrotask(() => {
            log.push("after");
            queueMicrotask(() => { observer.disconnect(); done(log); });
        });
        "#,
        json!(["sync", "before",
            [true, 2, ["attributes", "data-state", "draft"], ["characterData", null, "start"]],
            "after", [true, 1, ["characterData", null, "first"]]
        ]),
    ).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn mutation_observers_track_moves_fragments_and_replacements() {
    check(
        r#"
        const a = document.createElement("em"), b = document.createElement("strong");
        const fragment = document.createDocumentFragment();
        fragment.append(a, b);
        let calls = 0;
        const obs = new MutationObserver(() => ++calls);
        obs.observe(root, {childList:true, subtree:true});
        obs.observe(fragment, {childList:true});
        root.insertBefore(fragment, right);
        right.appendChild(a);
        b.insertAdjacentHTML("afterend", "<u>third</u><!--note-->");
        root.removeChild(b);
        left.innerHTML = "<small>item</small>";
        left.textContent = "done";
        const rows = obs.takeRecords();
        const [drained, added, removed, moved, html, gone, inner, replaced] = rows;
        root.append("disconnected");
        obs.disconnect();
        queueMicrotask(() => done([
            calls, rows.length, rows.every(r => r instanceof MutationRecord && r.type === "childList"),
            drained.target === fragment && drained.removedNodes.item(1) === b,
            added.target === root && added.addedNodes[0] === a && added.addedNodes.item(2) === null,
            added.previousSibling === left && added.nextSibling === right,
            removed.removedNodes[0] === a && removed.nextSibling === b,
            moved.target === right && moved.addedNodes[0] === a,
            html.addedNodes.length === 2 && html.addedNodes[1].nodeType === 8,
            gone.previousSibling === left && gone.nextSibling === html.addedNodes[0],
            inner.removedNodes[0].data === "start" && inner.addedNodes[0] === replaced.removedNodes[0],
            replaced.addedNodes[0].data, obs.takeRecords().length
        ]));
        "#,
        json!([0, 8, true, true, true, true, true, true, true, true, true, "done", 0]),
    ).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn mutation_observers_scope_subtrees_and_discard_failed_edits() {
    check(
        r#"
        const host = document.createElement("div"), template = document.createElement("template");
        root.append(host, template);
        const shadow = host.attachShadow({mode:"open"});
        const other = new MutationObserver(() => {}), outside = new MutationObserver(() => {});
        const options = {childList:true, subtree:true, attributes:true};
        outside.observe(document, options);
        other.observe(shadow, options);
        other.observe(template.content, options);
        shadow.innerHTML = "<i>shadow</i>";
        shadow.firstChild.id = "inside";
        template.innerHTML = "<b>template</b>";
        const error = failure(() => left.append(root));
        left.removeAttribute("missing");
        const rows = other.takeRecords();
        done([error, outside.takeRecords().length, rows.length, rows[0].target === shadow,
              rows[1].target === shadow.firstChild, rows[2].target === template.content]);
        "#,
        json!(["HierarchyRequestError", 0, 3, true, true, true]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn mutation_observers_release_registration_and_queue_budgets() {
    check(
        r#"
        const create = () => new MutationObserver(() => {});
        const observer = create(), options = {attributes:true};
        const errors = [failure(() => observer.observe(root, {})),
            failure(() => observer.observe(root, {attributes:false, attributeFilter:[]})),
            failure(() => observer.observe(root, {attributeFilter:Array(65).fill("x")}))];
        const group = Array.from({length:128}, create);
        for (const item of group) item.observe(root, options);
        errors.push(failure(() => observer.observe(root, options)));
        for (let i = 0; i < 8; i++) root.setAttribute("title", i);
        errors.push(failure(() => root.setAttribute("title", "overflow")));
        errors.push(root.getAttribute("title"), group[0].takeRecords().length);
        for (const item of group) item.disconnect();
        observer.observe(root, options);
        root.setAttribute("title", "ready");
        done([...errors, observer.takeRecords().length]);
        "#,
        json!([
            "TypeError",
            "TypeError",
            "RangeError",
            "RangeError",
            "RangeError",
            "7",
            8,
            1
        ]),
    )
    .await;
}
