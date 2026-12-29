//! Exercise dynamically inserted script elements through the public MCP tools.

use super::Client;
use serde_json::json;
use std::sync::{Arc, Mutex};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

const PAGE: &str = r#"<base href="/chunks/"><output>initial</output><div></div><script>
const out = document.querySelector("output");
const create = () => document.createElement("script");
const detached = create();
detached.src = "detached.js";
const data = create();
data.type = "application/json";
data.src = "data.js";
const legacy = create();
legacy.noModule = true;
legacy.src = "legacy.js";
document.head.append(data, legacy);
document.querySelector("div").innerHTML = '<script src="inert.js"><\/script>';

const first = create();
first.src = "first.js";
first.addEventListener("load", event => {
    if (event.target !== first || window.order !== "first") return;
    const second = document.head.appendChild(create());
    second.onload = () => {
        if (window.order !== "first second") return;
        const missing = create();
        missing.onerror = () => {
            const protectedScript = create();
            protectedScript.src = "unverified.js";
            protectedScript.integrity = "sha256-invalid";
            protectedScript.onerror = () => out.textContent = window.order + " recovered";
            document.head.appendChild(protectedScript);
        };
        missing.src = "missing.js";
        document.head.insertBefore(missing, first);
    };
    second.setAttribute("src", "second.js");
});
const fragment = document.createDocumentFragment();
fragment.append(first);
document.body.append(fragment);
document.head.appendChild(first);
first.src = "twice.js";
</script>"#;

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn dynamic_classic_scripts_load_once_under_the_document_policy() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let requests = Arc::new(Mutex::new(Vec::new()));
    let log = requests.clone();
    let server = tokio::spawn(async move {
        loop {
            let (socket, _) = listener.accept().await.unwrap();
            let mut reader = BufReader::new(socket);
            let mut headers = String::new();
            while !headers.ends_with("\r\n\r\n") {
                assert_ne!(reader.read_line(&mut headers).await.unwrap(), 0);
            }
            let path = headers.split_whitespace().nth(1).unwrap();
            log.lock().unwrap().push(path.to_owned());
            let mut status = "200 OK";
            let mut mime = "text/html";
            let mut policy = "script-src 'self' 'unsafe-inline'; connect-src 'none'";
            let body = match path {
                "/" => PAGE,
                "/blocked" => {
                    policy = "script-src 'unsafe-inline'; connect-src 'self'";
                    r#"<output>initial</output><script>
                    const script = document.createElement("script");
                    script.src = "/forbidden.js";
                    script.onerror = () => document.querySelector("output").textContent = "blocked";
                    document.head.append(script);
                    </script>"#
                }
                "/chunks/first.js" => {
                    mime = "text/javascript";
                    "window.order = 'first';"
                }
                "/chunks/second.js" => {
                    mime = "application/javascript";
                    "window.order += ' second';"
                }
                _ => {
                    status = "404 Not Found";
                    ""
                }
            };
            let reply = format!("HTTP/1.1 {status}\r\nContent-Type: {mime}\r\nContent-Security-Policy: {policy}\r\nConnection: close\r\n\r\n{body}");
            reader
                .into_inner()
                .write_all(reply.as_bytes())
                .await
                .unwrap();
        }
    });
    let mut client = Client::start(true);
    let inert = client.call("dashdom_navigate", json!({"url":base, "javascript":false}));
    assert_eq!(inert["text"], "initial");
    for (path, expected) in [("/blocked", "blocked"), ("/", "first second recovered")] {
        client.call("dashdom_navigate", json!({"url":format!("{base}{path}")}));
        client.call(
            "dashdom_wait",
            json!({"selector":"output", "text":expected, "timeout_ms":3000}),
        );
    }
    client.finish();
    server.abort();
    assert_eq!(
        *requests.lock().unwrap(),
        [
            "/",
            "/blocked",
            "/",
            "/chunks/first.js",
            "/chunks/second.js",
            "/chunks/missing.js"
        ]
    );
}
