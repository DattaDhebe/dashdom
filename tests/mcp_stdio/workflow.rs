//! Exercise the complete workflow through stdio and count actual requests.
use super::{Client, Site, JAPANESE};
use serde_json::json;
use std::sync::{Arc, Mutex};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

const TOOL: &str = "dashdom_workflow";

async fn serve(other: String) -> (String, Arc<Mutex<Vec<String>>>) {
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
            let mut status = "200 OK".to_owned();
            let html = match path {
                "/form" => r#"<form action="/results">
                  <label>City <input name="city"></label>
                  <input aria-label="Date" name="date">
                  <button>Search</button></form>"#.to_owned(),
                "/results?city=New+York&date=Monday" => r#"<main>Loading</main>
                  <script>setTimeout(() => {
                    document.querySelector('main').innerHTML = '<p>First</p><p>Second</p>';
                  }, 50)</script>"#.to_owned(),
                "/duplicate" => "<button>Search</button><button>Search</button>".into(),
                "/replaced" => r#"<input aria-label="City" oninput="document.querySelector('form').innerHTML = '&lt;button&gt;Search&lt;/button&gt;'">
                  <form action="/unexpected"><button>Search</button></form>"#.to_owned(),
                "/cross" => format!("<form action='{other}'><button>Find</button></form>"),
                "/redirect" => {
                    status = format!("302 Found\r\nLocation: {other}");
                    String::new()
                }
                _ => "<p>Unexpected request</p>".to_owned(),
            };
            let reply = format!("HTTP/1.1 {status}\r\nContent-Type: text/html;charset=utf-8\r\nConnection: close\r\n\r\n{html}");
            let _ = reader.into_inner().write_all(reply.as_bytes()).await;
        }
    });
    (origin, requests)
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn workflow_fills_once_waits_and_returns_only_the_final_projection() {
    let (origin, requests) = serve(String::new()).await;
    let mut client = Client::start(true);
    let result = client.call(
        TOOL,
        json!({
            "session_id":"trip", "url":format!("{origin}/form"),
            "fields":[{"name":"City","value":"New York"},{"name":"Date","value":"Monday"}],
            "submit":"Search","wait_selector":"main p","wait_text":"Second",
            "selector":"p","limit":1
        }),
    );
    let snapshot = client.call("dashdom_snapshot", json!({"session_id":"trip"}));
    assert_eq!(
        result,
        json!({"url":snapshot["url"],"revision":snapshot["revision"],"texts":["First"]})
    );
    client.error("dashdom_snapshot", json!({}));
    client.finish();
    assert_eq!(
        *requests.lock().unwrap(),
        ["/form", "/results?city=New+York&date=Monday"]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn workflow_rejects_invalid_plans_before_navigation() {
    let site = Site::start(JAPANESE).await;
    let mut client = Client::start(true);
    for mut args in [
        json!({"selector":"[","submit":"Find"}),
        json!({"wait_selector":"["}),
        json!({"wait_text":"missing selector"}),
        json!({"idle_ms":5,"timeout_ms":5}),
        json!({"timeout_ms":100}),
        json!({"limit":101}),
        json!({"fields":[{"name":"A B","value":""},{"name":" A  B ","value":"2"}]}),
        json!({"fields":vec![json!({"name":"A","value":"1"});9]}),
        json!({"fields":[{"name":"A","value":"x".repeat(65536)},{"name":"B","value":"y"}]}),
        json!({"submit":" "}),
        json!({"unknown":1}),
    ] {
        args["url"] = json!(site.url("/search"));
        if args.get("selector").is_none() {
            args["selector"] = json!("p");
        }
        client.error(TOOL, args);
    }
    assert!(site.requests().is_empty());
    let result = client.call(
        TOOL,
        json!({"url":site.url("/static"),"javascript":false,"selector":"p"}),
    );
    assert_eq!(result["texts"], json!(["Original"]));
    client.finish();
    assert_eq!(site.requests(), ["GET /static"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn workflow_stops_on_ambiguous_or_replaced_controls_and_cross_origin_forms() {
    let other = Site::start(JAPANESE).await;
    let (origin, requests) = serve(other.url("/search")).await;
    let mut client = Client::start(true);
    let error = client.error(
        TOOL,
        json!({
            "url":format!("{origin}/duplicate"),"submit":"Search","selector":"p"
        }),
    );
    assert!(error.contains("ambiguous"), "{error}");
    let error = client.error(
        TOOL,
        json!({
            "url":format!("{origin}/replaced"),"fields":[{"name":"City","value":"Tokyo"}],
            "submit":"Search","selector":"p"
        }),
    );
    assert!(error.contains("revision"), "{error}");
    for path in ["/cross", "/redirect"] {
        let error = client.error(
            TOOL,
            json!({
                "url":format!("{origin}{path}"),"submit":"Find","selector":"p"
            }),
        );
        assert!(error.contains("cross-origin"), "{error}");
    }
    client.finish();
    assert_eq!(
        *requests.lock().unwrap(),
        ["/duplicate", "/replaced", "/cross", "/redirect"]
    );
    assert_eq!(other.requests(), ["GET /search"]);
}
