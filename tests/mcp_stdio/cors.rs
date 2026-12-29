//! Two ports on the same loopback host are different origins but share cookies.
use super::Client;
use serde_json::json;
use std::sync::{Arc, Mutex};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

struct Origins {
    page: String,
    assets: String,
    calls: Arc<Mutex<Vec<String>>>,
    server: tokio::task::JoinHandle<()>,
}

impl Drop for Origins {
    fn drop(&mut self) {
        self.server.abort();
    }
}

impl Origins {
    async fn start() -> Self {
        let site = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let cdn = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let page = format!("http://{}", site.local_addr().unwrap());
        let assets = format!("http://{}", cdn.local_addr().unwrap());
        let calls = Arc::new(Mutex::new(Vec::new()));
        let log = calls.clone();
        let origin = page.clone();
        let asset_origin = assets.clone();
        let server = tokio::spawn(async move {
            loop {
                let (foreign, socket) = tokio::select! {
                    conn = site.accept() => (false, conn.unwrap().0),
                    conn = cdn.accept() => (true, conn.unwrap().0),
                };
                let mut socket = BufReader::new(socket);
                let mut headers = String::new();
                while !headers.ends_with("\r\n\r\n") {
                    assert_ne!(socket.read_line(&mut headers).await.unwrap(), 0);
                }
                let path = headers.split_whitespace().nth(1).unwrap();
                let mut status = "200 OK";
                let mut mime = "text/html";
                let mut extra = String::new();
                let body = if foreign {
                    log.lock().unwrap().push(headers.to_ascii_lowercase());
                    mime = "text/javascript";
                    extra.push_str("Set-Cookie: tab=foreign; Path=/\r\n");
                    let acao = match path {
                        "/missing" | "/no-permission" | "/bad/child.js" => None,
                        "/duplicate" => Some("*\r\nAccess-Control-Allow-Origin: *"),
                        "/joined" => Some("*, *"),
                        "/wrong" => Some("http://127.0.0.1"),
                        "/null" => Some("null"),
                        "/lib/app.js" | "/bad/app.js" => Some("*"),
                        _ => Some(origin.as_str()),
                    };
                    if let Some(value) = acao {
                        extra.push_str(&format!("Access-Control-Allow-Origin: {value}\r\n"));
                    }
                    match path {
                        "/entry" | "/no-permission" | "/return" => {
                            status = "302 Found";
                            if path == "/return" {
                                extra.push_str(&format!("Location: {origin}/returned\r\n"));
                            } else {
                                extra.push_str("Location: /lib/app.js\r\n");
                            }
                            String::new()
                        }
                        "/lib/app.js" | "/bad/app.js" => r#"
                            import { value } from './child.js';
                            document.querySelector('output').textContent = value + '|' + document.cookie;
                        "#.into(),
                        _ => "export const value = 'loaded';".into(),
                    }
                } else {
                    match path {
                        "/via" => "<output></output><script type=module src='/local'></script>".into(),
                        "/local" => {
                            status = "302 Found";
                            extra = format!("Location: {assets}/entry\r\n");
                            String::new()
                        }
                        "/returned" => {
                            log.lock().unwrap().push("unexpected return".into());
                            mime = "text/javascript";
                            String::new()
                        }
                        "/cookie" => "<body><script>document.body.textContent = document.cookie</script>".into(),
                        "/classic" => format!("<script src='{assets}/classic'></script>"),
                        "/fetch" => format!("<body><script>fetch('{assets}/data').catch(() => document.body.id='blocked')</script>"),
                        "/lazy" | "/lazy-denied" => {
                            let file = if path == "/lazy" { "child.js" } else { "missing" };
                            extra.push_str("Set-Cookie: tab=local; Path=/\r\n");
                            format!(r#"<output></output><script>
                                const out = document.querySelector('output');
                                function done(value) {{
                                    out.textContent = value + '|' + document.cookie;
                                    out.id = 'done';
                                }}
                                import('{assets}/{file}').then(m => done(m.value), () => done('denied'));
                            </script>"#)
                        }
                        _ => {
                            extra.push_str("Set-Cookie: tab=local; Path=/\r\n");
                            format!("<output></output><script type=module src='{assets}{path}'></script>")
                        }
                    }
                };
                let reply = format!("HTTP/1.1 {status}\r\nContent-Type: {mime}\r\n{extra}Connection: close\r\n\r\n{body}");
                socket
                    .into_inner()
                    .write_all(reply.as_bytes())
                    .await
                    .unwrap();
            }
        });
        Self {
            page,
            assets: asset_origin,
            calls,
            server,
        }
    }

    fn check_requests(&self, paths: &[&str]) {
        let requests = std::mem::take(&mut *self.calls.lock().unwrap());
        assert_eq!(requests.len(), paths.len(), "{requests:?}");
        for (request, path) in requests.iter().zip(paths) {
            assert!(
                request.starts_with(&format!("get {path} http/1.1\r\n")),
                "{request}"
            );
            let origins: Vec<_> = request
                .lines()
                .filter_map(|line| line.strip_prefix("origin: "))
                .collect();
            assert_eq!(origins, [self.page.as_str()]);
            assert!(!request.contains("\r\ncookie:"), "{request}");
        }
    }

    fn check_lazy(&self, client: &mut Client, path: &str, expected: &str) {
        client.call(
            "dashdom_navigate",
            json!({"url":format!("{}{path}", self.page)}),
        );
        let page = client.call(
            "dashdom_wait",
            json!({"selector":"#done","timeout_ms":3000}),
        );
        assert_eq!(page["text"], format!("{expected}|tab=local"));
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn origin_allowlist_applies_to_every_session_redirect_and_module_request() {
    let site = Origins::start().await;
    let mut client = Client::start_with_args(
        true,
        &["--allow-origin", &site.page, "--allow-cross-origin-modules"],
    );
    for args in [
        json!({"url":site.assets}),
        json!({"url":site.assets, "session_id":"other"}),
        json!({"url":site.assets, "session_id":"child", "frame_origin":site.assets}),
        // A document redirect and a module redirect both lead to the second port.
        json!({"url":format!("{}/local", site.page)}),
        json!({"url":format!("{}/via", site.page)}),
        json!({"url":format!("{}/entry", site.page)}),
    ] {
        let message = client.error("dashdom_navigate", args);
        assert!(message.contains("allowlist"), "{message}");
    }
    let message = client.error(
        "dashdom_workflow",
        json!({"url":site.assets, "selector":"body"}),
    );
    assert!(message.contains("allowlist"), "{message}");
    site.check_lazy(&mut client, "/lazy", "denied");
    client.finish();
    site.check_requests(&[]);

    // Listing both origins doesn't switch on cross-origin module transport.
    let both = ["--allow-origin", &site.page, "--allow-origin", &site.assets];
    let mut client = Client::start_with_args(true, &both);
    site.check_lazy(&mut client, "/lazy", "denied");
    client.finish();
    site.check_requests(&[]);

    let mut args = both.to_vec();
    args.push("--allow-cross-origin-modules");
    let mut client = Client::start_with_args(true, &args);
    site.check_lazy(&mut client, "/lazy", "loaded");
    site.check_requests(&["/child.js"]);
    // A frame remains bound to its own origin even when both are admitted.
    client.call(
        "dashdom_navigate",
        json!({"url":format!("{}/cookie", site.page), "session_id":"child", "frame_origin":site.page}),
    );
    let message = client.error(
        "dashdom_navigate",
        json!({"url":format!("{}/local", site.page), "session_id":"child"}),
    );
    assert!(message.contains("cross-origin"), "{message}");
    client.finish();
    site.check_requests(&[]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn only_opted_in_modules_may_request_another_origin() {
    let site = Origins::start().await;
    let mut client = Client::start(true);
    for path in ["/entry", "/via"] {
        let message = client.error(
            "dashdom_navigate",
            json!({"url":format!("{}{path}", site.page)}),
        );
        assert!(message.contains("cross-origin"), "{message}");
    }
    site.check_lazy(&mut client, "/lazy", "denied");
    client.finish();
    site.check_requests(&[]);

    let mut client = Client::start_with_args(true, &["--allow-cross-origin-modules"]);
    site.check_lazy(&mut client, "/lazy", "loaded");
    site.check_requests(&["/child.js"]);
    site.check_lazy(&mut client, "/lazy-denied", "denied");
    site.check_requests(&["/missing"]);
    for path in ["/entry", "/via"] {
        let page = client.call(
            "dashdom_navigate",
            json!({"url":format!("{}{path}", site.page)}),
        );
        assert_eq!(page["text"], "loaded|tab=local");
        site.check_requests(&["/entry", "/lib/app.js", "/lib/child.js"]);
    }
    let message = client.error(
        "dashdom_navigate",
        json!({"url":format!("{}/classic", site.page)}),
    );
    assert!(message.contains("cross-origin"), "{message}");
    client.call(
        "dashdom_navigate",
        json!({"url":format!("{}/fetch", site.page)}),
    );
    client.call(
        "dashdom_wait",
        json!({"selector":"#blocked","timeout_ms":3000}),
    );
    client.finish();
    site.check_requests(&[]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn foreign_redirects_and_dependencies_each_need_permission() {
    let site = Origins::start().await;
    let mut client = Client::start_with_args(true, &["--allow-cross-origin-modules"]);
    for path in [
        "/wrong",
        "/null",
        "/missing",
        "/duplicate",
        "/joined",
        "/no-permission",
        "/return",
        "/bad/app.js",
    ] {
        let message = client.error(
            "dashdom_navigate",
            json!({"url":format!("{}{path}", site.page)}),
        );
        assert!(message.contains("cross-origin"), "{path}: {message}");
        if path == "/bad/app.js" {
            site.check_requests(&[path, "/bad/child.js"]);
        } else {
            site.check_requests(&[path]);
        }
        let page = client.call(
            "dashdom_navigate",
            json!({"url":format!("{}/cookie", site.page)}),
        );
        assert_eq!(page["text"], "tab=local");
    }
    client.finish();
}
