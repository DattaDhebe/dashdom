//! Exercise parser and dynamically inserted scripts through the public MCP tools.

use super::{keyboard::page, Client};
use serde_json::json;
use std::sync::{Arc, Mutex};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
    task::JoinHandle,
};

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn parser_writes_preserve_text_order_siblings_and_listeners() {
    let mut client = page(
        r#"<main><button>Inspect</button><script id="writer">
        const writer = document.getElementById('writer');
        const host = writer.parentNode, button = writer.previousSibling, tail = writer.nextSibling;
        const observer = new MutationObserver(() => {});
        observer.observe(host, {childList:true});
        const checks = {writer:document.currentScript === writer};
        button.addEventListener('click', () => {
            document.write('<b>late</b>');
            checks.click = document.currentScript === null;
            checks.inert = !window.nested;
            checks.ignored = !document.querySelector('b');
            checks.siblings = host.firstChild === button && host.lastChild === tail;
            document.getElementById('log').textContent = JSON.stringify(checks);
        });
        document.write('gate ');
        const first = writer.nextSibling;
        document.writeln('<em>', 7, '</em>');
        const gate = document.querySelector('em');
        document.write('<script>window.nested = true;<\/script>');
        const rows = observer.takeRecords();
        checks.order = Array.from(host.childNodes, node => node.data ?? node.localName);
        checks.gate = gate.textContent;
        checks.observed = rows.length === 3 && rows[0].previousSibling === writer &&
            rows[1].addedNodes[0] === gate && rows[1].previousSibling === first &&
            rows.every(row => row.target === host && row.nextSibling === tail && !row.removedNodes.length);
        queueMicrotask(() => {
            document.writeln('<b>microtask</b>');
            checks.microtask = document.currentScript === null;
        });
        </script>end</main>"#,
    )
    .await;
    client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Inspect"}}),
    );
    let log = client.call(
        "dashdom_extract",
        json!({"selector":"#log","text_only":true}),
    );
    assert_eq!(
        serde_json::from_str::<serde_json::Value>(log["texts"][0].as_str().unwrap()).unwrap(),
        json!({
            "writer":true, "click":true, "microtask":true, "inert":true, "ignored":true,
            "siblings":true, "observed":true, "gate":"7",
            "order":["button","script","gate ","em","\n","script","end"]
        })
    );
    client.finish();
}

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
    if (event.target !== first || window.order !== "first" ||
        document.currentScript !== null || document.querySelector("b")) return;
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

async fn script_site() -> (String, Arc<Mutex<Vec<String>>>, JoinHandle<()>) {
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
                "/head" => {
                    r#"<head>
                      <script>document.write('<p>One</p>')</script>
                      <script>document.write('<p>Two</p>')</script>
                    </head><body><p>Three</p><script>document.writeln('<p>Four</p>')</script>"#
                }
                "/writers" => {
                    r#"<main><script src="/blocking.js" id="blocking"></script>tail</main>
                    <output></output>
                    <script async src="/async.js"></script>
                    <script defer src="/defer.js"></script>
                    <script type="module">
                    document.write('<b>forbidden</b>');
                    if (document.currentScript === null) document.querySelector('output').textContent += 'M';
                    </script>"#
                }
                "/blocking.js" => {
                    mime = "text/javascript";
                    "document.write('<i>' + document.currentScript.id + '</i>');"
                }
                "/async.js" | "/defer.js" => {
                    mime = "text/javascript";
                    if path == "/async.js" {
                        "document.write('<b>forbidden</b>'); document.querySelector('output').textContent += 'A';"
                    } else {
                        "document.writeln('<b>forbidden</b>'); document.querySelector('output').textContent += 'D';"
                    }
                }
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
                    "document.write('<b>ignored</b>'); if (document.currentScript === first) window.order = 'first';"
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
    (base, requests, server)
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn only_blocking_classic_sources_can_write_during_navigation() {
    let (base, _, server) = script_site().await;
    let mut client = Client::start(true);
    client.call("dashdom_navigate", json!({"url":format!("{base}/writers")}));
    let result = client.call(
        "dashdom_extract",
        json!({"selector":"main > i, output, b","text_only":true}),
    );
    assert_eq!(result["texts"].as_array().unwrap().len(), 2, "{result}");
    assert_eq!(result["texts"][0], "blocking");
    let mut ran: Vec<_> = result["texts"][1].as_str().unwrap().chars().collect();
    ran.sort_unstable();
    assert_eq!(ran, ['A', 'D', 'M']);
    client.call("dashdom_navigate", json!({"url":format!("{base}/head")}));
    let paragraphs = client.call(
        "dashdom_extract",
        json!({"selector":"body > p","text_only":true}),
    );
    assert_eq!(paragraphs["texts"], json!(["One", "Two", "Three", "Four"]));
    client.finish();
    server.abort();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn dynamic_classic_scripts_load_once_under_the_document_policy() {
    let (base, requests, server) = script_site().await;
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
