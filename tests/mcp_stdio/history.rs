//! Check observable History API behavior against real stdio requests.
use super::Client;
use serde_json::{json, Value};
use std::sync::{Arc, Mutex};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn siblings_foreign_elements_and_keyboard_modifiers_keep_dom_semantics() {
    let mut tab = Tab::open(r#"<dl><dt>A</dt> <!--gap--><dd>B</dd></dl><svg></svg>
        <output id="log"></output><script>
        const dt = document.querySelector("dt"), dd = document.querySelector("dd");
        const svg = document.querySelector("svg");
        const gradient = document.createElementNS(svg.namespaceURI, "linearGradient");
        gradient.setAttribute("viewBox", "0 0 7 9");
        svg.appendChild(gradient);
        const copy = svg.cloneNode(true).firstElementChild;
        const mi = document.createElementNS("http://www.w3.org/1998/Math/MathML", "mi");
        const event = new KeyboardEvent("keydown", { key:"K", ctrlKey:true, metaKey:true, repeat:true });
        let rejected = false;
        try { document.createElementNS("unknown", "g"); } catch (_) { rejected = true; }
        const flags = [
            dt.nextElementSibling === dd && dd.previousElementSibling === dt,
            dt.previousElementSibling === null && dd.nextElementSibling === null,
            dt.nextSibling.nextElementSibling === dd && dd.previousSibling.previousElementSibling === dt,
            gradient instanceof SVGElement && !(gradient instanceof HTMLElement),
            copy.namespaceURI === svg.namespaceURI && copy.nodeName === "linearGradient",
            copy.getAttribute("viewBox") === "0 0 7 9" && !copy.hasAttribute("viewbox"),
            mi instanceof MathMLElement && mi.tagName === "mi" && dt.tagName === "DT",
            event.ctrlKey && event.getModifierState("Control") && !event.altKey && event.repeat,
            event.metaKey && !event.getModifierState("Shift") && rejected
        ];
        document.getElementById("log").textContent = flags.map(Number).join("");
        </script>"#, true).await;
    assert_eq!(tab.text(), "111111111");
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn only_inserted_template_controls_are_actionable() {
    let mut tab = Tab::open(include_str!("../fixtures/template-list.html"), true).await;
    let buttons = tab.client.call(
        "dashdom_extract",
        json!({"selector":"button","text_only":true}),
    );
    assert_eq!(buttons["texts"], json!(["Reserve 08:15", "Reserve 10:45"]));
    tab.click("Reserve 10:45");
    assert_eq!(tab.text(), "Reserved 10:45");
    tab.click("Reserve 08:15");
    assert_eq!(tab.text(), "Reserved 08:15");
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn fragments_move_children_atomically_and_keep_identity() {
    let mut tab = Tab::open(r#"<main><i>z</i></main><output id="log"></output><script>
        const main = document.querySelector("main"), frag = new DocumentFragment();
        const text = document.createTextNode("B"), comment = document.createComment("slot");
        const a = document.createElement("span"); a.id = "first"; a.textContent = "A";
        frag.append(text, comment);
        frag.prepend(a);
        const flags = [
            frag.nodeType === Node.DOCUMENT_FRAGMENT_NODE && frag.nodeName === '#document-fragment',
            a.parentNode === frag && a.parentElement === null && !a.isConnected && a.getRootNode() === frag,
            frag.childElementCount === 1 && frag.firstElementChild === a && frag.lastChild === comment,
            frag.getElementById("first") === a && !document.getElementById("first") && frag.textContent === "AB"
        ];
        try { frag.append("C", frag); } catch(e) { flags.push(e.name === "HierarchyRequestError"); }
        flags.push(frag.childNodes.length === 3);
        const last = main.lastChild;
        flags.push(main.insertBefore(frag, last) === frag && !frag.hasChildNodes(),
                   a.parentNode === main && text.previousSibling === a && comment.nextSibling === last,
                   a.isConnected && a.getRootNode() === document && main.textContent === "ABz");
        frag.append("x", "y");
        flags.push(main.replaceChild(frag, last) === last && !last.isConnected && main.textContent === "ABxy");
        frag.append(a, comment);
        flags.push(frag.removeChild(a) === a && !a.parentNode);
        frag.textContent = "new";
        flags.push(frag.childNodes.length === 1 && !comment.parentNode && frag.textContent === "new");
        document.getElementById("log").textContent = flags.map(Number).join("");
        </script>"#, true).await;
    assert_eq!(tab.text(), "111111111111");
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn adjacent_html_keeps_siblings_inside_a_fragment_in_source_order() {
    let mut tab = Tab::open(
        r#"<template><span>C</span></template><output id="log"></output><script>
        const fragment = document.querySelector("template").content;
        const anchor = fragment.firstChild;
        anchor.insertAdjacentHTML("beforebegin", "A<b>B</b>");
        anchor.insertAdjacentHTML("afterend", "<i>D</i>E");
        if (anchor.parentNode === fragment && !document.querySelector("b, i")) {
            const parent = document.createElement("div");
            parent.append(fragment);
            document.getElementById("log").textContent = parent.innerHTML;
        }
        </script>"#,
        true,
    )
    .await;
    assert_eq!(tab.text(), "A<b>B</b><span>C</span><i>D</i>E");
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn template_contents_are_inert_scoped_and_independently_cloned() {
    let mut tab = Tab::open(r#"<output id="log"></output>
        <template id="t"><base href="/inert/"><b id="x">old</b><template><i>A</i></template><script>document.title="Bad"</script></template>
        <script>
        const t = document.getElementById("t"), copy = t.cloneNode(true);
        const inside = copy.content.querySelector("template");
        const flags = [t instanceof HTMLTemplateElement && !t.firstChild && t.textContent === "",
            document.baseURI === location.href && document.title === "" && !document.querySelector("b"),
            t.content === t.content && t.content !== copy.content && !copy.content.isConnected,
            !t.cloneNode().content.hasChildNodes() && t.innerHTML === copy.innerHTML,
            !copy.content.querySelector("i") && inside.content.querySelector("i").textContent === "A"];
        copy.content.getElementById("x").textContent = "fresh";
        flags.push(t.content.getElementById("x").textContent === "old");
        const dynamic = document.createElement("template");
        dynamic.innerHTML = "<p>text<!--comment--></p>";
        flags.push(dynamic.innerHTML === "<p>text<!--comment--></p>" && dynamic.content.firstChild.lastChild.nodeType === 8);
        const parent = document.createElement("main");
        parent.append(dynamic.content.cloneNode(true));
        flags.push(parent.outerHTML === "<main><p>text<!--comment--></p></main>",
                   parent.querySelector(":scope > p") === parent.firstElementChild);
        const empty = dynamic.cloneNode();
        empty.insertAdjacentHTML("beforeend","<span>ordinary</span>");
        flags.push(empty.innerHTML === "" && !empty.content.firstChild && empty.childElementCount === 1);
        document.getElementById("log").textContent = flags.map(Number).join("");
        </script>"#,true).await;
    assert_eq!(tab.text(), "1111111111");
    tab.finish(&["/"]);
}

struct Tab {
    client: Client,
    origin: String,
    requests: Arc<Mutex<Vec<String>>>,
}

impl Tab {
    async fn open(body: &'static str, javascript: bool) -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let origin = format!("http://{}", listener.local_addr().unwrap());
        let requests = Arc::new(Mutex::new(Vec::new()));
        let log = requests.clone();
        tokio::spawn(async move {
            while let Ok((stream, _)) = listener.accept().await {
                let mut reader = BufReader::new(stream);
                let mut headers = String::new();
                while !headers.ends_with("\r\n\r\n") {
                    if reader.read_line(&mut headers).await.unwrap_or(0) == 0 {
                        break;
                    }
                }
                let Some(path) = headers.split_ascii_whitespace().nth(1) else {
                    continue;
                };
                log.lock().unwrap().push(path.to_owned());
                let doc = match path {
                    "/other" => "<title>Different page</title>",
                    "/trains/data" => "live data",
                    "/slow-data" => {
                        tokio::time::sleep(std::time::Duration::from_millis(100)).await;
                        "loaded"
                    }
                    "/buses/data" => "bus timetable",
                    "/buses/book?line=B" | "/?line=B" => "booked",
                    _ => body,
                };
                let response = format!("HTTP/1.1 200 OK\r\nContent-Type: text/html;charset=UTF-8\r\nConnection: close\r\n\r\n{doc}");
                let _ = reader.into_inner().write_all(response.as_bytes()).await;
            }
        });
        let mut client = Client::start(true);
        client.call(
            "dashdom_navigate",
            json!({"url":format!("{origin}/"),"javascript":javascript}),
        );
        Self {
            client,
            origin,
            requests,
        }
    }

    fn click(&mut self, name: &str) -> Value {
        self.client.call(
            "dashdom_click",
            json!({"target":{"role":"button","name":name}}),
        )
    }
    fn text(&mut self) -> Value {
        self.client.call(
            "dashdom_extract",
            json!({"selector":"#log","text_only":true}),
        )["texts"][0]
            .clone()
    }
    fn finish(self, expected: &[&str]) {
        self.client.finish();
        assert_eq!(*self.requests.lock().unwrap(), expected);
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn replace_children_moves_handles_and_preserves_literal_strings() {
    let mut tab = Tab::open(
        r#"<main><div><button>Save</button></div></main><output id="log"></output>
        <script>
        const main = document.querySelector('main'), button = document.querySelector('button');
        const old = main.firstChild, output = document.querySelector('output');
        button.onclick = () => output.textContent = 'clicked';
        main.replaceChildren(button, '<b>', 12, button);
        const checks = [main.textContent === '<b>12Save', !main.querySelector('b'),
            !old.isConnected, main.lastElementChild === button];
        try { main.replaceChildren('wrong', document.body); }
        catch (e) { checks.push(e.name === 'HierarchyRequestError'); }
        checks.push(main.textContent === '<b>12Save');
        main.prepend(button, 'A', button, 'B');
        main.append('C', null);
        checks.push(main.textContent === 'ASaveB<b>12Cnull'
            && main.lastChild.data === 'null' && main.lastChild.previousSibling.data === 'C');
        old.replaceChildren('discard');
        old.replaceChildren();
        checks.push(!old.firstChild);
        output.textContent = checks.join(',');
        </script>"#,
        true,
    )
    .await;
    assert_eq!(tab.text(), "true,true,true,true,true,true,true,true");
    tab.click("Save");
    assert_eq!(tab.text(), "clicked");
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn moving_or_reattaching_a_subtree_does_not_restore_focus() {
    let mut tab = Tab::open(
        r#"<main><section><input value="kept"></section></main><aside></aside><output id="log"></output>
        <script>
        const main = document.querySelector('main'), aside = document.querySelector('aside');
        const section = main.firstChild, field = section.firstChild, checks = [];
        function record() { checks.push(document.activeElement.tagName); }
        field.focus(); record();
        main.replaceChildren(); record();
        aside.append(section); record();
        field.focus(); main.prepend(section); record();
        field.focus(); main.replaceChildren(section); record();
        field.focus(); main.append('sibling'); record();
        field.replaceChildren(); record();
        section.remove(); main.appendChild(section); record();
        field.focus(); main.insertBefore(section, main.firstChild); record();
        field.focus(); main.textContent = ''; main.append(section); record();
        document.getElementById('log').textContent = checks.join(',') + ':' + field.value;
        </script>"#,
        true,
    )
    .await;
    assert_eq!(
        tab.text(),
        "INPUT,BODY,BODY,BODY,BODY,INPUT,INPUT,BODY,BODY,BODY:kept"
    );
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn rejected_child_edits_preserve_tree_and_focus() {
    let mut tab = Tab::open(
        r#"<main><input><b>original</b></main><aside></aside><output id="log"></output>
        <script>
        const main = document.querySelector('main'), aside = document.querySelector('aside');
        const field = main.firstChild, checks = [];
        field.focus();
        for (const action of [
            () => main.replaceChildren('wrong', Symbol('invalid')),
            () => main.append(field, Symbol('invalid')),
            () => main.prepend('wrong', document.body),
            () => main.appendChild('wrong'),
            () => main.appendChild(main),
            () => main.insertBefore(field, aside),
            () => main.removeChild(aside)
        ]) {
            try { action(); checks.push('unexpected success'); }
            catch (e) { checks.push(e instanceof DOMException ? e.name + e.code : e.name); }
        }
        checks.push(document.activeElement === field && main.firstChild === field);
        checks.push(main.textContent);
        document.getElementById('log').textContent = checks.join(',');
        </script>"#,
        true,
    )
    .await;
    assert_eq!(
        tab.text(),
        "TypeError,TypeError,HierarchyRequestError3,TypeError,HierarchyRequestError3,NotFoundError8,NotFoundError8,true,original"
    );
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn network_cursor_is_bound_to_one_live_document() {
    let mut tab = Tab::open(
        r#"<script>fetch('/trains/data?query=private#fragment')</script>"#,
        true,
    )
    .await;
    tab.client.call("dashdom_wait", json!({"idle_ms":20}));
    let tool = "dashdom_network";
    let result = tab.client.call(tool, json!({}));
    assert_eq!(result["cursor"], 1);
    assert_eq!(result["scheduled"], false);
    assert_eq!(
        result["events"][0]["url"],
        format!("{}/trains/data", tab.origin)
    );
    assert!(!result.to_string().contains("private"));
    let next = json!({"document_id":result["document_id"], "after":result["cursor"]});
    assert_eq!(tab.client.call(tool, next.clone())["events"], json!([]));
    tab.client.error(tool, json!({"after":1}));
    tab.client.error(tool, json!({"session_id":"second"}));
    tab.client.call(
        "dashdom_navigate",
        json!({"url":format!("{}/other", tab.origin)}),
    );
    tab.client.error(tool, next);
    assert_eq!(tab.client.call(tool, json!({}))["events"], json!([]));
    tab.finish(&["/", "/trains/data?query=private", "/other"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn history_ids_follow_entries_and_keep_state_private() {
    let mut tab = Tab::open(
        r#"<button onclick="history.pushState({a:'private-state'}, '', '/same?token=secret')">Add</button>
        <button onclick="history.replaceState({}, '', '/renamed')">Rename</button>"#,
        true,
    ).await;
    let list = "dashdom_history";
    let initial = tab.client.call(list, json!({}));
    tab.click("Add");
    tab.click("Add");
    let all = tab.client.call(list, json!({"action":"list"}));
    assert_eq!(all["current_index"], 2);
    assert_eq!(all["entries"][1]["url"], all["entries"][2]["url"]);
    assert_ne!(all["entries"][1]["id"], all["entries"][2]["id"]);
    assert!(!all.to_string().contains("secret"));
    assert!(!all.to_string().contains("private-state"));
    tab.click("Rename");
    let renamed = tab.client.call(list, json!({}));
    assert_eq!(renamed["entries"][2]["id"], all["entries"][2]["id"]);
    let first = &initial["entries"][0]["id"];
    tab.client.error(
        list,
        json!({"action":"go","entry_id":first,"revision":all["revision"]}),
    );
    let back = tab.client.call(
        list,
        json!({"action":"go","entry_id":first,"revision":renamed["revision"]}),
    );
    assert_eq!(back["current_index"], 0);
    assert_eq!(back["document_id"], initial["document_id"]);
    tab.click("Add");
    tab.client.error(
        list,
        json!({"action":"go","entry_id":all["entries"][1]["id"]}),
    );
    let branch = tab.client.call(list, json!({}));
    assert_eq!(branch["entries"].as_array().unwrap().len(), 2);
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn history_reload_replaces_document_without_appending_or_losing_forward_entries() {
    let mut tab = Tab::open("<title>Start</title>", false).await;
    let list = "dashdom_history";
    let initial = tab.client.call(list, json!({}));
    tab.client.call(
        "dashdom_navigate",
        json!({"url":format!("{}/other",tab.origin)}),
    );
    let next = tab.client.call(list, json!({}));
    let back = tab.client.call(
        list,
        json!({"action":"go","entry_id":initial["entries"][0]["id"]}),
    );
    assert_ne!(initial["document_id"], back["document_id"]);
    assert_eq!(back["entries"], next["entries"]);
    for invalid in [
        json!({"action":"go"}),
        json!({"entry_id":0}),
        json!({"action":"reload","entry_id":0}),
        json!({"action":"reload","revision":next["revision"]}),
        json!({"action":"list","url":"https://example.org"}),
    ] {
        tab.client.error(list, invalid);
    }
    let reload = tab
        .client
        .call(list, json!({"action":"reload","revision":back["revision"]}));
    assert_eq!(reload["current_index"], 0);
    assert_eq!(reload["entries"], next["entries"]);
    assert_ne!(reload["document_id"], back["document_id"]);
    assert_eq!(
        tab.client.call("dashdom_go_forward", json!({}))["title"],
        "Different page"
    );
    tab.finish(&["/", "/other", "/", "/", "/other"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn history_entry_cap_does_not_reassign_evicted_ids() {
    let mut tab = Tab::open(
        r#"<button onclick="for(let i=0;i<52;i++) history.pushState({}, '', '/page/'+i)">Push</button>"#,
        true,
    ).await;
    let original = tab.client.call("dashdom_history", json!({}));
    tab.click("Push");
    let journal = tab.client.call("dashdom_history", json!({}));
    assert_eq!(journal["current_index"], 49);
    assert_eq!(journal["entries"].as_array().unwrap().len(), 50);
    assert_eq!(
        journal["entries"][0]["url"],
        format!("{}/page/2", tab.origin)
    );
    tab.client.error(
        "dashdom_history",
        json!({"action":"go","entry_id":original["entries"][0]["id"]}),
    );
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn quiet_wait_observes_network_top_level_await_and_dom_mutations() {
    let mut tab = Tab::open(
        r#"<output id="log">loading</output>
        <script type=module>
        const out = document.querySelector('output');
        const body = await (await fetch('/slow-data')).text();
        await new Promise(resolve => setTimeout(resolve, 100));
        out.textContent = body;
        </script>"#,
        true,
    )
    .await;
    let ready = tab.client.call(
        "dashdom_wait",
        json!({"idle_ms":15,"timeout_ms":3000,"view":"text"}),
    );
    assert_eq!(ready["text"], "loaded");
    assert!(tab
        .client
        .error("dashdom_wait", json!({"idle_ms":20,"timeout_ms":20}))
        .contains("idle"));
    tab.client
        .error("dashdom_wait", json!({"text":"loaded","idle_ms":5}));
    tab.client.error("dashdom_wait", json!({}));
    tab.finish(&["/", "/slow-data"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn idle_navigation_and_previews_share_the_live_revision() {
    let mut tab = Tab::open(
        r#"<title>Catalog</title><article><h1>Schedules</h1><p>Loading</p></article>
        <form><input aria-label="Email" value="private"><button>Book</button></form>
        <table><tr><th>Route</th></tr><tr><td>G24</td></tr></table>
        <script type="application/ld+json">{"@graph":[{"@type":"Product","name":"Ticket","offers":{"price":12,"priceCurrency":"INR"}}]}</script>
        <script>fetch('/slow-data').then(r=>r.text()).then(t=>document.querySelector('p').textContent=t)</script>"#,
        false,
    ).await;
    let overview = tab.client.call(
        "dashdom_navigate",
        json!({
            "url":format!("{}/",tab.origin),"idle_ms":15,"view":"overview"
        }),
    );
    assert_eq!(overview["blocks"][1]["text"], "loaded");
    assert_eq!(overview["forms"], 1);
    assert_eq!(overview["products"][0]["price"], "12");
    assert_eq!(overview["table"]["rows"][0][0], "G24");
    assert_eq!(overview["control_total"], 2);
    assert!(!overview.to_string().contains("private"));
    let preview = tab.client.call(
        "dashdom_wait",
        json!({"selector":"p","text":"loaded","view":"markdown","idle_ms":10}),
    );
    assert_eq!(preview["revision"], overview["revision"]);
    let md = preview["markdown"].as_str().unwrap();
    assert!(
        md.contains("## Schedules") && md.contains("Ticket 12 INR") && md.contains("| G24 |"),
        "{md}"
    );
    assert!(!md.contains("private"));
    let error = tab.client.request(
        "tools/call",
        json!({
            "name":"dashdom_wait","arguments":{"selector":"#never","timeout_ms":20}
        }),
    );
    let data = &error["result"]["structuredContent"];
    assert_eq!(data["diagnostic"]["code"], "timeout", "{error}");
    assert!(!data.to_string().contains("private"));
    tab.finish(&["/", "/", "/slow-data"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn reported_and_followed_links_use_the_first_live_base_href() {
    let body = r#"
        <base href="trains/"><base href="/ignored/">
        <article><p><a href="data">Timetable</a></p></article>
        <button onclick="document.querySelector('base').href='buses/'">Switch</button>"#;
    for (javascript, path, text) in [
        (false, "/trains/data", "live data"),
        (true, "/buses/data", "bus timetable"),
    ] {
        let mut tab = Tab::open(body, javascript).await;
        let first = tab.client.call("dashdom_snapshot", json!({}));
        assert_eq!(
            first["elements"][0]["href"],
            format!("{}/trains/data", tab.origin)
        );
        if javascript {
            tab.click("Switch");
        }
        let expected = format!("{}{path}", tab.origin);
        let snapshot = tab.client.call("dashdom_snapshot", json!({}));
        let extracted = tab.client.call("dashdom_extract", json!({"selector":"a"}));
        let article = tab.client.call("dashdom_article", json!({}));
        assert_eq!(snapshot["url"], format!("{}/", tab.origin));
        assert_eq!(snapshot["elements"][0]["href"], expected);
        assert_eq!(extracted["elements"][0]["href"], expected);
        assert_eq!(article["blocks"][0]["links"][0]["href"], expected);
        let followed = tab.client.call(
            "dashdom_click_link",
            json!({"element_ref":extracted["elements"][0]["reference"]}),
        );
        assert_eq!(followed["url"], expected);
        assert_eq!(followed["text"], text);
        tab.finish(&["/", path]);
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn route_changes_preserve_the_base_until_the_page_edits_it() {
    let mut tab = Tab::open(
        r#"<base href="trains/"><a href="data">Timetable</a><output id="log"></output>
        <script>
        const link = document.querySelector('a');
        const base = document.querySelector('base');
        history.pushState({}, '', '/articles/page');
        document.getElementById('log').textContent = [
            document.baseURI, link.baseURI, link.href, link.getAttribute('href'), base.href
        ].join(' ');
        link.addEventListener('click', () => { base.href = '/buses/'; });
        </script>"#,
        true,
    )
    .await;
    let origin = &tab.origin;
    let expected = format!(
        "{origin}/trains/ {origin}/trains/ {origin}/trains/data data {origin}/articles/trains/"
    );
    assert_eq!(tab.text(), expected);
    let page = tab.client.call("dashdom_snapshot", json!({}));
    assert_eq!(page["url"], format!("{}/articles/page", tab.origin));
    assert_eq!(
        page["elements"][0]["href"],
        format!("{}/trains/data", tab.origin)
    );
    let followed = tab.client.call(
        "dashdom_click",
        json!({"element_ref":page["elements"][0]["reference"]}),
    );
    assert_eq!(followed["text"], "bus timetable");
    tab.finish(&["/", "/buses/data"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn relative_requests_and_history_observe_the_base_at_the_time_of_use() {
    let mut tab = Tab::open(
        r#"<base href="/trains/"><output id="log"></output>
        <form action="book"><input name="line" value="B"><button>Book</button></form>
        <form action=""></form><script>
        const xhr = new XMLHttpRequest();
        xhr.open('GET', 'data');
        document.querySelector('base').href = '/buses/';
        history.pushState({}, '', 'list');
        history.replaceState({}, '', '');
        location.hash = 'late';
        xhr.onload = async () => {
            const response = await fetch('data');
            document.getElementById('log').textContent = [
                xhr.responseText, await response.text(), location.pathname, location.hash,
                document.forms[0].action, document.forms[1].action
            ].join('|');
        };
        xhr.send();
        </script>"#,
        true,
    )
    .await;
    tab.client.call(
        "dashdom_wait",
        json!({"selector":"#log","text":"bus timetable","timeout_ms":3000}),
    );
    let expected = format!(
        "live data|bus timetable|/buses/list|#late|{0}/buses/book|{0}/buses/list#late",
        tab.origin
    );
    assert_eq!(tab.text(), expected);
    assert_eq!(tab.click("Book")["text"], "booked");
    tab.finish(&["/", "/trains/data", "/buses/data", "/buses/book?line=B"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn static_forms_use_the_base_only_for_nonempty_actions() {
    for (body, path) in [
        (
            r#"<base href="/buses/"><form action="book"><input name="line" value="B"><button>Book</button></form>"#,
            "/buses/book?line=B",
        ),
        (
            r#"<base href="/buses/"><form><input name="line" value="B"><button>Book</button></form>"#,
            "/?line=B",
        ),
    ] {
        let mut tab = Tab::open(body, false).await;
        assert_eq!(tab.click("Book")["text"], "booked");
        tab.finish(&["/", path]);
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn changing_the_base_never_changes_the_origin_for_history_fetch_or_forms() {
    let mut tab = Tab::open(
        r#"<base href="http://127.0.0.1:1/other/"><output id="log"></output>
        <form action="book"><button>Book</button></form><script>
        const log = document.getElementById('log');
        try { history.replaceState({}, '', 'route'); } catch { log.textContent = 'blocked '; }
        fetch('data').catch(error => { log.textContent += error.message; });
        </script>"#,
        true,
    )
    .await;
    let page = tab.client.call(
        "dashdom_wait",
        json!({"selector":"#log","text":"blocked cross-origin","timeout_ms":3000}),
    );
    assert_eq!(page["url"], format!("{}/", tab.origin));
    let error = tab.client.error(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Book"}}),
    );
    assert!(error.contains("cross-origin"), "{error}");
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn preserve_live_document_state_and_discard_forward_branch() {
    let mut tab = Tab::open(r#"
        <output id="log"></output><input aria-label="Passenger">
        <button id="go">Show</button><button onclick="history.pushState(null,'','/branch')">Branch</button>
        <script>
        const log=document.querySelector('#log');
        history.replaceState({route:'start'},'','/start');
        const report=event=>log.textContent=[event.state.route, location.pathname, history.length, document.URL===location.href, document.querySelector('input').value].join(' ');
        window.addEventListener('popstate',report);
        document.querySelector('#go').onclick=()=>{
            const state={route:'g24'};
            history.pushState(state,'','/trains/list?token=redact');
            state.route='mutated';
            fetch('data').then(response=>response.text()).then(text=>{log.textContent=text;});
        };
        </script>"#,true).await;
    let first = tab.client.call("dashdom_snapshot", json!({}));
    assert_eq!(first["url"], format!("{}/start", tab.origin));
    let filled = tab.client.call(
        "dashdom_fill",
        json!({"element_ref":first["elements"][0]["reference"],"value":"Mira"}),
    );
    let next = tab.click("Show");
    assert_ne!(next["revision"], filled["revision"]);
    assert!(!next["url"].as_str().unwrap().contains("redact"));
    tab.client.call(
        "dashdom_wait",
        json!({"selector":"#log","text":"live data"}),
    );
    let back = tab.client.call("dashdom_go_back", json!({}));
    assert_eq!(
        back["elements"][0]["reference"],
        first["elements"][0]["reference"]
    );
    assert_eq!(tab.text(), "start /start 2 true Mira");
    tab.client.call("dashdom_go_forward", json!({}));
    assert_eq!(tab.text(), "g24 /trains/list 2 true Mira");
    tab.client.call("dashdom_go_back", json!({}));
    tab.click("Branch");
    tab.client.error("dashdom_go_forward", json!({}));
    tab.finish(&["/", "/trains/data"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn fragments_and_script_traversal_dispatch_once_in_order() {
    let mut tab = Tab::open(
        r##"
        <a href="#first">Jump</a><output id="log"></output>
        <button onclick="location.hash='second'">Hash</button>
        <button onclick="history.go(-2)">Undo</button>
        <script>
        const log=document.getElementById('log');
        window.onpopstate=()=>log.textContent+='pop ';
        window.onhashchange=e=>log.textContent+=e.oldURL.split('#')[1]+'-'+location.hash+' ';
        </script>"##,
        true,
    )
    .await;
    let first = tab.client.call("dashdom_snapshot", json!({}));
    let jump = tab.client.call(
        "dashdom_click_link",
        json!({"element_ref":first["elements"][0]["reference"]}),
    );
    assert_eq!(jump["url"], format!("{}/#first", tab.origin));
    tab.click("Hash");
    tab.click("Undo");
    assert_eq!(
        tab.text(),
        "pop undefined-#first pop first-#second pop second-"
    );
    tab.client.call("dashdom_go_forward", json!({}));
    assert!(tab
        .text()
        .as_str()
        .unwrap()
        .ends_with("pop undefined-#first"));
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn static_hash_navigation_preserves_references_and_cross_document_history_reloads() {
    let mut tab = Tab::open(
        r##"<a href="#one">One</a><a href="/other">Other</a>"##,
        false,
    )
    .await;
    let first = tab.client.call("dashdom_snapshot", json!({}));
    let one = tab.client.call(
        "dashdom_click",
        json!({"element_ref":first["elements"][0]["reference"]}),
    );
    assert_eq!(one["url"], format!("{}/#one", tab.origin));
    let back = tab.client.call("dashdom_go_back", json!({}));
    assert_eq!(back["elements"], first["elements"]);
    assert_ne!(back["revision"], first["revision"]);
    tab.client.call("dashdom_go_forward", json!({}));
    tab.client.call(
        "dashdom_click",
        json!({"element_ref":first["elements"][1]["reference"]}),
    );
    let reloaded = tab.client.call("dashdom_go_back", json!({}));
    assert_ne!(
        reloaded["elements"][0]["reference"],
        first["elements"][0]["reference"]
    );
    tab.client.call("dashdom_go_back", json!({}));
    tab.finish(&["/", "/other", "/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn hyperlink_parts_follow_the_live_base_without_navigating() {
    let mut tab = Tab::open(
        r#"<base href="https://EXAMPLE.org:8443/docs/">
        <a href="a b?q=red#start">Read</a><map><area href="../map"></map>
        <output id="log"></output><script>
        const link = document.querySelector("a"), area = document.querySelector("area");
        const before = [String(link), link.getAttribute("href"), link.origin, link.protocol,
            link.hostname, link.host, link.port, link.pathname, link.search, link.hash];
        const copy = link.cloneNode(true);
        document.querySelector("base").href = "https://other.example:443/guides/";
        area.hash = "part two";
        document.querySelector("base").href = "https://new.example/next/";
        document.getElementById("log").textContent = JSON.stringify([
            link instanceof HTMLAnchorElement && link instanceof HTMLElement,
            area instanceof HTMLAreaElement && !(area instanceof HTMLAnchorElement),
            copy instanceof HTMLAnchorElement, before, link.pathname, copy.origin,
            area.getAttribute("href"), String(area), area.host, area.hash,
            "host" in document.createElement("div"), "hash" in document.createElement("link")
        ]);
        </script>"#,
        true,
    )
    .await;
    let result: Value = serde_json::from_str(tab.text().as_str().unwrap()).unwrap();
    assert_eq!(
        result,
        json!([
            true,
            true,
            true,
            [
                "https://example.org:8443/docs/a%20b?q=red#start",
                "a b?q=red#start",
                "https://example.org:8443",
                "https:",
                "example.org",
                "example.org:8443",
                "8443",
                "/docs/a%20b",
                "?q=red",
                "#start"
            ],
            "/next/a%20b",
            "https://new.example",
            "https://other.example/map#part%20two",
            "https://other.example/map#part%20two",
            "other.example",
            "#part%20two",
            false,
            false
        ])
    );
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn hyperlink_parts_write_the_href_attribute_and_notify_observers() {
    let mut tab = Tab::open(
        r#"<base href="https://example.org/path/"><output id="log"></output><script>
        const link = document.createElement("a");
        link.href = "one#old";
        const observer = new MutationObserver(() => {});
        observer.observe(link, {attributeOldValue:true});
        link.pathname = "two ?x";
        const records = observer.takeRecords();
        observer.disconnect();
        link.host = "Other.example:9123";
        link.protocol = "http";
        link.username = "first name";
        link.password = "a:b";
        const parts = [link.host, link.protocol, link.username, link.password, link.origin];
        link.username = link.password = "";
        link.port = "80";
        link.hostname = "EXAMPLE.net";
        link.hash = "";
        link.search = "hello=a b#tag";
        const absolute = link.getAttribute("href");
        link.setAttribute("href", "/replace?x#y");
        link.search = "";
        document.getElementById("log").textContent = JSON.stringify([
            records.length, records[0].attributeName, records[0].oldValue, parts,
            absolute, link.href, Reflect.set(link, "origin", "ignored"), link.origin
        ]);
        </script>"#,
        true,
    )
    .await;
    let result: Value = serde_json::from_str(tab.text().as_str().unwrap()).unwrap();
    assert_eq!(
        result,
        json!([
            1,
            "href",
            "one#old",
            [
                "other.example:9123",
                "http:",
                "first%20name",
                "a%3Ab",
                "http://other.example:9123"
            ],
            "http://example.net/two%20%3Fx?hello=a%20b%23tag",
            "https://example.org/replace#y",
            false,
            "https://example.org"
        ])
    );
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn hyperlink_parts_distinguish_missing_empty_invalid_and_opaque_urls() {
    let mut tab = Tab::open(
        r#"<base href="https://example.org/root/"><output id="log"></output><script>
        const link = document.createElement("area");
        link.hash = "ignored";
        const missing = [link.hasAttribute("href"), link.href, link.protocol, link.origin];
        link.href = "";
        const empty = [link.pathname, link.origin];
        link.href = "https://[invalid";
        link.pathname = "/ignored";
        const invalid = [String(link), link.protocol, link.hostname, link.pathname, link.origin];
        link.href = "mailto:letters@example.org";
        link.pathname = "ignored";
        link.host = "ignored.example";
        link.port = "8000";
        link.search = "subject=Hi";
        const opaque = [link.href, link.origin, link.pathname];
        link.removeAttribute("href");
        document.getElementById("log").textContent = JSON.stringify([
            missing, empty, invalid, opaque, String(link), link.search
        ]);
        </script>"#,
        true,
    )
    .await;
    let result: Value = serde_json::from_str(tab.text().as_str().unwrap()).unwrap();
    assert_eq!(
        result,
        json!([
            [false, "", ":", ""],
            ["/root/", "https://example.org"],
            ["https://[invalid", ":", "", "", ""],
            [
                "mailto:letters@example.org?subject=Hi",
                "null",
                "letters@example.org"
            ],
            "",
            ""
        ])
    );
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn url_objects_keep_search_params_live_without_navigating() {
    let mut tab = Tab::open(r#"<output id="log"></output><script>
        const url = new URL("a b?x=1&x=2", "https://EXAMPLE.org:443/docs/");
        const params = url.searchParams;
        params.delete("x", "1");
        params.append("tag", "a b");
        params.sort();
        const first = url.href;
        url.href = "https://example.org/other?room=blue";
        params.set("room", "green");
        url.hash = "part";
        let caught = false;
        try { params.append("tooLong", "x".repeat(17000)); } catch (e) { caught = e instanceof TypeError; }
        document.getElementById("log").textContent = JSON.stringify([
            first, url, params === url.searchParams, params.has("room","green"),
            URL.canParse("relative"), URL.parse("bad"), caught, params.size
        ]);
        </script>"#, true).await;
    let result: Value = serde_json::from_str(tab.text().as_str().unwrap()).unwrap();
    assert_eq!(
        result,
        json!([
            "https://example.org/docs/a%20b?tag=a+b&x=2",
            "https://example.org/other?room=green#part",
            true,
            true,
            false,
            null,
            true,
            1
        ])
    );
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn optional_route_fields_do_not_abort_navigation() {
    let mut tab = Tab::open(
        r#"<output id="log"></output>
        <script>
        history.replaceState({route:"list",locale:undefined,items:[undefined,1]}, "", "/list");
        document.getElementById("log").textContent = JSON.stringify(history.state);
        </script>"#,
        true,
    )
    .await;
    let state: Value = serde_json::from_str(tab.text().as_str().unwrap()).unwrap();
    assert_eq!(state, json!({"route":"list","items":[null,1]}));
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn wrong_origin_or_oversize_state_leaves_journal_unchanged() {
    let mut tab=Tab::open(r#"
        <output id="log"></output>
        <script>
        let rejected=0;
        for (const url of ["https://example.com/x","data:text/plain,x","http://a@"+location.host+"/x"]) {
            try { history.pushState({bad:true},'',url); } catch { rejected++; }
        }
        try { history.replaceState("x".repeat(65537),'','/long'); } catch { rejected++; }
        document.getElementById('log').textContent=[rejected, history.length, history.state===null, location.pathname].join(' ');
        </script>"#,true).await;
    assert_eq!(tab.text(), "4 1 true /");
    tab.client.error("dashdom_go_back", json!({}));
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn history_state_identity_tracks_successful_commits_and_live_traversal() {
    let mut tab = Tab::open(
        r#"<output id="log"></output><script>
        const out = document.querySelector('#log');
        const source = {route:'search', nested:{id:7}};
        History.prototype.replaceState.call(history, source, '', '/find');
        source.nested.id = 10;
        const active = history.state;
        const checks = [history instanceof History, active !== source, active.nested.id === 7];
        active.nested.id = 21;
        checks.push(history.state === active, history.state.nested.id === 21);
        try { history.pushState({}, '', 'https://example.org/other'); } catch {}
        try { history.replaceState('x'.repeat(65537), '', '/long'); } catch {}
        checks.push(active === history.state, location.pathname === '/find', history.length === 1);
        History.prototype.pushState.call(history, {route:'next',nested:{id:8}}, '', '/next');
        checks.push(active !== history.state, history.state.route === 'next');
        out.textContent = checks.map(Number).join('');
        window.onpopstate = e => {
            out.textContent = [e instanceof PopStateEvent, e instanceof Event,
                e.state === history.state, e.state.route, e.state.nested.id, location.pathname].join(' ');
            e.state.nested.id = 99;
        };
        </script>"#,
        true,
    )
    .await;
    assert_eq!(tab.text(), "1111111111");
    tab.client.call("dashdom_go_back", json!({}));
    assert_eq!(tab.text(), "true true true search 7 /find");
    tab.client.call("dashdom_go_forward", json!({}));
    assert_eq!(tab.text(), "true true true next 8 /next");
    tab.client.call("dashdom_go_back", json!({}));
    assert_eq!(tab.text(), "true true true search 7 /find");
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn router_events_preserve_complete_fragments_and_omit_duplicate_hash_changes() {
    let mut tab = Tab::open(
        r##"<output id="log"></output><script>
        const start = location.href, events = [], local = {tab:1};
        const sample = new HashChangeEvent('hashchange', {oldURL:'from', newURL:'to'});
        events.push(sample.oldURL, sample.newURL, new PopStateEvent('popstate', {state:local}).state === local);
        window.onpopstate = e => events.push(e instanceof PopStateEvent ? 'pop' : 'bad');
        window.onhashchange = e => events.push(e instanceof HashChangeEvent && e instanceof Event
            ? e.oldURL.slice(start.length) + '>' + e.newURL.slice(start.length) : 'bad');
        location.hash = 'tab#one';
        location.hash = 'tab#two';
        location.hash = 'tab#two';
        history.pushState(local, '', '#tab#two');
        history.back();
        history.back();
        document.querySelector('#log').textContent = JSON.stringify(events);
        </script>"##,
        true,
    )
    .await;
    let events: Value = serde_json::from_str(tab.text().as_str().unwrap()).unwrap();
    assert_eq!(
        events,
        json!([
            "from",
            "to",
            true,
            "pop",
            ">#tab#one",
            "pop",
            "#tab#one>#tab#two",
            "pop",
            "pop",
            "#tab#two>#tab#one"
        ])
    );
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn quirks_documents_use_the_body_as_the_scrolling_element() {
    let mut tab = Tab::open(
        r#"<output id="log"></output><script>
        const root = document.scrollingElement;
        root.scrollTop = 10;
        document.getElementById("log").textContent =
            [document.compatMode, root === document.body, root.scrollTop].join(" ");
        </script>"#,
        true,
    )
    .await;
    assert_eq!(tab.text(), "BackCompat true 0");
    tab.finish(&["/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn scroll_restoration_preference_follows_each_entry_without_rendering_or_reloads() {
    let mut tab = Tab::open(
        r#"<output id="log"></output><script>
        const list = [], save = () => list.push(history.scrollRestoration);
        save();
        history.scrollRestoration = 'manual';
        history.pushState({}, '', '/detail');
        save();
        history.scrollRestoration = 'auto';
        history.replaceState(null, '', '/renamed');
        save();
        history.back();
        save();
        history.forward();
        save();
        history.back();
        history.pushState(null, '', '/branch');
        history.scrollRestoration = 'unrecognized';
        history.go(0);
        history.forward();
        save();
        list.push(history.length, location.pathname, scrollX, scrollY);
        document.querySelector('#log').textContent = list.join(' ');
        </script>"#,
        true,
    )
    .await;
    assert_eq!(
        tab.text(),
        "auto manual auto manual auto manual 2 /branch 0 0"
    );
    tab.finish(&["/"]);
}
