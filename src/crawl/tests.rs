use super::*;
use std::sync::{Arc, Mutex};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
    sync::Barrier,
};

struct Site {
    origin: String,
    requests: Arc<Mutex<Vec<String>>>,
    task: tokio::task::JoinHandle<()>,
}

impl Drop for Site {
    fn drop(&mut self) {
        self.task.abort();
    }
}

impl Site {
    async fn new(robots: &'static str) -> Self {
        let server = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let origin = format!("http://{}", server.local_addr().unwrap());
        let requests = Arc::new(Mutex::new(Vec::new()));
        let log = requests.clone();
        let pair = Arc::new(Barrier::new(2));
        let task = tokio::spawn(async move {
            while let Ok((stream, _)) = server.accept().await {
                let log = log.clone();
                let pair = pair.clone();
                tokio::spawn(async move {
                    let mut stream = BufReader::new(stream);
                    let mut headers = String::new();
                    while !headers.ends_with("\r\n\r\n") {
                        if stream.read_line(&mut headers).await.unwrap_or(0) == 0 {
                            return;
                        }
                    }
                    let path = headers.split_ascii_whitespace().nth(1).unwrap();
                    log.lock().unwrap().push(path.to_owned());
                    if headers.to_ascii_lowercase().contains("\r\ncookie:") {
                        return;
                    }
                    let response = match path {
                        "/robots.txt" => robots,
                        "/" => {
                            r#"200 OK

                            <base href='/guide/'><title>Index</title>
                            <a href='a?token=hidden#x'>First</a>
                            <a href='a?token=hidden#y'>Duplicate</a>
                            <a href='/private'>Not allowed</a>
                            <a href='https://example.org/'>Outside</a>
                            <a rel='external NOFOLLOW' href='/nofollow'>No</a>
                            <template><a href='/inert'>Inert</a></template>
                            <script src='/script.js'></script>
                            <a href='/redirect'>Redirect</a><a href='/offsite'>Other</a>
                            <a href='/allowed'>Open</a>"#
                        }
                        "/guide/a?token=hidden" => {
                            "200 OK\n\n<p>First result</p><a href='/child'>Next</a>"
                        }
                        "/redirect" => "302 Found\nLocation: /private/second\n\n",
                        "/offsite" => "302 Found\nLocation: https://example.org/private\n\n",
                        "/allowed" => "301 Found\nLocation: /guide/final\n\n",
                        "/guide/final" => "200 OK\n\nFinal",
                        "/pair" => "200 OK\n\n<a href='/one'>A</a><a href='/two'>B</a>",
                        "/one" | "/two" => {
                            if tokio::time::timeout(Duration::from_secs(3), pair.wait())
                                .await
                                .is_err()
                            {
                                return;
                            }
                            "200 OK\n\nBoth running"
                        }
                        _ => "404 Not Found\n\n",
                    };
                    let reply = format!(
                        "HTTP/1.1 {}",
                        response
                            .replacen('\n', "\nConnection: close\nSet-Cookie: crawl=ignored\n", 1)
                            .replace('\n', "\r\n")
                    );
                    let _ = stream.get_mut().write_all(reply.as_bytes()).await;
                });
            }
        });
        Self {
            origin,
            requests,
            task,
        }
    }
}

fn options() -> CrawlOptions {
    CrawlOptions {
        delay_ms: 0,
        ..CrawlOptions::default()
    }
}

#[tokio::test]
async fn robots_redirects_fragments_and_anonymous_requests() {
    let site = Site::new("200 OK\n\nUser-agent: *\nDisallow: /private\nCrawl-delay: 0.02").await;
    let report = crawl(
        &format!("{}/#top", site.origin),
        NetworkPolicy::new(true),
        CrawlOptions {
            max_depth: 1,
            ..options()
        },
    )
    .await
    .unwrap();
    assert_eq!(report.delay_ms, 20);
    assert_eq!(report.blocked, 2);
    assert_eq!(report.pages.len(), 6);
    assert_eq!(report.pages[0].title, "Index");
    assert_eq!(report.pages[1].text, "First result Next");
    assert_eq!(report.pages[3].error, Some("cross_origin_redirect"));
    assert_eq!(report.pages[5].text, "Final");
    assert_eq!(report.pages[5].depth, 1);
    assert!(!serde_json::to_string(&report).unwrap().contains("hidden"));
    let mut requests = site.requests.lock().unwrap().clone();
    requests.sort();
    assert_eq!(
        requests,
        [
            "/",
            "/allowed",
            "/guide/a?token=hidden",
            "/guide/final",
            "/offsite",
            "/redirect",
            "/robots.txt"
        ]
    );
}

#[tokio::test]
async fn workers_overlap_and_page_budget_is_global() {
    let site = Site::new("404 Not Found\n\n").await;
    let report = crawl(
        &format!("{}/pair", site.origin),
        NetworkPolicy::new(true),
        options(),
    )
    .await
    .unwrap();
    assert_eq!(report.pages.len(), 3);
    assert!(report.pages[1..].iter().all(|p| p.text == "Both running"));
    let report = crawl(
        &site.origin,
        NetworkPolicy::new(true),
        CrawlOptions {
            max_pages: 1,
            ..options()
        },
    )
    .await
    .unwrap();
    assert!(report.truncated);
    assert_eq!(report.pages.len(), 1);
    assert_eq!(site.requests.lock().unwrap().len(), 6);
}

#[tokio::test]
async fn blocked_seeds_and_unavailable_rules_never_fetch_pages() {
    let site = Site::new("200 OK\n\nUser-agent: *\nDisallow: /").await;
    assert!(crawl(&site.origin, NetworkPolicy::new(false), options())
        .await
        .is_err());
    assert!(crawl(
        &site.origin,
        NetworkPolicy::new(true),
        CrawlOptions {
            concurrency: 0,
            ..options()
        }
    )
    .await
    .is_err());
    let report = crawl(&site.origin, NetworkPolicy::new(true), options())
        .await
        .unwrap();
    assert_eq!(report.blocked, 1);
    assert!(report.pages.is_empty());
    assert_eq!(*site.requests.lock().unwrap(), ["/robots.txt"]);
    for robots in [
        "503 Unavailable\n\n",
        "403 Forbidden\n\n",
        "429 Slow Down\n\n",
    ] {
        let site = Site::new(robots).await;
        assert!(crawl(&site.origin, NetworkPolicy::new(true), options())
            .await
            .is_err());
        assert_eq!(*site.requests.lock().unwrap(), ["/robots.txt"]);
    }
}
