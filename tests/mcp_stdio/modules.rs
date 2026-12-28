//! Verify module linkage independently through the packaged browser's stdio API.

use super::Client;
use serde_json::json;
use std::sync::{Arc, Mutex};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

struct Modules {
    url: String,
    requests: Arc<Mutex<Vec<String>>>,
    release: Arc<tokio::sync::Notify>,
    server: tokio::task::JoinHandle<()>,
}

impl Drop for Modules {
    fn drop(&mut self) {
        self.server.abort();
    }
}

impl Modules {
    async fn start() -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let address = listener.local_addr().unwrap();
        let url = format!("http://{address}");
        let requests = Arc::new(Mutex::new(Vec::new()));
        let log = requests.clone();
        let release = Arc::new(tokio::sync::Notify::new());
        let gate = release.clone();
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
                let mut extra = String::new();
                let body = match path {
                    "/pages/index" => {
                        extra = "Set-Cookie: module=known; Path=/\r\n".into();
                        r#"<output>pending</output>
                        <template><script type="module" src="/unused"></script></template>
                        <script nomodule src="/unused"></script>
                        <script type="module" src="../entry"></script>
                        <script>globalThis.trace = ["classic"];</script>
                        <script type="module" src="/entry"></script>
                        <script type=" MODULE ">
                          import { count } from "../bundle/state.js";
                          await new Promise(resolve => setTimeout(resolve, 5));
                          const target = document.querySelector("output");
                          target.textContent = [...trace, count, import.meta.url].join("|");
                          target.id = "done";
                        </script>"#
                            .to_owned()
                    }
                    "/entry" | "/escape" => {
                        status = "302 Found";
                        extra = if path == "/entry" {
                            "Location: /bundle/main.js\r\n".into()
                        } else {
                            format!(
                                "Location: http://localhost:{}/forbidden\r\n",
                                address.port()
                            )
                        };
                        String::new()
                    }
                    "/bundle/main.js" => {
                        mime = "application/javascript; charset=UTF-8";
                        r#"import { increment } from "./state.js";
                           increment();
                           trace.push(import.meta.url);"#
                            .into()
                    }
                    "/bundle/state.js" => {
                        mime = "Text/JavaScript";
                        let headers = headers.to_ascii_lowercase();
                        assert!(headers.contains("accept-language: ja-jp"));
                        assert!(headers.contains("cookie: module=known"));
                        r#"trace.push("東京");
                           export let count = 0;
                           export function increment() { count++; }"#
                            .into()
                    }
                    "/lazy" => r#"<button>Load</button><output>idle</output>
                        <script type=module>
                          import { counter } from './shared.js';
                          const out = document.querySelector('output');
                          document.querySelector('button').onclick = async () => {
                            const first = import('./part.js');
                            const second = import('/part.js');
                            setTimeout(() => out.id = 'waiting', 1);
                            const [a,b] = await Promise.all([first,second]);
                            const again = await import('/part.js');
                            out.textContent = [a === b, b === again, a.value, counter, a.url].join('|');
                            out.id = 'ready';
                          }
                        </script>"#.into(),
                    "/shared.js" => {
                        mime = "text/javascript";
                        "export let counter = 0; export function bump() { return ++counter }".into()
                    }
                    "/part.js" => {
                        gate.notified().await;
                        mime = "text/javascript";
                        "import { bump } from './shared.js'; import { x } from './nested.js';
                         export const value = x + bump(); export const url = import.meta.url;".into()
                    }
                    "/nested.js" => {
                        mime = "application/javascript";
                        "export const x = 41;".into()
                    }
                    "/classic" => "<output></output><script src='/code/start.js'></script>".into(),
                    "/code/start.js" => {
                        mime = "text/javascript";
                        r#"setTimeout(async () => {
                            const mod = await import('./chunk.js');
                            const out = document.querySelector('output');
                            out.textContent = await mod.more();
                            out.id = 'ready';
                        }, 0);"#.into()
                    }
                    "/code/chunk.js" => {
                        mime = "text/javascript";
                        "export async function more() { return (await import('../nested.js')).x; }".into()
                    }
                    "/recover" => r#"<output></output><script type=module>
                        const errors = [];
                        for (const key of ['./html','./404.js','./404.js','unknown','./broken.js','./fails.js']) {
                            try { await import(key); } catch (error) { errors.push(key); }
                        }
                        const out = document.querySelector('output');
                        out.textContent = [errors.length, (await import('./nested.js')).x].join('|');
                        out.id = 'ready';
                    </script>"#.into(),
                    "/broken.js" => {
                        mime = "text/javascript";
                        "export const = 4;".into()
                    }
                    "/fails.js" => {
                        mime = "text/javascript";
                        "throw new Error('fixture failure');".into()
                    }
                    "/slow" => "<output>start</output><script>import('./part.js')</script>".into(),
                    "/bad-mime" => "<script type=module src='/html'></script>".into(),
                    "/html" => "globalThis.shouldNotRun = true".into(),
                    "/redirect" => "<script type=module>import '/escape'</script>".into(),
                    "/cross" => format!(
                        "<script type=module>import 'http://localhost:{}/forbidden'</script>",
                        address.port()
                    ),
                    "/cross-base" => format!(
                        "<base href='http://localhost:{}/'><script type=module src='forbidden'></script>",
                        address.port()
                    ),
                    "/cross-classic" => format!(
                        "<base href='http://localhost:{}/'><script src='forbidden'></script>",
                        address.port()
                    ),
                    "/bare" => "<script type=module>import 'secret-package'</script>".into(),
                    "/missing" => "<script type=module>import './404.js'</script>".into(),
                    "/error" => "<script type=module>throw Error('secret-message')</script>".into(),
                    "/many" => format!(
                        "<script type=module>import '/more.js'</script>{}",
                        "<script></script>".repeat(63)
                    ),
                    "/many-lazy" => format!(
                        "<output>pending</output><script>import('/more.js').catch(() => {{
                            const out = document.querySelector('output');
                            out.textContent = 'limited'; out.id = 'ready';
                        }})</script>{}", "<script></script>".repeat(63)
                    ),
                    _ => {
                        status = "404 Not Found";
                        String::new()
                    }
                };
                let response = format!("HTTP/1.1 {status}\r\nContent-Type: {mime}\r\n{extra}Content-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len());
                reader
                    .into_inner()
                    .write_all(response.as_bytes())
                    .await
                    .unwrap();
            }
        });
        Self {
            url,
            requests,
            release,
            server,
        }
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn lazy_import_yields_to_timers_and_shares_static_dependencies() {
    let site = Modules::start().await;
    let mut client = Client::start(true);
    client.call(
        "dashdom_navigate",
        json!({"url":format!("{}/lazy",site.url)}),
    );
    client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Load"}}),
    );
    client.call(
        "dashdom_wait",
        json!({"selector":"#waiting","timeout_ms":3000}),
    );
    site.release.notify_one();
    let ready = client.call(
        "dashdom_wait",
        json!({"selector":"#ready","timeout_ms":3000}),
    );
    assert!(
        ready["text"]
            .as_str()
            .unwrap()
            .contains(&format!("true|true|42|1|{}/part.js", site.url)),
        "{ready}"
    );
    client.finish();
    assert_eq!(
        *site.requests.lock().unwrap(),
        ["/lazy", "/shared.js", "/part.js", "/nested.js"]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn dynamic_import_uses_the_callers_script_url() {
    let site = Modules::start().await;
    let mut client = Client::start(true);
    client.call(
        "dashdom_navigate",
        json!({"url":format!("{}/classic",site.url)}),
    );
    let ready = client.call(
        "dashdom_wait",
        json!({"selector":"#ready","timeout_ms":3000}),
    );
    assert_eq!(ready["text"], "41");
    client.finish();
    assert_eq!(
        *site.requests.lock().unwrap(),
        ["/classic", "/code/start.js", "/code/chunk.js", "/nested.js"]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn dynamic_import_rejections_are_catchable_and_cached() {
    let site = Modules::start().await;
    let mut client = Client::start(true);
    client.call(
        "dashdom_navigate",
        json!({"url":format!("{}/recover",site.url)}),
    );
    let ready = client.call(
        "dashdom_wait",
        json!({"selector":"#ready","timeout_ms":3000}),
    );
    assert_eq!(ready["text"], "6|41");
    client.finish();
    assert_eq!(
        *site.requests.lock().unwrap(),
        [
            "/recover",
            "/html",
            "/404.js",
            "/broken.js",
            "/fails.js",
            "/nested.js"
        ]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn closing_page_drops_unfinished_module_jobs() {
    let site = Modules::start().await;
    let mut client = Client::start(true);
    client.call(
        "dashdom_navigate",
        json!({"url":format!("{}/slow",site.url)}),
    );
    client.call("dashdom_close_page", json!({}));
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn late_import_respects_the_existing_script_limit() {
    let site = Modules::start().await;
    let mut client = Client::start(true);
    client.call(
        "dashdom_navigate",
        json!({"url":format!("{}/many-lazy",site.url)}),
    );
    let ready = client.call(
        "dashdom_wait",
        json!({"selector":"#ready","timeout_ms":3000}),
    );
    assert_eq!(ready["text"], "limited");
    client.finish();
    assert_eq!(*site.requests.lock().unwrap(), ["/many-lazy"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn module_graph_is_deferred_cached_and_relative_to_the_final_response() {
    let site = Modules::start().await;
    let mut client = Client::start(true);
    let url = format!("{}/pages/index", site.url);
    for _ in 0..2 {
        client.call("dashdom_navigate", json!({"url":url,"language":"ja-JP"}));
        let ready = client.call(
            "dashdom_wait",
            json!({"selector":"#done","timeout_ms":3000}),
        );
        assert_eq!(
            ready["text"],
            format!("classic|東京|{}/bundle/main.js|1|{url}", site.url)
        );
        assert_eq!(
            std::mem::take(&mut *site.requests.lock().unwrap()),
            [
                "/pages/index",
                "/entry",
                "/bundle/main.js",
                "/bundle/state.js"
            ]
        );
    }
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn module_failures_do_not_replace_the_page_or_expose_source() {
    let site = Modules::start().await;
    let mut client = Client::start(true);
    let initial = client.call(
        "dashdom_navigate",
        json!({
            "url":format!("{}/pages/index",site.url),"javascript":false
        }),
    );
    assert_eq!(initial["text"], "pending");
    for (path, expected) in [
        ("/bad-mime", "mime"),
        ("/cross", "cross-origin"),
        ("/cross-base", "cross-origin"),
        ("/cross-classic", "cross-origin"),
        ("/redirect", "cross-origin"),
        ("/bare", "bare module"),
        ("/missing", "http 404"),
        ("/error", "module"),
        ("/many", "too many scripts"),
    ] {
        let error = client.error(
            "dashdom_navigate",
            json!({"url":format!("{}{path}",site.url)}),
        );
        assert!(
            error.contains(expected) && !error.contains("secret"),
            "{path}: {error}"
        );
        assert_eq!(client.call("dashdom_snapshot", json!({})), initial);
    }
    client.finish();
    assert_eq!(
        *site.requests.lock().unwrap(),
        [
            "/pages/index",
            "/bad-mime",
            "/html",
            "/cross",
            "/cross-base",
            "/cross-classic",
            "/redirect",
            "/escape",
            "/bare",
            "/missing",
            "/404.js",
            "/error",
            "/many"
        ]
    );
}
