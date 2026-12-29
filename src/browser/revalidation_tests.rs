//! A fixture-only permission lets the tests observe native 200 and 304 GETs.
use super::*;
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
    sync::mpsc,
};

fn ok(tag: &str, text: &str) -> String {
    format!(
        "200 OK\r\nContent-Type: text/html\r\nContent-Length: {}\r\nCache-Control: public, max-age=0\r\nETag: \"{tag}\"\r\n\r\n{text}",
        text.len()
    )
}

fn unchanged(tag: &str) -> String {
    format!("304 Not Modified\r\nETag: \"{tag}\"\r\n\r\n")
}

struct Site {
    origin: String,
    requests: mpsc::Receiver<String>,
    handle: tokio::task::JoinHandle<()>,
}

impl Site {
    async fn new(responses: Vec<String>) -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let origin = format!("http://{}", listener.local_addr().unwrap());
        let (tx, requests) = mpsc::channel(responses.len());
        let handle = tokio::spawn(async move {
            for response in responses {
                let (stream, _) = listener.accept().await.unwrap();
                let mut stream = BufReader::new(stream);
                let mut request = String::new();
                while !request.ends_with("\r\n\r\n") {
                    assert_ne!(stream.read_line(&mut request).await.unwrap(), 0);
                }
                tx.send(request.to_ascii_lowercase()).await.unwrap();
                if response.is_empty() {
                    // The test drops its in-progress navigation while the GET waits.
                    std::future::pending::<()>().await;
                }
                let wire =
                    format!("HTTP/1.1 {response}").replacen("\r\n", "\r\nConnection: close\r\n", 1);
                stream.get_mut().write_all(wire.as_bytes()).await.unwrap();
                stream.get_mut().shutdown().await.unwrap();
            }
        });
        Self {
            origin,
            requests,
            handle,
        }
    }

    fn tab(&self) -> Browser {
        let policy = NetworkPolicy::new(true)
            .with_allowed_origins([&self.origin])
            .unwrap();
        let mut tab = Browser::new(policy);
        Arc::make_mut(&mut tab.network).revalidation_fixture = true;
        tab
    }

    async fn check(&mut self, path: &str, tag: Option<&str>) -> String {
        let request = tokio::time::timeout(Duration::from_secs(5), self.requests.recv())
            .await
            .unwrap()
            .unwrap();
        assert!(request.starts_with(&format!("get {path} http/1.1\r\n")));
        let headers = |name: &str| {
            request
                .lines()
                .filter_map(|line| line.strip_prefix(name))
                .map(|value| value.trim().to_owned())
                .collect::<Vec<_>>()
        };
        assert_eq!(
            headers("if-none-match:"),
            tag.map(|s| format!("\"{s}\""))
                .into_iter()
                .collect::<Vec<_>>()
        );
        assert_eq!(headers("cache-control:") == ["no-cache"], tag.is_some());
        request
    }
}

impl Drop for Site {
    fn drop(&mut self) {
        self.handle.abort();
    }
}

#[tokio::test]
async fn revalidation_installs_a_fresh_document_and_replaces_changed_content() {
    let mut site = Site::new(vec![
        ok("a", "First"),
        unchanged("a"),
        ok("b", "Second"),
        unchanged("b"),
        ok("c", "Peer"),
        ok("d", "Langue"),
        ok("e", "Cleared"),
    ])
    .await;
    let url = site.origin.clone();
    let mut tab = site.tab();
    let first = tab.navigate_static_revalidated(&url, "en").await.unwrap();
    let same = tab.navigate_static_revalidated(&url, "en").await.unwrap();
    assert_ne!(first.revision, same.revision);
    assert_eq!((same.status, same.text.as_str()), (200, "First"));
    for _ in 0..2 {
        let page = tab.navigate_static_revalidated(&url, "en").await.unwrap();
        assert_eq!(page.text, "Second");
    }
    let mut peer = site.tab();
    peer.navigate_static_revalidated(&url, "en").await.unwrap();
    tab.navigate_static_revalidated(&url, "fr").await.unwrap();
    tab.clear();
    tab.navigate_static_revalidated(&url, "fr").await.unwrap();
    for tag in [None, Some("a"), Some("a"), Some("b"), None, None, None] {
        site.check("/", tag).await;
    }
}

#[tokio::test]
async fn revalidation_never_falls_back_to_stale_or_ignores_cookie_updates() {
    let mut site = Site::new(vec![
        ok("a", "One"),
        unchanged("wrong"),
        ok("a", "Two"),
        "304 Not Modified\r\nETag: \"a\"\r\nSet-Cookie: served=yes; Path=/\r\n\r\n".into(),
        ok("b", "Three"),
    ])
    .await;
    let mut tab = site.tab();
    for text in ["One", "Two"] {
        let first = tab
            .navigate_static_revalidated(&site.origin, "en")
            .await
            .unwrap();
        site.check("/", None).await;
        assert_eq!(first.text, text);
        assert!(tab
            .navigate_static_revalidated(&site.origin, "en")
            .await
            .is_err());
        site.check("/", Some("a")).await;
        assert!(tab.validation.is_none());
        assert_eq!(tab.snapshot().unwrap().revision, first.revision);
    }
    tab.navigate_static_revalidated(&site.origin, "en")
        .await
        .unwrap();
    assert!(site.check("/", None).await.contains("cookie: served=yes"));
    assert!(tab.validation.is_none());
}

#[tokio::test]
async fn revalidation_never_crosses_redirects_or_other_request_modes() {
    let mut site = Site::new(vec![
        ok("a", "One"),
        "302 Found\r\nLocation: /other\r\nContent-Length: 0\r\n\r\n".into(),
        ok("a", "Other"),
        ok("a", "Query"),
        ok("a", "Ordinary"),
        ok("a", "Private"),
        ok("a", "Frame"),
    ])
    .await;
    let mut tab = site.tab();
    let url = &site.origin;
    tab.navigate_static_revalidated(url, "en").await.unwrap();
    let page = tab.navigate_static_revalidated(url, "en").await.unwrap();
    assert_eq!(page.text, "Other");
    assert!(tab.validation.is_none());
    tab.navigate_static_revalidated(&format!("{url}/?p=1"), "en")
        .await
        .unwrap();
    assert!(tab.validation.is_none());
    tab.navigate(url).await.unwrap();
    assert!(tab.validation.is_none());
    let mut private = Browser::new(NetworkPolicy::new(true));
    private
        .navigate_static_revalidated(url, "en")
        .await
        .unwrap();
    assert!(private.validation.is_none());
    let mut frame = site.tab();
    frame.restrict_frame_origin(url).unwrap();
    frame.navigate_static_revalidated(url, "en").await.unwrap();
    assert!(frame.validation.is_none());
    site.check("/", None).await;
    site.check("/", Some("a")).await;
    for path in ["/other", "/?p=1", "/", "/", "/"] {
        site.check(path, None).await;
    }
}

#[tokio::test]
async fn cancelled_revalidation_forgets_the_entry_before_waiting_for_headers() {
    let mut site = Site::new(vec![ok("a", "First"), String::new()]).await;
    let mut tab = site.tab();
    let url = site.origin.clone();
    tab.navigate_static_revalidated(&url, "en").await.unwrap();
    site.check("/", None).await;
    tokio::select! {
        _ = site.check("/", Some("a")) => {},
        _ = tab.navigate_static_revalidated(&url, "en") => panic!("unexpected response"),
    }
    assert!(tab.validation.is_none());
    assert_eq!(tab.snapshot().unwrap().text, "First");
}
