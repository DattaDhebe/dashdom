//! Check observable History API behavior against real stdio requests.
use super::Client;
use serde_json::{json, Value};
use std::sync::{Arc, Mutex};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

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
