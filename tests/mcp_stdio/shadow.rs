//! Observe shadow trees through page scripts and the public stdio client.
use super::Client;
use serde_json::{json, Value};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

async fn run(script: &str, expected: Value) -> Value {
    run_page("<x-panel>Light</x-panel>", script, expected).await
}

async fn run_page(markup: &str, script: &str, expected: Value) -> Value {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/", listener.local_addr().unwrap());
    let reply = format!(
        "HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n\
         <!doctype html><body>{markup}<output></output><script>\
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
async fn parsed_shadow_roots_scope_nested_content_and_distribute_light_children() {
    run_page(
        concat!(
            "<x-panel><span slot=title>Light</span>",
            "<template shadowrootmode=OPEN><slot name=title>Fallback</slot><slot></slot>",
            "<section id=inner><template shadowrootmode=open><b id=deep>Inside</b></template>",
            "Nested light</section></template>Body</x-panel>"
        ),
        r#"
        const root = panel.shadowRoot, inner = root.getElementById("inner");
        const nested = inner.shadowRoot, deep = nested.getElementById("deep");
        const [title, body] = root.querySelectorAll("slot");
        return [
            root instanceof ShadowRoot && root.host === panel && root.mode === "open",
            nested instanceof ShadowRoot && nested.host === inner && nested.mode === "open",
            deep.isConnected && deep.getRootNode() === nested && deep.getRootNode({composed:true}) === document,
            document.getElementById("inner") === null && root.getElementById("deep") === null,
            panel.querySelector("template") === null && root.querySelector("template") === null,
            panel.childNodes.length, panel.textContent, inner.textContent, deep.textContent,
            panel.firstChild.assignedSlot === title && title.assignedElements()[0] === panel.firstChild,
            body.assignedNodes()[0] === panel.lastChild && panel.lastChild.parentNode === panel,
            panel.cloneNode(true).shadowRoot === null
        ];
        "#,
        json!([true, true, true, true, true, 2, "LightBody", "Nested light", "Inside", true, true, true]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn parsed_closed_root_hides_its_contents_and_slot_from_the_document() {
    run_page(
        concat!(
            "<x-panel><template shadowrootmode=closed><button id=private>Inside</button>",
            "<slot></slot></template><span>Light</span></x-panel>"
        ),
        r#"
        const light = panel.firstChild;
        const checks = [
            panel.shadowRoot === null, panel.querySelector("template") === null,
            document.getElementById("private") === null && !panel.querySelector("button"),
            panel.outerHTML, light.assignedSlot === null
        ];
        try { panel.attachShadow({mode:"open"}); } catch (error) { checks.push(error.name); }
        const root = panel.attachShadow({mode:"closed"});
        checks.push(root.host === panel && root.mode === "closed", root.childNodes.length,
            panel.shadowRoot === null, panel.firstChild === light);
        return checks;
        "#,
        json!([
            true,
            true,
            true,
            "<x-panel><span>Light</span></x-panel>",
            true,
            "NotSupportedError",
            true,
            0,
            true,
            true
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn matching_attach_reclaims_the_parsed_root_exactly_once() {
    run_page(
        "<x-panel><template shadowrootmode=open><i>Server</i><b>Copy</b></template>Light</x-panel>",
        r#"
        const root = panel.shadowRoot, first = root.firstChild, last = root.lastChild;
        function failure(mode) {
            try { panel.attachShadow({mode}); return "missing"; } catch (e) { return e.name; }
        }
        const log = [failure("closed"), root.textContent, first.isConnected && last.isConnected];
        const claimed = panel.attachShadow({mode:"open"});
        log.push(root === claimed && panel.shadowRoot === claimed, root.childNodes.length,
            !first.isConnected && first.parentNode === null && first.textContent === "Server",
            !last.isConnected && last.parentNode === null, panel.textContent);
        claimed.append("Client");
        log.push(failure("open"), root.textContent);
        return log;
        "#,
        json!([
            "NotSupportedError",
            "ServerCopy",
            true,
            true,
            0,
            true,
            true,
            "Light",
            "NotSupportedError",
            "Client"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn invalid_duplicate_and_fragment_declarations_remain_templates() {
    run_page(
        concat!(
            "<x-panel><template shadowrootmode=open>First</template>",
            "<template shadowrootmode=closed>Second</template></x-panel>",
            "<button><template shadowrootmode=open>Wrong host</template></button>",
            "<section><template shadowrootmode=other>Wrong mode</template></section>",
            "<template id=stash><template shadowrootmode=open>Stored</template></template>"
        ),
        r#"
        function inert(host) {
            const template = host.firstChild;
            return template instanceof HTMLTemplateElement && template.content.textContent;
        }
        const button = document.querySelector("button"), section = document.querySelector("section");
        const div = document.createElement("div");
        document.body.append(div);
        div.innerHTML = "<template shadowrootmode=open>Inserted</template>";
        return [
            panel.shadowRoot.textContent, inert(panel),
            button.shadowRoot === null && inert(button), section.shadowRoot === null && inert(section),
            inert(document.getElementById("stash").content), div.shadowRoot === null && inert(div)
        ];
        "#,
        json!(["First", "Second", "Wrong host", "Wrong mode", "Stored", "Inserted"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn defining_a_custom_element_upgrades_connected_parsed_shadow_children() {
    run_page(
        concat!(
            "<x-panel><template shadowrootmode=open><x-label>Station</x-label>",
            "<template><x-label>Stored</x-label></template></template></x-panel>"
        ),
        r#"
        const root = panel.shadowRoot, label = root.firstChild, log = [];
        class Label extends HTMLElement {
            constructor() { super(); log.push("upgrade", this === label); }
            connectedCallback() { log.push("connected", this.getRootNode() === root, this.textContent); }
            disconnectedCallback() { log.push("removed"); }
        }
        customElements.define("x-label", Label);
        log.push(label instanceof Label, root.lastChild.content.firstChild instanceof Label);
        panel.attachShadow({mode:"open"});
        log.push(label.isConnected);
        return log;
        "#,
        json!(["upgrade", true, "connected", true, "Station", true, false, "removed", false]),
    )
    .await;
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

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn slotchange_coalesces_edits_and_bubbles_only_inside_the_shadow_tree() {
    super::mutation_observers::check(
        r#"
        const shadow = root.attachShadow({mode:"open"}), log = [];
        shadow.innerHTML = "<div><slot></slot></div>";
        const slot = shadow.querySelector("slot");
        queueMicrotask(() => {
            document.addEventListener("slotchange", () => log.push("document"), true);
            root.addEventListener("slotchange", () => log.push("host"));
            slot.addEventListener("slotchange", event => {
                log.push("slot", event instanceof Event, event.target === slot,
                    event.currentTarget === slot, event.bubbles, event.composed, event.cancelable,
                    slot.assignedNodes().map(node => node.textContent));
            });
            shadow.addEventListener("slotchange", event => {
                const path = event.composedPath();
                log.push("shadow", event.target === slot, event.currentTarget === shadow,
                    path.length === 3 && path[0] === slot && path[2] === shadow);
            });
            root.append("new");
            right.remove();
            root.prepend("first");
            log.push("sync");
            queueMicrotask(() => done(log));
        });
        "#,
        json!([
            "sync",
            "slot",
            true,
            true,
            true,
            true,
            false,
            false,
            ["first", "start", "new"],
            "shadow",
            true,
            true,
            true
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn slotchange_follows_observers_and_reentrant_changes_wait_for_a_new_microtask() {
    super::mutation_observers::check(
        r#"
        const shadow = root.attachShadow({mode:"open"}), log = [];
        shadow.innerHTML = "<slot></slot>";
        const slot = shadow.firstChild;
        queueMicrotask(() => {
            const observer = new MutationObserver(rows => log.push("observer", rows.length));
            observer.observe(root, {childList:true});
            let deliveries = 0;
            slot.addEventListener("slotchange", () => {
                log.push("change", slot.assignedNodes().length);
                if (++deliveries === 1) right.remove();
            });
            root.append("third");
            log.push("sync");
            queueMicrotask(() => {
                log.push("marker");
                queueMicrotask(() => done(log));
            });
        });
        "#,
        json!(["sync", "observer", 1, "change", 3, "marker", "observer", 1, "change", 2]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn slotchange_reaches_both_slots_when_a_child_moves_into_a_closed_tree() {
    super::mutation_observers::check(
        r#"
        const other = document.createElement("section"), log = [];
        document.body.append(other);
        left.slot = "title";
        const open = root.attachShadow({mode:"open"}), closed = other.attachShadow({mode:"closed"});
        open.innerHTML = closed.innerHTML = '<slot name="title"></slot>';
        const source = open.firstChild, destination = closed.firstChild;
        queueMicrotask(() => {
            source.addEventListener("slotchange", () => log.push("source", source.assignedNodes().length));
            closed.addEventListener("slotchange", event => log.push("destination",
                event.target === destination, destination.assignedElements()[0] === left));
            other.addEventListener("slotchange", () => log.push("host"));
            log.push(left.assignedSlot === source);
            other.appendChild(left);
            log.push(left.parentNode === other, left.assignedSlot === null);
            queueMicrotask(() => done(log));
        });
        "#,
        json!([true, true, true, "source", 0, "destination", true, true]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn slotchange_tracks_assignment_names_and_ignores_unrelated_edits() {
    super::mutation_observers::check(
        r#"
        left.slot = "title";
        const shadow = root.attachShadow({mode:"open"}), log = [];
        shadow.innerHTML = '<slot name="title">Fallback</slot><slot name="unused"></slot>';
        const slot = shadow.firstChild;
        queueMicrotask(() => {
            shadow.addEventListener("slotchange", event =>
                log.push(event.target === slot, event.target.assignedElements().length));
            left.firstChild.data = "changed";
            left.append(document.createElement("span"));
            left.setAttribute("data-note", "unrelated");
            left.slot = "title";
            root.append(document.createComment("not assignable"));
            right.remove();
            slot.append("hidden fallback");
            queueMicrotask(() => {
                log.push("rename");
                slot.name = "heading";
                queueMicrotask(() => {
                    log.push("assign");
                    left.slot = "heading";
                    queueMicrotask(() => done(log));
                });
            });
        });
        "#,
        json!(["rename", true, 0, "assign", true, 1]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn slotchange_ignores_failed_edits_and_continues_after_a_listener_exception() {
    super::mutation_observers::check(
        r#"
        const shadow = root.attachShadow({mode:"open"}), log = [];
        shadow.innerHTML = "<slot></slot>";
        const slot = shadow.firstChild;
        queueMicrotask(() => {
            slot.addEventListener("slotchange", () => { throw new Error("listener failed"); });
            slot.addEventListener("slotchange", () => log.push("second"));
            shadow.onslotchange = () => log.push("root");
            log.push(failure(() => root.append(left, root)) !== "none");
            queueMicrotask(() => {
                log.push(slot.assignedNodes().length);
                left.remove();
                queueMicrotask(() => done(log));
            });
        });
        "#,
        json!([true, 2, "second", "root"]),
    )
    .await;
}
