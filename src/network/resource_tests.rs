//! Local document and subresource fixtures for CSP and script response checks.
use super::*;
use crate::browser::Browser;
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
    task::JoinHandle,
};

#[test]
fn nosniff_and_script_mime_require_exact_tokens() {
    let mut headers = header::HeaderMap::new();
    assert!(!nosniff(&headers));
    assert!(!javascript_mime(&headers));
    headers.append(
        "x-content-type-options",
        HeaderValue::from_static("not-nosniff"),
    );
    assert!(!nosniff(&headers));
    headers.append(
        "x-content-type-options",
        HeaderValue::from_static("other, NoSnIfF"),
    );
    assert!(nosniff(&headers));
    headers.insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static("text/javascript-extra"),
    );
    assert!(!javascript_mime(&headers));
    headers.insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static("Text/JavaScript; charset=utf-8"),
    );
    assert!(javascript_mime(&headers));
    headers.append(header::CONTENT_TYPE, HeaderValue::from_static("text/plain"));
    assert!(!javascript_mime(&headers));
}

struct Site {
    base: Url,
    requests: Arc<StdMutex<Vec<String>>>,
    server: JoinHandle<()>,
}

impl Drop for Site {
    fn drop(&mut self) {
        self.server.abort();
    }
}

impl Site {
    async fn start() -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let base = Url::parse(&format!("http://{}/", listener.local_addr().unwrap())).unwrap();
        let requests = Arc::new(StdMutex::new(Vec::new()));
        let log = requests.clone();
        let server = tokio::spawn(async move {
            loop {
                let (stream, _) = listener.accept().await.unwrap();
                let (reader, mut writer) = stream.into_split();
                let mut lines = BufReader::new(reader).lines();
                let line = lines.next_line().await.unwrap().unwrap();
                let path = line.split_whitespace().nth(1).unwrap();
                while lines
                    .next_line()
                    .await
                    .unwrap()
                    .is_some_and(|s| !s.is_empty())
                {}
                log.lock().unwrap().push(path.to_owned());
                let mut status = "200 OK";
                let mut mime = "text/html";
                let mut extra = "X-Content-Type-Options: nosniff\r\n";
                let code = "document.querySelector('output').textContent = 'executed';";
                let body = match path {
                    "/ok" => "<output>initial</output><script src='/assets/redirect'></script>",
                    "/blocked" => "<output>initial</output><script src='/assets/plain'></script>",
                    "/dynamic" => {
                        r#"<output>initial</output><script>
                        const element = document.createElement('script');
                        element.src = '/assets/plain';
                        element.onerror = () => document.querySelector('output').textContent = 'blocked';
                        document.head.append(element);
                    </script>"#
                    }
                    "/assets/redirect" => {
                        status = "302 Found";
                        extra = "Location: /assets/ok.js\r\nX-Content-Type-Options: nosniff\r\n";
                        ""
                    }
                    "/assets/leave" => {
                        status = "302 Found";
                        extra = "Location: /outside.js\r\n";
                        ""
                    }
                    "/assets/ok.js" | "/outside.js" => {
                        mime = "application/javascript";
                        code
                    }
                    "/assets/plain" | "/assets/legacy" => {
                        mime = "text/plain";
                        if path == "/assets/legacy" {
                            extra = "";
                        }
                        code
                    }
                    _ => {
                        status = "404 Not Found";
                        ""
                    }
                };
                let reply = format!(
                    "HTTP/1.1 {status}\r\nContent-Type: {mime}\r\n{extra}Content-Length: {}\r\nConnection: close\r\n\r\n{body}",
                    body.len()
                );
                writer.write_all(reply.as_bytes()).await.unwrap();
            }
        });
        Self {
            base,
            requests,
            server,
        }
    }
}

#[tokio::test]
async fn csp_resource_paths_are_checked_on_each_redirect_before_sending() {
    let site = Site::start().await;
    let mut network = Network::new(NetworkPolicy::new(true));
    let base = &site.base;
    network.content.add(&format!(
        "connect-src {base}assets/; script-src {base}assets/"
    ));
    for kind in [
        Destination::Connect,
        Destination::Script,
        Destination::Module,
    ] {
        let valid = network
            .fetch_for(Request::get("/assets/redirect"), Some(base), kind)
            .await
            .unwrap();
        assert_eq!(valid.url.path(), "/assets/ok.js");
        let blocked = network
            .fetch_for(Request::get("/assets/leave"), Some(base), kind)
            .await;
        assert!(matches!(blocked, Err(BrowserError::ContentPolicy)));
    }
    assert_eq!(
        *site.requests.lock().unwrap(),
        ["/assets/redirect", "/assets/ok.js", "/assets/leave"].repeat(3)
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn nosniff_applies_to_static_and_dynamic_scripts_but_not_fetch() {
    let site = Site::start().await;
    let mut browser = Browser::new(NetworkPolicy::new(true));
    let address = |path| site.base.join(path).unwrap().to_string();
    let page = browser.navigate(&address("/ok")).await.unwrap();
    assert_eq!(page.text, "executed");
    assert!(matches!(
        browser.navigate(&address("/blocked")).await,
        Err(BrowserError::ContentPolicy)
    ));
    browser.navigate(&address("/dynamic")).await.unwrap();
    browser
        .wait("output", Some("blocked"), Duration::from_secs(3))
        .await
        .unwrap();

    let network = Network::new(NetworkPolicy::new(true));
    let plain = network
        .fetch_for(
            Request::get("/assets/plain"),
            Some(&site.base),
            Destination::Connect,
        )
        .await
        .unwrap();
    let legacy = network
        .fetch_for(
            Request::get("/assets/legacy"),
            Some(&site.base),
            Destination::Script,
        )
        .await
        .unwrap();
    assert_eq!(plain.body, legacy.body);
    let module = network
        .fetch_module(Request::get("/assets/legacy"), &site.base)
        .await;
    assert!(matches!(module, Err(BrowserError::Script(_))));
}
