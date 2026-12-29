//! Loopback request traces exercise the real anonymous transport and queue.
#[path = "path_tests.rs"]
mod path_tests;
#[path = "relation_tests.rs"]
mod relations;
#[path = "structured_tests.rs"]
mod structured_tests;

use super::*;
use std::sync::Mutex;
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

struct Site {
    origin: String,
    calls: Arc<Mutex<Vec<String>>>,
    task: tokio::task::JoinHandle<()>,
}

impl Drop for Site {
    fn drop(&mut self) {
        self.task.abort();
    }
}

fn reply(path: &str, robots: &str) -> String {
    let xml = |body: &str| {
        format!("200 OK\r\nContent-Type: application/xml; charset=UTF-8\r\n\r\n{body}")
    };
    let redirect = |to: &str| format!("302 Found\r\nLocation: {to}\r\n\r\n");
    match path {
        "/robots.txt" => format!("200 OK\r\nContent-Type: text/plain\r\n\r\n{robots}"),
        "/" => "200 OK\r\nContent-Type: text/html\r\n\r\n<a href='/anchor'>One</a>".into(),
        "/anchor" | "/mapped" => {
            "200 OK\r\nContent-Type: text/html\r\n\r\n<a href='/child'>Next</a>".into()
        }
        "/seed-redirect" => redirect("/"),
        "/docs/start" => "200 OK\r\nContent-Type: text/html\r\n\r\n<link rel=next href='../outside'>
            <link rel=canonical href='/other'><a href='/docs-neighbor'>Skip</a>
            <a href='$OTHER/docs'>Other</a><a href='?chapter=2'>Two</a>
            <a href='private'>Blocked</a><a href='jump'>Jump</a>".into(),
        "/docs/jump" | "/docs/map-jump" | "/docs/script.js" => redirect("/outside"),
        "/docs/scripts" => "200 OK\r\nContent-Type: text/html\r\n\r\n<script src='/outside.js'></script><script src='/docs/script.js'></script>".into(),
        "/docs/map" => xml("<urlset><url><loc>$SITE/outside</loc></url><url><loc>$SITE/docs</loc></url></urlset>"),
        "/docs" | "/docs/start?chapter=2" => "200 OK\r\nContent-Type: text/html\r\n\r\nDone".into(),
        path if path.starts_with("/rel/") => relations::reply(path),
        path if path.starts_with("/structured/") => structured_tests::reply(path),
        "/order" => "200 OK\r\nContent-Type: text/html\r\n\r\n<a href='/jump'>Jump</a><a href='/anchor'>Peer</a>".into(),
        "/shorter" => "200 OK\r\nContent-Type: text/html\r\n\r\n<a href='/listing'>List</a>
            <a href='/jump'>Jump</a><a href='/repeat'>Repeat</a>".into(),
        "/listing" => "200 OK\r\nContent-Type: text/html\r\n\r\n<a href='/later'>Later</a>
            <a href='/mapped'>Story</a>".into(),
        "/jump" | "/repeat" => redirect("/mapped"),
        "/child" | "/later" => "200 OK\r\nContent-Type: text/html\r\n\r\nChild".into(),
        "/index.xml" => xml(
            r#"<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
            <sitemap><loc>$SITE/index.xml</loc></sitemap>
            <sitemap><loc>$SITE/redirect</loc></sitemap>
            <sitemap><loc>$SITE/private-map</loc></sitemap>
            <sitemap><loc>$OTHER/foreign-map</loc></sitemap></sitemapindex>"#,
        ),
        "/redirect" => redirect("/urls.xml"),
        "/urls.xml" => xml("<urlset>
            <url><loc>$SITE/anchor</loc></url>
            <url><loc>$SITE/mapped#first</loc></url>
            <url><loc>$SITE/mapped#again</loc></url>
            <url><loc>$OTHER/foreign-page</loc></url>
            <url><loc>$SITE/private-page</loc></url>
            <url><loc>/relative</loc></url>
            <url><loc>file:///ignored</loc></url>
            <url><loc>$CREDENTIALS/ignored</loc></url></urlset>"),
        "/query.xml" => xml("<urlset><url><loc>$SITE/value?token=secret</loc></url></urlset>"),
        "/many.xml" => xml(
            "<urlset><url><loc>$SITE/mapped</loc></url><url><loc>$SITE/extra</loc></url></urlset>",
        ),
        "/bad.xml" => xml("<urlset><url><loc>$SITE/partial</loc></url><url></url></urlset>"),
        "/large.xml" => "200 OK\r\nContent-Length: 524289\r\n\r\n".into(),
        "/chunked.xml" => format!(
            "200 OK\r\nTransfer-Encoding: chunked\r\n\r\n80001\r\n{}\r\n0\r\n\r\n",
            "a".repeat(sitemap::MAX_BYTES + 1)
        ),
        "/gzip.xml" => "200 OK\r\nContent-Encoding: gzip\r\n\r\n<urlset/>".into(),
        "/login" => "200 OK\r\nContent-Type: text/html\r\n\r\n<urlset/>".into(),
        "/bad-redirect" => redirect("$OTHER/bad"),
        "/closed-redirect" => redirect("/private.xml"),
        path if path.starts_with("/loop/") => {
            let n = path[6..].parse::<usize>().unwrap();
            redirect(&format!("/loop/{}", n + 1))
        }
        path if path.starts_with("/nested/") => {
            let n = path[8..].parse::<usize>().unwrap();
            xml(&format!(
                "<sitemapindex><sitemap><loc>$SITE/nested/{}</loc></sitemap></sitemapindex>",
                n + 1
            ))
        }
        _ => "404 Not Found\r\n\r\n".into(),
    }
}

impl Site {
    async fn start(rules: &str) -> Self {
        let host = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let other = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let origin = format!("http://{}", host.local_addr().unwrap());
        let alternate = format!("http://{}", other.local_addr().unwrap());
        let root = origin.clone();
        let rules = rules.to_owned();
        let calls = Arc::new(Mutex::new(Vec::new()));
        let log = calls.clone();
        let task = tokio::spawn(async move {
            loop {
                let (foreign, stream) = tokio::select! {
                    accepted = host.accept() => (false, accepted.unwrap().0),
                    accepted = other.accept() => (true, accepted.unwrap().0),
                };
                let mut stream = BufReader::new(stream);
                let mut headers = String::new();
                while !headers.ends_with("\r\n\r\n") {
                    if stream.read_line(&mut headers).await.unwrap() == 0 {
                        return;
                    }
                }
                let path = headers.split_ascii_whitespace().nth(1).unwrap();
                if foreign
                    || headers.to_ascii_lowercase().contains("\r\ncookie:")
                    || !headers.starts_with("GET ")
                {
                    log.lock().unwrap().push("unexpected transport".into());
                }
                log.lock().unwrap().push(path.to_owned());
                let response = reply(path, &rules)
                    .replace("$SITE", &root)
                    .replace("$OTHER", &alternate)
                    .replace("$CREDENTIALS", &root.replace("://", "://user:pass@"))
                    .replacen(
                        "\r\n",
                        "\r\nConnection: close\r\nSet-Cookie: ignored=true; Path=/\r\n",
                        1,
                    );
                let _ = stream
                    .get_mut()
                    .write_all(format!("HTTP/1.1 {response}").as_bytes())
                    .await;
            }
        });
        Self {
            origin,
            calls,
            task,
        }
    }

    fn take(&self) -> Vec<String> {
        std::mem::take(&mut *self.calls.lock().unwrap())
    }
}

fn options() -> CrawlOptions {
    CrawlOptions {
        concurrency: 1,
        delay_ms: 0,
        max_depth: 1,
        ..Default::default()
    }
}

fn settings() -> CrawlSettings {
    CrawlSettings {
        sitemaps: true,
        ..Default::default()
    }
}

const INDEX: &str = "Sitemap: $SITE/index.xml\nUser-agent: *\nsItEmAp: $SITE/index.xml # twice\nDisallow: /private\nCrawl-delay: 0.01";

#[tokio::test]
async fn sitemaps_are_opt_in_ordered_paced_and_same_origin() {
    let site = Site::start(INDEX).await;
    let policy = NetworkPolicy::new(true);
    let default = crawl(&site.origin, policy.clone(), options())
        .await
        .unwrap();
    assert!(serde_json::to_value(default)
        .unwrap()
        .get("sitemaps")
        .is_none());
    assert_eq!(site.take(), ["/robots.txt", "/", "/anchor"]);
    let started = Instant::now();
    let report = crawl_with(&site.origin, policy, options(), settings())
        .await
        .unwrap();
    assert_eq!(
        site.take(),
        [
            "/robots.txt",
            "/",
            "/index.xml",
            "/redirect",
            "/urls.xml",
            "/anchor",
            "/mapped"
        ]
    );
    assert!(started.elapsed() >= Duration::from_millis(60));
    assert_eq!(
        report.pages.iter().map(|p| p.depth).collect::<Vec<_>>(),
        [0, 1, 1]
    );
    assert_eq!(report.blocked, 1);
    assert!(!report.truncated);
    let maps = report.sitemaps.unwrap();
    assert_eq!(
        (maps.requests, maps.indexes, maps.urlsets, maps.pages_queued),
        (3, 1, 1, 1)
    );
    assert_eq!(
        (maps.blocked_by_robots, maps.rejected, maps.failed),
        (1, 5, 0)
    );
}

#[tokio::test]
async fn bad_maps_never_release_partial_urls_or_stop_normal_anchors() {
    let site = Site::start("User-agent: *\nDisallow: /private\nSitemap: $OTHER/direct\nSitemap: relative\n\
        Sitemap: $SITE/bad.xml\nSitemap: $SITE/large.xml\nSitemap: $SITE/chunked.xml\nSitemap: $SITE/gzip.xml\n\
        Sitemap: $SITE/login\nSitemap: $SITE/missing\nSitemap: $SITE/bad-redirect\nSitemap: $SITE/closed-redirect").await;
    let report = crawl_with(
        &site.origin,
        NetworkPolicy::new(true),
        options(),
        settings(),
    )
    .await
    .unwrap();
    assert_eq!(
        site.take(),
        [
            "/robots.txt",
            "/",
            "/bad.xml",
            "/large.xml",
            "/chunked.xml",
            "/gzip.xml",
            "/login",
            "/missing",
            "/bad-redirect",
            "/closed-redirect",
            "/anchor"
        ]
    );
    let stats = report.sitemaps.unwrap();
    assert_eq!(
        (
            stats.requests,
            stats.failed,
            stats.rejected,
            stats.blocked_by_robots
        ),
        (8, 6, 3, 1)
    );
    assert!(stats.truncated && report.truncated);
    assert_eq!(report.pages.len(), 2);
}

#[tokio::test]
async fn sitemap_attempts_depth_and_frontier_are_bounded() {
    for (path, expected) in [("/loop/0", 8), ("/nested/0", 3)] {
        let site = Site::start(&format!("Sitemap: $SITE{path}")).await;
        let report = crawl_with(
            &site.origin,
            NetworkPolicy::new(true),
            options(),
            settings(),
        )
        .await
        .unwrap();
        let maps = report.sitemaps.unwrap();
        assert!(report.truncated && maps.truncated);
        assert_eq!(maps.requests, expected);
        assert_eq!(site.take().len(), expected + 3);
    }
    let site = Site::start("Sitemap: $SITE/many.xml").await;
    let policy = NetworkPolicy::new(true);
    let mut opts = options();
    opts.max_depth = 0;
    assert!(crawl_with(&site.origin, policy.clone(), opts, settings())
        .await
        .is_err());
    assert!(site.take().is_empty());
    opts.max_depth = 1;
    opts.max_pages = 2;
    let full = crawl_with(&site.origin, policy.clone(), opts, settings())
        .await
        .unwrap();
    assert_eq!(full.sitemaps.unwrap().requests, 0);
    assert_eq!(site.take(), ["/robots.txt", "/", "/anchor"]);
    opts.max_pages = 3;
    let report = crawl_with(&site.origin, policy, opts, settings())
        .await
        .unwrap();
    assert_eq!(
        site.take(),
        ["/robots.txt", "/", "/many.xml", "/anchor", "/mapped"]
    );
    assert!(report.truncated && report.sitemaps.unwrap().truncated);
    let blocked = Site::start("Sitemap: $SITE/index.xml\nUser-agent: *\nDisallow: /").await;
    let report = crawl_with(
        &blocked.origin,
        NetworkPolicy::new(true),
        options(),
        settings(),
    )
    .await
    .unwrap();
    assert_eq!(report.blocked, 1);
    assert_eq!(blocked.take(), ["/robots.txt"]);
}

#[tokio::test]
async fn redirect_checkpoint_replays_the_clean_batch_order() {
    use std::fs;

    let site = Site::start("").await;
    let seed = format!("{}/order", site.origin);
    let policy = NetworkPolicy::new(true);
    let serial = CrawlOptions {
        max_depth: 2,
        ..options()
    };
    // The default crawl still follows a redirect before the next queued peer.
    crawl(&seed, policy.clone(), serial).await.unwrap();
    assert_eq!(
        site.take(),
        [
            "/robots.txt",
            "/order",
            "/jump",
            "/mapped",
            "/anchor",
            "/child"
        ]
    );

    let root = std::env::temp_dir().join(format!(
        "dashdom-map-order-{}-{}",
        std::process::id(),
        site.origin.rsplit(':').next().unwrap()
    ));
    fs::create_dir(&root).unwrap();
    let export = |name: &str, resume: Option<PathBuf>| CrawlSettings {
        checkpoint: Some(root.join(name)),
        export: Some(ExportFormat::Jsonl),
        resume,
        ..Default::default()
    };
    let parallel = CrawlOptions {
        concurrency: 2,
        ..serial
    };
    let clean = crawl_with(&seed, policy.clone(), parallel, export("clean", None))
        .await
        .unwrap();
    assert_eq!(
        clean.pages.iter().map(|p| p.depth).collect::<Vec<_>>(),
        [0, 1, 1, 1, 2]
    );
    let mut requests = site.take();
    requests.sort();
    assert_eq!(
        requests,
        [
            "/anchor",
            "/child",
            "/jump",
            "/mapped",
            "/order",
            "/robots.txt"
        ]
    );

    // Prefix 2 was saved after /jump but before its sibling /anchor committed.
    // Resume that exact prefix. No sleeps or assumptions about response arrival.
    let prefix = root.join("clean/batch-002.json");
    let resumed = crawl_with(&seed, policy, serial, export("resumed", Some(prefix)))
        .await
        .unwrap();
    assert_eq!(resumed.progress.unwrap().pending, 0);
    assert_eq!(site.take(), ["/robots.txt", "/anchor", "/mapped", "/child"]);
    assert_eq!(
        fs::read(root.join("clean/pages.jsonl")).unwrap(),
        fs::read(root.join("resumed/pages.jsonl")).unwrap()
    );
    fs::remove_dir_all(root).unwrap();
}

#[tokio::test]
async fn shorter_redirect_promotes_a_pending_link_and_preserves_resumed_order() {
    use std::fs;

    let site = Site::start("").await;
    let seed = format!("{}/shorter", site.origin);
    let policy = NetworkPolicy::new(true);
    let serial = CrawlOptions {
        max_depth: 2,
        ..options()
    };
    // /listing first queues /mapped at depth two. /jump shortens that path
    // so /child is reachable. /repeat must not fetch /mapped a second time.
    let plain = crawl(&seed, policy.clone(), serial).await.unwrap();
    assert_eq!(
        site.take(),
        [
            "/robots.txt",
            "/shorter",
            "/listing",
            "/jump",
            "/mapped",
            "/repeat",
            "/later",
            "/child"
        ]
    );
    assert_eq!(plain.pages[3].depth, 1);
    assert_eq!(plain.pages[6].depth, 2);

    let root = std::env::temp_dir().join(format!(
        "dashdom-shorter-{}-{}",
        std::process::id(),
        site.origin.rsplit(':').next().unwrap()
    ));
    fs::create_dir(&root).unwrap();
    let export = |name: &str, resume: Option<PathBuf>| CrawlSettings {
        checkpoint: Some(root.join(name)),
        export: Some(ExportFormat::Jsonl),
        resume,
        ..Default::default()
    };
    let parallel = CrawlOptions {
        concurrency: 3,
        ..serial
    };
    let clean = crawl_with(&seed, policy.clone(), parallel, export("clean", None))
        .await
        .unwrap();
    assert_eq!(
        clean.pages.iter().map(|p| p.depth).collect::<Vec<_>>(),
        [0, 1, 1, 1, 1, 2, 2]
    );
    assert!(clean.pages[4].url.ends_with("/mapped"));
    assert!(clean.pages[6].url.ends_with("/child"));
    assert_eq!(site.take().len(), 8);
    let expected = fs::read(root.join("clean/pages.jsonl")).unwrap();

    // Resume on either side of the promotion. The queued peer still goes first.
    for (name, batch) in [("before", 2), ("after", 3)] {
        let prefix = root.join(format!("clean/batch-{batch:03}.json"));
        let resumed = crawl_with(&seed, policy.clone(), serial, export(name, Some(prefix)))
            .await
            .unwrap();
        assert_eq!(resumed.progress.unwrap().pending, 0);
        let mut requests = vec!["/robots.txt"];
        if batch == 2 {
            requests.push("/jump");
        }
        requests.extend(["/repeat", "/mapped", "/later", "/child"]);
        assert_eq!(site.take(), requests);
        assert_eq!(
            fs::read(root.join(name).join("pages.jsonl")).unwrap(),
            expected
        );
    }
    fs::remove_dir_all(root).unwrap();
}

#[tokio::test]
async fn a_pending_seed_redirect_can_still_enable_map_discovery() {
    let site = Site::start(INDEX).await;
    let seed = format!("{}/seed-redirect", site.origin);
    let policy = NetworkPolicy::new(true)
        .with_allowed_origins([&site.origin])
        .unwrap();
    let dir = std::env::temp_dir().join(format!(
        "dashdom-map-redirect-{}-{}",
        std::process::id(),
        site.origin.rsplit(':').next().unwrap()
    ));
    let opts = CrawlOptions {
        max_pages: 1,
        ..options()
    };
    let save = CrawlSettings {
        checkpoint: Some(dir.clone()),
        ..settings()
    };
    let first = crawl_with(&seed, policy.clone(), opts, save).await.unwrap();
    assert_eq!(site.take(), ["/robots.txt", "/seed-redirect"]);
    assert_eq!(first.sitemaps.unwrap().requests, 0);
    let path = dir.join(first.progress.unwrap().last_checkpoint.unwrap());
    let resume = CrawlSettings {
        resume: Some(path.clone()),
        ..settings()
    };
    let finished = crawl_with(&seed, policy, options(), resume).await.unwrap();
    assert_eq!(finished.sitemaps.unwrap().pages_queued, 1);
    assert_eq!(
        site.take(),
        [
            "/robots.txt",
            "/",
            "/index.xml",
            "/redirect",
            "/urls.xml",
            "/anchor",
            "/mapped"
        ]
    );
    std::fs::remove_file(path).unwrap();
    std::fs::remove_dir(dir).unwrap();
}

#[tokio::test]
async fn maps_commit_with_the_seed_and_are_not_fetched_again_on_resume() {
    let site = Site::start(&format!("{INDEX}\nSitemap: $SITE/query.xml")).await;
    let policy = NetworkPolicy::new(true);
    let dir = std::env::temp_dir().join(format!(
        "dashdom-map-{}-{}",
        std::process::id(),
        site.origin.rsplit(':').next().unwrap()
    ));
    let opts = CrawlOptions {
        max_pages: 1,
        ..options()
    };
    let save = CrawlSettings {
        checkpoint: Some(dir.clone()),
        ..settings()
    };
    let first = crawl_with(&site.origin, policy.clone(), opts, save)
        .await
        .unwrap();
    let progress = first.progress.unwrap();
    assert_eq!((progress.pending, progress.skipped_queries), (2, 1));
    assert_eq!(
        site.take(),
        [
            "/robots.txt",
            "/",
            "/index.xml",
            "/query.xml",
            "/redirect",
            "/urls.xml"
        ]
    );
    let path = dir.join(progress.last_checkpoint.unwrap());
    let data = std::fs::read_to_string(&path).unwrap();
    assert!(!data.contains(".xml") && !data.contains('?') && !data.contains("secret"));
    let mut resume = CrawlSettings {
        resume: Some(path.clone()),
        ..settings()
    };
    assert!(
        crawl_with(&site.origin, policy.clone(), options(), resume.clone())
            .await
            .is_err()
    );
    assert!(site.take().is_empty());
    resume.sitemaps = false;
    let last = crawl_with(&site.origin, policy, options(), resume)
        .await
        .unwrap();
    assert_eq!(site.take(), ["/robots.txt", "/anchor", "/mapped"]);
    assert_eq!(last.progress.unwrap().pending, 0);
    assert!(last.sitemaps.is_none());
    assert_eq!(std::fs::read_to_string(&path).unwrap(), data);
    std::fs::remove_file(path).unwrap();
    std::fs::remove_dir(dir).unwrap();
}
