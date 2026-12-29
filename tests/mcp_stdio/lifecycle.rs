//! Exercise readiness, late scripts and content published by an idle callback.

use super::Client;
use serde_json::json;
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

const PAGE: &str = r#"<main></main><output></output><script>
const trace = [document.readyState];
if (!document.hidden && !document.prerendering) trace.push(document.visibilityState);
document.addEventListener("readystatechange", () => trace.push(document.readyState));
window.addEventListener("error", () => trace.push("window-error"));
document.addEventListener("DOMContentLoaded", () => {
    trace.push("parsed");
    queueMicrotask(() => {
        trace.push("microtask");
        const script = document.createElement("script");
        script.src = "/throw.js";
        script.onload = () => {
            trace.push("chunk-load");
            const missing = document.createElement("script");
            missing.src = "/missing.js";
            missing.onerror = () => trace.push("missing-" + document.readyState);
            document.head.append(missing);
        };
        document.head.append(script);
    });
});
window.addEventListener("load", event => {
    if (event.currentTarget === window && event.target === document) trace.push("window-load");
});
window.addEventListener("pageshow", event => {
    if (event instanceof PageTransitionEvent && !event.persisted) trace.push("shown");
    const cancelled = requestIdleCallback(() => trace.push("unexpected"));
    cancelIdleCallback(cancelled);
    requestIdleCallback(async deadline => {
        if (deadline instanceof IdleDeadline && typeof deadline.didTimeout === "boolean" &&
            deadline.timeRemaining() >= 0 && deadline.timeRemaining() <= 50) trace.push("idle");
        document.querySelector("output").textContent = trace.join(" ");
        const response = await fetch("/departures");
        document.querySelector("main").textContent = await response.text();
    }, {timeout:100});
});
</script>"#;

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn lifecycle_waits_for_chunks_then_exposes_idle_content() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let server = tokio::spawn(async move {
        for (path, status, mime, body) in [
            ("/", "200 OK", "text/html", PAGE),
            (
                "/throw.js",
                "200 OK",
                "text/javascript",
                "trace.push('chunk'); throw new Error('private');",
            ),
            ("/missing.js", "404 Not Found", "text/plain", ""),
            (
                "/departures",
                "200 OK",
                "text/plain",
                "G24 departs at 10:25",
            ),
        ] {
            let (socket, _) = listener.accept().await.unwrap();
            let mut reader = BufReader::new(socket);
            let mut headers = String::new();
            while !headers.ends_with("\r\n\r\n") {
                assert_ne!(reader.read_line(&mut headers).await.unwrap(), 0);
            }
            assert_eq!(headers.split_whitespace().nth(1), Some(path));
            let reply = format!(
                "HTTP/1.1 {status}\r\nContent-Type: {mime}\r\nConnection: close\r\n\r\n{body}"
            );
            reader
                .into_inner()
                .write_all(reply.as_bytes())
                .await
                .unwrap();
        }
    });
    let mut client = Client::start(true);
    client.call("dashdom_navigate", json!({"url":base}));
    client.call(
        "dashdom_wait",
        json!({"selector":"main", "text":"G24 departs", "timeout_ms":3000}),
    );
    let content = client.call(
        "dashdom_extract",
        json!({"selector":"main, output","text_only":true}),
    );
    assert_eq!(content["texts"], json!([
        "G24 departs at 10:25",
        "loading visible interactive parsed microtask chunk window-error chunk-load missing-interactive complete window-load shown idle"
    ]));
    client.finish();
    server.await.unwrap();
}
