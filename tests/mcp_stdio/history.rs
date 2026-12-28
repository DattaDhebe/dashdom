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
