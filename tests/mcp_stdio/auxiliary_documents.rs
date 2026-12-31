//! HTML parsed outside the active browsing context stays local to its own document.
use super::{mutation_observers::check, Client};
use serde_json::json;
use std::sync::{Arc, Mutex};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

// Include the condition names in the MCP output on failure.
async fn verify(script: &str, count: usize) {
    const REPORT: &str = r#"
        function verify(conditions) {
            const names = Object.keys(conditions);
            done([names.length, ...names.filter(name => conditions[name] !== true)]);
        }
    "#;
    check(&format!("{REPORT}{script}"), json!([count])).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn html_parser_keeps_document_structure_queries_and_bases_separate() {
    verify(
        r##"
        root.id = "station";
        const outerBase = document.createElement("base");
        outerBase.href = "/host/";
        document.head.append(outerBase);
        const doc = new DOMParser().parseFromString(
            '<!doctype html><html><head><title>Board</title><base href="/trains/"></head>' +
            '<body><main id="station"><a href="north">North</a></main>' +
            '<template><a id="later">South</a></template></body></html>', "text/html");
        const main = doc.getElementById("station"), link = doc.querySelector("main > a");
        const template = doc.querySelector("template");
        verify({
            document: doc instanceof Document && doc.nodeType === 9 && doc.ownerDocument === null,
            doctype: doc.doctype.name === "html" && doc.doctype.nodeType === 10 &&
                doc.doctype.ownerDocument === doc,
            root: doc.documentElement.parentNode === doc && doc.head.parentNode === doc.documentElement,
            cssRoot: doc.querySelector(":root") === doc.documentElement,
            order: doc.compareDocumentPosition(doc.body) === 20 &&
                (document.compareDocumentPosition(doc.body) & 1) === 1,
            body: doc.body.firstElementChild === main && main.firstElementChild === link,
            title: doc.title === "Board",
            mode: doc.compatMode === "CSS1Compat",
            url: doc.URL === document.URL && doc.documentURI === document.URL,
            inactive: doc.defaultView === null && doc.location === null && doc.hidden,
            owner: link.ownerDocument === doc && link.isConnected && link.getRootNode() === doc,
            base: new URL(link.href).pathname === "/trains/north",
            hostBase: new URL(document.baseURI).pathname === "/host/",
            scope: doc.querySelectorAll("a").length === 1 && doc.getElementById("later") === null,
            template: template.content.querySelector("#later").textContent === "South",
            hostScope: document.getElementById("station") === root && document.querySelector("a") === null
        });
        "##,
        16,
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn created_documents_use_literal_titles_and_independent_empty_bodies() {
    verify(
        r#"
        const impl = document.implementation;
        const a = impl.createHTMLDocument("<b>Station & map</b>");
        const b = impl.createHTMLDocument();
        a.body.innerHTML = "<form></form><form></form>";
        const title = a.head.querySelector("title");
        verify({
            implementation: impl === document.implementation && a !== b,
            blank: a.URL === "about:blank" && a.location === null && a.defaultView === null,
            standards: a.doctype.name === "html" && a.compatMode === "CSS1Compat" && a.isConnected,
            title: title.textContent === "<b>Station & map</b>" && title.firstChild.nodeType === 3,
            literal: a.querySelector("b") === null,
            forms: a.body.childNodes.length === 2 && document.querySelector("form") === null,
            empty: b.body.childNodes.length === 0 && b.head.querySelector("title") === null,
            text: a.createTextNode("x").ownerDocument === a,
            comment: b.createComment("note").ownerDocument === b,
            fragment: b.createDocumentFragment().ownerDocument === b
        });
        "#,
        10,
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn html_parsing_distinguishes_quirks_unsupported_xml_and_invalid_types() {
    check(
        r#"
        const parser = new DOMParser();
        const doc = parser.parseFromString("<p>First<p>Second", "text/html");
        function parse(type) {
            try { parser.parseFromString("<item/>", type); return "accepted"; }
            catch (e) { return e instanceof DOMException ? e.name : e.constructor.name; }
        }
        done([doc.compatMode, doc.doctype === null, doc.body.children.length,
            doc.body.lastElementChild.textContent, document.compatMode,
            ...["text/xml", "application/xml", "application/xhtml+xml", "image/svg+xml",
                "text/plain", "text/html; charset=utf-8"].map(parse),
            failure(() => parser.parseFromString("<p>"))]);
        "#,
        json!([
            "BackCompat",
            true,
            2,
            "Second",
            "CSS1Compat",
            "NotSupportedError",
            "NotSupportedError",
            "NotSupportedError",
            "NotSupportedError",
            "TypeError",
            "TypeError",
            "TypeError"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn detached_subtrees_keep_ownership_until_import_adoption_or_insertion() {
    verify(
        r#"
        const doc = new DOMParser().parseFromString(
            '<base href="/old/"><article><a href="map">A</a></article>', "text/html");
        const card = doc.querySelector("article"), link = card.firstChild;
        const path = el => new URL(el.href).pathname;
        card.remove();
        const clone = card.cloneNode(true);
        const log = {
            removed: !card.isConnected && card.ownerDocument === doc && link.ownerDocument === doc,
            cloned: clone.ownerDocument === doc && clone.firstChild.ownerDocument === doc,
            cloneBase: path(clone.firstChild) === "/old/map"
        };
        doc.body.append(card);
        const copy = document.importNode(card, true);
        log.imported = copy !== card && copy.firstChild !== link && copy.ownerDocument === document &&
            copy.firstChild.ownerDocument === document && path(copy.firstChild) === "/map";
        log.original = card.parentNode === doc.body && path(link) === "/old/map";
        log.adopted = document.adoptNode(card) === card && card.parentNode === null;
        log.adoptedLink = link.ownerDocument === document && path(link) === "/map";
        root.append(clone);
        log.inserted = clone.ownerDocument === document && clone.firstChild.ownerDocument === document;
        log.insertedBase = path(clone.firstChild) === "/map" && doc.querySelector("article") === null;
        doc.body.append(clone);
        log.returned = clone.ownerDocument === doc && path(clone.firstChild) === "/old/map" &&
            root.querySelector("a") === null;
        verify(log);
        "#,
        10,
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn cross_document_forms_bases_and_removed_children_have_independent_state() {
    verify(
        r#"
        root.innerHTML = '<form id="same"><input type="radio" name="line" checked></form>';
        const doc = new DOMParser().parseFromString(
            '<base href="/one/"><form id="same"><input type="radio" name="line">' +
            '<a href="details">Other</a></form>', 'text/html');
        const field = doc.querySelector("input"), form = field.form, live = root.querySelector("input");
        const link = form.querySelector("a"), base = doc.querySelector("base");
        field.checked = true;
        const log = {
            nested: form === doc.forms[0] && live.form !== form,
            group: field.checked && live.checked,
            before: link.pathname === "/one/details"
        };
        form.replaceChildren();
        base.href = "/two/";
        log.detached = link.ownerDocument === doc && !link.isConnected && link.pathname === "/two/details";
        const shadow = doc.body.attachShadow({mode:"open"});
        shadow.append(link);
        log.shadow = link.ownerDocument === doc && link.isConnected &&
            link.getRootNode({composed:true}) === doc;
        root.append(link);
        log.adopt = link.ownerDocument === document && link.pathname === "/details";
        root.textContent = "";
        log.after = !link.isConnected && link.ownerDocument === document;
        verify(log);
        "#,
        7,
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn document_observers_only_see_mutations_in_their_own_tree() {
    check(
        r#"
        const doc = document.implementation.createHTMLDocument();
        const outer = new MutationObserver(() => {}), inner = new MutationObserver(() => {});
        const options = {subtree:true, childList:true, attributes:true};
        outer.observe(document, options);
        inner.observe(doc, options);
        const item = doc.createElement("p");
        doc.body.append(item);
        item.id = "inner";
        const created = inner.takeRecords();
        const log = [outer.takeRecords().length, created.length, created[0].target === doc.body,
            created[0].addedNodes[0] === item, created[1].target === item];
        root.append(item);
        const removed = inner.takeRecords(), moved = outer.takeRecords();
        log.push(removed.length, removed[0].removedNodes[0] === item, moved.length,
            moved[0].target === root, moved[0].addedNodes[0] === item);
        // An observer can still see edits to a removed subtree until delivery.
        queueMicrotask(() => {
            item.id = "outer";
            const renamed = outer.takeRecords();
            done([...log, inner.takeRecords().length, renamed.length, renamed[0].target === item,
                doc.getElementById("outer") === null]);
        });
        "#,
        json!([0, 2, true, true, true, 1, true, 1, true, true, 0, 1, true, true]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn auxiliary_scripts_links_and_cookies_cannot_act_on_the_live_page() {
    const PAGE: &str = r#"<!doctype html><output></output><script>
        document.cookie = "owner=active; path=/";
        localStorage.owner = sessionStorage.owner = "active";
        const doc = new DOMParser().parseFromString(
            '<script>localStorage.owner = sessionStorage.owner = "changed"; window.ran = true;<\/script>' +
            '<script src="/parsed.js"><\/script><a href="/away">Leave</a>', "text/html");
        const fresh = doc.createElement("script");
        fresh.src = "/new.js";
        doc.head.append(fresh);
        doc.querySelector("a").click();
        const before = doc.cookie;
        doc.cookie = "owner=changed; path=/";
        const active = document.createElement("script");
        active.src = "/live.js";
        active.onload = () => {
            document.querySelector("output").textContent = [
                before === "", doc.cookie === "", document.cookie,
                localStorage.owner, sessionStorage.owner, !window.ran, window.live
            ].join(" ");
        };
        document.head.append(active);
    </script>"#;
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/", listener.local_addr().unwrap());
    let requests = Arc::new(Mutex::new(Vec::new()));
    let log = requests.clone();
    let server = tokio::spawn(async move {
        loop {
            let mut reader = BufReader::new(listener.accept().await.unwrap().0);
            let mut headers = String::new();
            while !headers.ends_with("\r\n\r\n") {
                assert_ne!(reader.read_line(&mut headers).await.unwrap(), 0);
            }
            let path = headers.split_whitespace().nth(1).unwrap();
            log.lock().unwrap().push(path.to_owned());
            let (mime, body) = match path {
                "/" => ("text/html", PAGE),
                "/live.js" => ("text/javascript", "window.live = 'loaded';"),
                _ => ("text/javascript", "window.ran = true;"),
            };
            let reply = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: {mime}\r\nConnection: close\r\n\r\n{body}"
            );
            reader
                .into_inner()
                .write_all(reply.as_bytes())
                .await
                .unwrap();
        }
    });
    let mut client = Client::start(true);
    client.call("dashdom_navigate", json!({"url":url}));
    client.call(
        "dashdom_wait",
        json!({"selector":"output","text":"loaded","timeout_ms":3000}),
    );
    let page = client.call("dashdom_snapshot", json!({}));
    client.finish();
    server.abort();
    assert_eq!(page["url"], url);
    assert_eq!(
        page["text"],
        "true true owner=active active active true loaded"
    );
    assert_eq!(*requests.lock().unwrap(), ["/", "/live.js"]);
}
