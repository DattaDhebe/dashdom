//! Observe shadow trees through page scripts and the public stdio client.
use super::Client;
use serde_json::{json, Value};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

async fn run(script: &str, expected: Value) -> Value {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/", listener.local_addr().unwrap());
    let reply = format!(
        "HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n\
         <!doctype html><body><x-panel>Light</x-panel><output></output><script>\
         const panel = document.querySelector('x-panel'), output = document.querySelector('output');\
         output.textContent = JSON.stringify((() => {{ {script} }})());</script>"
    );
    let server = tokio::spawn(async move {
        let mut stream = BufReader::new(listener.accept().await.unwrap().0);
        let mut headers = String::new();
        while !headers.ends_with("\r\n\r\n") {
            assert_ne!(stream.read_line(&mut headers).await.unwrap(), 0);
        }
        stream
            .into_inner()
            .write_all(reply.as_bytes())
            .await
            .unwrap();
    });
    let mut client = Client::start(true);
    let page = client.call("dashdom_navigate", json!({"url":url,"javascript":true}));
    server.await.unwrap();
    let log = client.call(
        "dashdom_extract",
        json!({"selector":"output","text_only":true}),
    );
    client.finish();
    let text = log["texts"][0].as_str().unwrap_or_default();
    assert_eq!(
        serde_json::from_str::<Value>(text)
            .unwrap_or_else(|_| panic!("bad log {text:?} in {page}")),
        expected
    );
    page
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn hosts_keep_scoped_trees_and_nested_templates() {
    let page = run(
        r#"
        const root = panel.attachShadow({mode:"open"});
        root.innerHTML = '<div id="inside"><template><b>Hidden</b></template></div>';
        const inside = root.getElementById("inside"), markup = root.innerHTML;
        const inner = inside.attachShadow({mode:"closed"});
        inner.append(inside.firstChild.content.cloneNode(true));
        inner.innerHTML += "<button>Private</button>";
        const button = inner.querySelector("button");
        const checks = [
            root instanceof ShadowRoot && root instanceof DocumentFragment && root === panel.shadowRoot,
            root.host === panel && root.mode === "open" && root.parentNode === null && root.nodeType === 11,
            inner.mode === "closed" && inner.host === inside && inside.shadowRoot === null,
            button.getRootNode() === inner && button.getRootNode({composed:true}) === document,
            inner.contains(button) && !inside.contains(button) && !root.contains(button),
            button.isConnected && inner.isConnected && root.isConnected && button.parentNode === inner,
            !document.getElementById("inside") && !root.querySelector("button") && !button.closest("div"),
            panel.cloneNode(true).shadowRoot === null && panel.outerHTML === "<x-panel>Light</x-panel>",
            markup === '<div id="inside"><template><b>Hidden</b></template></div>' && root.innerHTML === markup,
            inner.textContent === "HiddenPrivate" && root.textContent === "" && panel.textContent === "Light"
        ];
        panel.remove();
        checks.push(!button.isConnected && button.getRootNode({composed:true}) === panel);
        document.body.prepend(panel);
        checks.push(button.isConnected && inner.firstChild.textContent === "Hidden");
        return checks;
        "#,
        json!([true,true,true,true,true,true,true,true,true,true,true,true]),
    ).await;
    assert_eq!(page["elements"], json!([]));
    assert!(!page["text"].as_str().unwrap().contains("Private"));
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn rejects_invalid_hosts_and_cross_tree_cycles_before_mutation() {
    run(
        r#"
        function failure(fn) { try { fn(); return "missing"; } catch(e) { return e.name; } }
        const root = panel.attachShadow({mode:"closed"});
        root.innerHTML = "<section><i>original</i></section>";
        const nested = root.firstChild.attachShadow({mode:"open"});
        return [
            failure(() => new ShadowRoot()),
            failure(() => panel.attachShadow({mode:"open"})),
            failure(() => document.createElement("input").attachShadow({mode:"closed"})),
            failure(() => document.createElement("div").attachShadow({mode:"other"})),
            failure(() => root.cloneNode(true)), failure(() => document.importNode(nested)),
            failure(() => nested.append(panel)),
            failure(() => nested.replaceChildren(document.body)),
            panel.parentNode === document.body && nested.isConnected,
            root.textContent, nested.childNodes.length
        ];
        "#,
        json!([
            "TypeError",
            "NotSupportedError",
            "NotSupportedError",
            "TypeError",
            "NotSupportedError",
            "NotSupportedError",
            "HierarchyRequestError",
            "HierarchyRequestError",
            true,
            "original",
            0
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn slots_redistribute_on_name_and_child_changes_without_reparenting() {
    run(
        r#"
        const root = panel.attachShadow({mode:"open"});
        root.innerHTML = '<slot name="title">None</slot><slot></slot><slot name="title"><b>Fallback</b></slot>';
        const [title, body, duplicate] = root.querySelectorAll("slot");
        const text = panel.firstChild, heading = document.createElement("span");
        heading.slot = "title";
        panel.append(heading, document.createComment("ignored"));
        const checks = [
            title instanceof HTMLSlotElement && title.assignedElements()[0] === heading,
            heading.assignedSlot === title && heading.parentNode === panel && text.assignedSlot === body,
            body.assignedNodes().length === 1 && body.assignedElements().length === 0,
            !duplicate.assignedNodes().length && duplicate.assignedElements({flatten:true})[0].textContent === "Fallback"
        ];
        title.name = "subtitle";
        checks.push(heading.assignedSlot === duplicate && title.assignedNodes({flatten:true})[0].data === "None");
        heading.slot = "";
        checks.push(heading.assignedSlot === body && body.assignedNodes()[1] === heading);
        heading.remove();
        checks.push(!heading.assignedSlot && body.assignedNodes().length === 1);
        return checks;
        "#,
        json!([true,true,true,true,true,true,true]),
    ).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn retargets_events_and_hides_only_the_closed_segment_of_the_path() {
    run(
        r#"
        const outer = panel.attachShadow({mode:"open"});
        outer.innerHTML = "<span>Visible</span>";
        const host = outer.firstChild, inner = host.attachShadow({mode:"closed"});
        inner.innerHTML = "<button>Secret</button><slot></slot>";
        const button = inner.firstChild, slot = inner.lastChild, light = host.firstChild;
        const log = [];
        inner.addEventListener("msg", e => log.push("inside", e.target === button, e.composedPath()[0] === button));
        host.addEventListener("msg", e => log.push("host", e.eventPhase, e.target === host, e.composedPath()[0] === host));
        document.addEventListener("msg", e => log.push("outside", e.target === panel, e.composedPath().includes(outer),
            !e.composedPath().includes(inner), e.detail.x));
        button.dispatchEvent(new Event("msg", {bubbles:true}));
        const event = new CustomEvent("msg", {composed:true, bubbles:true, detail:{x:9}});
        button.dispatchEvent(event);
        log.push(event.target === panel, event.composedPath().length);
        slot.addEventListener("via", e => log.push("slot", e.target === light, e.composedPath().includes(inner)));
        host.addEventListener("via", e => log.push("light", e.target === light, !e.composedPath().includes(slot)));
        light.dispatchEvent(new Event("via", {bubbles:true}));
        log.push(light.assignedSlot === null, slot.assignedNodes()[0] === light);
        return log;
        "#,
        json!(["inside",true,true,"inside",true,true,"host",2,true,true,
            "outside",true,true,true,9,true,0,"slot",true,true,"light",true,true,true,true]),
    ).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn retargets_focus_and_click_and_drops_focus_on_disconnection() {
    run(
        r#"
        const root = panel.attachShadow({mode:"closed"});
        root.innerHTML = "<input><button>OK</button>";
        const [field, button] = root.children, log = [];
        document.addEventListener("focusin", e => log.push("in", e.target === panel));
        panel.addEventListener("focus", e => log.push("focus", e.eventPhase));
        panel.addEventListener("click", e => log.push("click", e.target === panel));
        field.focus();
        panel.replaceChildren("new light children");
        log.push(document.activeElement === panel, root.activeElement === field);
        button.focus();
        log.push(document.activeElement === panel, root.activeElement === button);
        button.click();
        panel.remove();
        document.body.append(panel);
        log.push(document.activeElement === document.body, root.activeElement === null);
        return log;
        "#,
        json!(["focus", 2, "in", true, true, true, true, true, "click", true, true, true]),
    )
    .await;
}
