//! Inline frame documents are visible to page scripts and separate from the agent's DOM.
use super::{control, keyboard::page, mutation_observers::check};
use serde_json::json;

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn hidden_blank_frames_get_distinct_documents_and_stable_views() {
    check(
        r#"
        const frame = document.createElement("iframe");
        const log = [frame instanceof HTMLIFrameElement, frame.contentDocument === null,
            frame.contentWindow === null];
        frame.hidden = true;
        frame.title = "Departure preview";
        frame.src = "about:blank";
        root.append(frame);
        const view = frame.contentWindow, doc = frame.contentDocument;
        const other = document.createElement("iframe");
        root.append(other);
        doc.title = "Southbound";
        const item = doc.createElement("p");
        item.id = "departure";
        item.textContent = "08:25";
        doc.body.append(item);
        done([...log, frame.getAttribute("title"), doc.URL, view !== window,
            view.document === doc, doc.defaultView === view, frame.contentWindow === view,
            frame.contentDocument === doc, other.contentDocument !== doc, other.contentWindow !== view,
            item.ownerDocument === doc, item.getRootNode() === doc, item.isConnected,
            doc.querySelector("title").textContent, view.document.getElementById("departure").textContent,
            document.title, other.contentDocument.title, document.getElementById("departure")]);
        "#,
        json!([
            true, true, true, "Departure preview", "about:blank", true, true, true, true,
            true, true, true, true, true, true, "Southbound", "08:25", "", "", null
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn frame_writes_keep_the_document_and_detach_the_previous_tree_on_reopen() {
    check(
        r#"
        const frame = document.createElement("iframe");
        root.append(frame);
        const doc = frame.contentWindow.document;
        const log = [doc.open() === doc, doc.documentElement, doc.readyState];
        doc.write("<!doctype html><title>", "Board", "</title><body><p id='line'>");
        const first = doc.getElementById("line");
        doc.writeln("North ", 9);
        doc.write("South</p>");
        doc.close();
        const row = doc.getElementById("line"), oldBody = doc.body;
        log.push(doc.readyState, doc.doctype.name, doc.title, first === row, row.textContent,
            frame.contentDocument === doc);
        doc.open();
        log.push(doc.documentElement, row.isConnected, oldBody.ownerDocument === doc,
            row.ownerDocument === doc, row.parentNode === oldBody);
        doc.write("<p id='line'>East</p>");
        doc.close();
        done([...log, frame.contentWindow.document === doc, doc.getElementById("line") !== row,
            doc.getElementById("line").textContent, row.textContent, document.getElementById("line")]);
        "#,
        json!([
            true, null, "loading", "complete", "html", "Board", true, "North 9\nSouth", true,
            null, false, true, true, true, true, true, "East", "North 9\nSouth", null
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn partial_tokens_keep_retained_heads_paragraphs_and_script_edits() {
    check(
        r#"
        const frame = document.createElement("iframe");
        root.append(frame);
        const doc = frame.contentDocument;
        doc.open();
        doc.write("<!doctype html><head><title>North</title>");
        const beforeBody = doc.body === null, head = doc.head;
        head.id = "original";
        doc.write("</head><body id='live'><p>Fish &am");
        const p = doc.querySelector("p");
        p.id = "edited";
        doc.write("p; chips</p>");
        doc.close();
        const log = [beforeBody, doc.head === head, doc.head.id, doc.body.id,
            doc.querySelector("p") === p, p.id, p.textContent];
        doc.open();
        doc.write("<title>Only</title>");
        doc.close();
        done([...log, doc.title, doc.body.textContent]);
        "#,
        json!([
            true,
            true,
            "original",
            "live",
            true,
            "edited",
            "Fish & chips",
            "Only",
            ""
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn blank_insertion_and_close_deliver_load_after_the_document_is_ready() {
    check(
        r##"
        history.replaceState(null, "", "/arrivals/main#today");
        const frame = document.createElement("iframe"), log = [];
        frame.onload = () => log.push("frame " + frame.contentDocument.readyState);
        root.append(frame);
        const doc = frame.contentDocument;
        log.push(doc.compatMode, doc.baseURI === document.URL);
        doc.open();
        log.push(doc.compatMode, doc.readyState, doc.URL === document.URL.split("#")[0],
            doc.baseURI === doc.URL);
        doc.addEventListener("readystatechange", () => log.push("state " + doc.readyState));
        doc.addEventListener("DOMContentLoaded", () => log.push("DOM " + doc.readyState));
        frame.contentWindow.addEventListener("load", () => log.push("window " + doc.readyState));
        doc.write("<!doctype html><a href='details'>Details</a>");
        doc.close();
        log.push(doc.querySelector("a").pathname);
        done(log);
        "##,
        json!([
            "frame complete",
            "BackCompat",
            true,
            "CSS1Compat",
            "loading",
            true,
            true,
            "state interactive",
            "DOM interactive",
            "state complete",
            "window complete",
            "frame complete",
            "/arrivals/details"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn srcdoc_from_markup_and_element_insertion_loads_before_the_parent() {
    let mut client = page(
        r#"<iframe srcdoc="<p>Parser</p>"></iframe><main></main>
        <script>
        const log = document.getElementById("log"), loaded = [];
        const root = document.querySelector("main");
        function watch(frame) {
            frame.onload = () => loaded.push(frame.contentDocument.body.textContent);
        }
        watch(document.querySelector("iframe"));
        root.innerHTML = "<iframe srcdoc='<p>Inner</p>'></iframe>";
        watch(root.firstElementChild);
        root.insertAdjacentHTML("beforeend", "<iframe srcdoc='<p>Adjacent</p>'></iframe>");
        watch(root.lastElementChild);
        const appended = document.createElement("iframe");
        appended.srcdoc = "<p>Appended</p>";
        watch(appended);
        root.append(appended);
        window.addEventListener("load", () => {
            log.textContent = loaded.sort().join(" ");
            log.setAttribute("data-ready", "");
        });
        </script>"#,
    )
    .await;
    client.call(
        "dashdom_wait",
        json!({"selector":"output[data-ready]","timeout_ms":3000}),
    );
    let log = client.call(
        "dashdom_extract",
        json!({"selector":"#log","text_only":true}),
    );
    assert_eq!(log["texts"], json!(["Adjacent Appended Inner Parser"]));
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn inline_choices_dispatch_input_and_change_and_restore_canceled_radio_selection() {
    check(
        r#"
        const frame = document.createElement("iframe");
        root.append(frame);
        const doc = frame.contentDocument, log = [];
        doc.body.innerHTML = "<input type=checkbox><input type=radio name=g checked>" +
            "<input type=radio name=g>";
        const [choice, first, next] = doc.querySelectorAll("input");
        for (const type of ["click", "input", "change"]) {
            doc.addEventListener(type, event => log.push([event.type,
                event.target === choice ? "choice" : "next", event.target.checked]));
            document.addEventListener(type, () => log.push("parent"));
        }
        choice.click();
        next.addEventListener("click", event => event.preventDefault());
        next.click();
        done([log, choice.checked, first.checked, next.checked]);
        "#,
        json!([
            [
                ["click", "choice", true],
                ["input", "choice", true],
                ["change", "choice", true],
                ["click", "next", true]
            ],
            true,
            true,
            false
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn continued_writes_notify_observers_on_retained_frame_descendants() {
    check(
        r#"
        const frame = document.createElement("iframe");
        root.append(frame);
        const doc = frame.contentDocument;
        doc.open();
        doc.write("<!doctype html><body><p>North");
        const paragraph = doc.body.firstChild, text = paragraph.firstChild;
        const outer = new MutationObserver(() => {}), inner = new MutationObserver(() => {});
        const options = {subtree:true, childList:true, characterData:true, characterDataOldValue:true};
        outer.observe(document, options);
        inner.observe(doc.body, options);
        doc.write(" side</p><input>");
        doc.close();
        const records = inner.takeRecords(), [edited, added] = records;
        done([outer.takeRecords().length, records.length, edited?.type, edited?.target === text,
            edited?.oldValue, text.data, added?.type, added?.target === doc.body,
            added?.previousSibling === paragraph, added?.addedNodes[0] === doc.querySelector("input")]);
        "#,
        json!([0, 2, "characterData", true, "North", "North side", "childList", true, true, true]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn reopening_an_inline_document_clears_handlers_on_saved_child_nodes() {
    check(
        r#"
        const frame = document.createElement("iframe");
        root.append(frame);
        const doc = frame.contentDocument;
        doc.body.innerHTML = "<section><button>Old</button></section>";
        const button = doc.querySelector("button");
        let listeners = 0, properties = 0;
        button.addEventListener("click", () => ++listeners);
        button.onclick = () => ++properties;
        button.click();
        const before = [listeners, properties];
        doc.open();
        doc.write("<p>Replacement</p>");
        doc.close();
        button.click();
        done([before, listeners, properties, button.isConnected, button.textContent, doc.body.textContent]);
        "#,
        json!([[1, 1], 1, 1, false, "Old", "Replacement"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn srcdoc_precedes_src_and_uses_its_own_base_for_relative_links() {
    check(
        r#"
        const base = document.createElement("base");
        base.href = "/host/";
        document.head.append(base);
        const frame = document.createElement("iframe");
        frame.src = "/unused";
        const html = "<title>Timetable</title><a href='info'>Details</a>";
        frame.srcdoc = html;
        root.append(frame);
        const doc = frame.contentDocument, link = doc.querySelector("a");
        const log = [frame.getAttribute("srcdoc") === html, doc.URL, doc.title, link.pathname];
        const inside = doc.createElement("base");
        inside.href = "trains/";
        doc.head.append(inside);
        log.push(link.pathname, new URL(document.baseURI).pathname);
        root.append(document.importNode(link, true));
        log.push(root.querySelector("a").pathname, link.ownerDocument === doc);
        frame.setAttribute("srcdoc", "<p>Updated</p>");
        log.push(frame.srcdoc, frame.contentDocument !== doc, frame.contentDocument.body.textContent);
        frame.removeAttribute("srcdoc");
        done([...log, frame.contentDocument === null, frame.contentWindow === null]);
        "#,
        json!([
            true, "about:srcdoc", "Timetable", "/host/info", "/host/trains/info", "/host/",
            "/host/info", true, "<p>Updated</p>", true, "Updated", true, true
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn ancestor_removal_and_reinsertion_discard_the_old_frame_tree() {
    check(
        r#"
        root.innerHTML = "<section><iframe srcdoc='<p>Initial</p>'></iframe></section>";
        const section = root.firstElementChild, frame = section.firstElementChild;
        const old = frame.contentDocument, view = frame.contentWindow;
        old.body.firstElementChild.textContent = "Edited";
        // Do not read the frame between removal and reattachment.
        section.remove();
        root.append(section);
        const fresh = frame.contentDocument;
        const log = [fresh !== old, frame.contentWindow !== view, fresh.body.textContent,
            old.body.textContent];
        frame.remove();
        log.push(frame.contentDocument === null, frame.contentWindow === null);
        root.append(frame);
        done([...log, frame.contentDocument !== fresh, frame.contentDocument.body.textContent]);
        "#,
        json!([true, true, "Initial", "Edited", true, true, true, "Initial"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn restricted_or_inactive_frames_do_not_expose_an_inline_document() {
    check(
        r#"
        const denied = f => f.contentDocument === null && f.contentWindow === null;
        const frame = document.createElement("iframe");
        root.append(frame);
        const initial = frame.contentDocument;
        const deniedURLs = ["/same-origin", "https://example.org/", "data:text/html,other"]
            .map(url => { frame.src = url; return denied(frame); });
        frame.removeAttribute("src");
        const reset = frame.contentDocument !== initial && frame.contentDocument.URL === "about:blank";
        frame.srcdoc = "<p>Local</p>";
        const restricted = ["sandbox", "csp", "credentialless"].map(attribute => {
            const before = frame.contentDocument;
            frame.setAttribute(attribute, "");
            const unavailable = denied(frame);
            frame.removeAttribute(attribute);
            return unavailable && frame.contentDocument !== before &&
                frame.contentDocument.body.textContent === "Local";
        });
        const parsed = new DOMParser().parseFromString("<iframe></iframe>", "text/html");
        const template = document.createElement("template");
        template.innerHTML = "<iframe></iframe>";
        root.append(template);
        done([deniedURLs, reset, restricted, denied(parsed.querySelector("iframe")),
            denied(template.content.firstChild), failure(() => parsed.write("unavailable"))]);
        "#,
        json!([
            [true, true, true], true, [true, true, true], true, true, "InvalidStateError"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn frame_content_cannot_run_scripts_or_change_the_outer_document() {
    check(
        r#"
        document.cookie = "board=live; path=/";
        const frame = document.createElement("iframe");
        const markup = "<script>window.changed = true; parent.changed = true;<\/script>" +
            "<a href='/away'>Leave</a>";
        frame.srcdoc = markup;
        root.append(frame);
        const doc = frame.contentDocument, address = location.href;
        const log = [doc.querySelectorAll("script").length, !window.changed];
        doc.open();
        doc.write(markup);
        doc.close();
        doc.cookie = "board=other; path=/";
        doc.querySelector("a").click();
        done([...log, doc.querySelectorAll("script").length, !window.changed, doc.cookie,
            document.cookie, location.href === address, document.querySelector("a")]);
        "#,
        json!([1, true, 1, true, "", "board=live", true, null]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn agent_extraction_and_saved_control_references_follow_the_active_document() {
    let mut client = page(
        r#"<button>Transfer</button><iframe src="/unused" srcdoc="<button>Child</button>"></iframe>
        <script>
        const doc = document.querySelector("iframe").contentDocument;
        const button = document.querySelector("button");
        button.onclick = () => {
            doc.body.append(button);
            document.getElementById("log").textContent = doc.querySelectorAll("button").length;
        };
        </script>"#,
    )
    .await;
    let read = json!({"selector":"button","text_only":true});
    let buttons = client.call("dashdom_extract", read.clone());
    assert_eq!(buttons["texts"], json!(["Transfer"]));
    let frames = client.call(
        "dashdom_extract",
        json!({"selector":"iframe","locator":true,"frame_sources":true}),
    );
    assert_eq!(frames["frames"], json!([]));
    let snapshot = client.call("dashdom_snapshot", json!({}));
    assert!(!snapshot["text"].as_str().unwrap().contains("Child"));
    let saved = json!({"element_ref":control(&snapshot, "button")});
    client.call("dashdom_click", saved.clone());
    let after = client.call("dashdom_snapshot", json!({}));
    assert_eq!(after["text"], "2");
    assert_eq!(client.call("dashdom_extract", read)["texts"], json!([]));
    let controls = client.call("dashdom_controls", json!({"role":"button"}));
    assert_eq!(controls["controls"], json!([]));
    client.error("dashdom_click", saved);
    client.finish();
}
