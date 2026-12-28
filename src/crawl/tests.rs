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
                        "/live" => "200 OK\n\n<title>Initial</title><body><script src='/load.js'></script>",
                        "/load.js" => r#"200 OK
Content-Type: application/javascript

document.cookie = "private=value";
localStorage.setItem("local", "private");
fetch("/post", {method:"POST", body:"do not send"}).catch(() => {});
fetch("/redirect").catch(() => {});
fetch("/api").then(r => r.text()).then(label => setTimeout(() => {
    document.title = "Complete";
    document.body.innerHTML = "<a id='ready' href='/live-child'>" + label + "</a><a href='/private'>Hidden</a>";
}, 15));"#,
                        "/api" => "200 OK\n\nOpen",
                        "/live-child" => r#"200 OK

<body><script type="module">
import {label} from "/label.js";
document.body.innerHTML = "<p id='ready'>" + (document.cookie || localStorage.getItem('local') || label) + "</p>";
</script>"#,
                        "/label.js" => "200 OK\nContent-Type: application/javascript\n\nexport const label = 'Fresh';",
                        "/queue" => "200 OK\n\n<a href='/resume'>Next</a><a href='/q?secret=omit'>Skip</a>",
                        "/resume" => "200 OK\n\nDone <a href='/queue'>Home</a>",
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

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn dynamic_links_and_subrequests_share_the_crawl_limits() {
    let site = Site::new("200 OK\n\nUser-agent: *\nDisallow: /private").await;
    let seed = format!("{}/live", site.origin);
    let policy = NetworkPolicy::new(true).with_cross_origin_modules(true);
    let opts = CrawlOptions {
        concurrency: 1,
        ..options()
    };
    let static_report = crawl(&seed, policy, opts).await.unwrap();
    assert_eq!(static_report.pages.len(), 1);
    assert_eq!(static_report.pages[0].title, "Initial");
    assert_eq!(*site.requests.lock().unwrap(), ["/robots.txt", "/live"]);
    site.requests.lock().unwrap().clear();
    let run = CrawlSettings {
        overview: true,
        javascript: Some(ScriptOptions {
            max_subrequests: 4,
            idle_ms: 5,
            wait_for: Some("#ready".into()),
        }),
        ..CrawlSettings::default()
    };
    let report = crawl_with(&seed, policy, opts, run).await.unwrap();
    assert_eq!(report.pages[0].error, None, "{report:?}");
    assert_eq!(report.pages[0].title, "Complete");
    let preview = report.pages[0].overview.as_ref().unwrap();
    assert_eq!(preview.title, "Complete");
    assert_eq!(preview.control_total, 2);
    assert_eq!(report.pages[0].text, "Open Hidden");
    assert_eq!(report.blocked, 1);
    assert_eq!(report.pages.len(), 2);
    assert_eq!(report.pages[1].text, "Fresh");
    let js = report.javascript.unwrap();
    assert_eq!(js.subrequests, 4);
    assert_eq!(js.blocked_by_robots, 1);
    assert_eq!(js.over_budget, 0);
    let mut requests = site.requests.lock().unwrap().clone();
    requests.sort();
    assert_eq!(
        requests,
        [
            "/api",
            "/label.js",
            "/live",
            "/live-child",
            "/load.js",
            "/redirect",
            "/robots.txt"
        ]
    );
}

#[tokio::test]
async fn zero_asset_budget_and_invalid_script_settings_never_start_asset_requests() {
    let site = Site::new("404 Not Found\n\n").await;
    let seed = format!("{}/live", site.origin);
    let policy = NetworkPolicy::new(true);
    let run = |n| CrawlSettings {
        javascript: Some(ScriptOptions {
            max_subrequests: n,
            ..ScriptOptions::default()
        }),
        ..CrawlSettings::default()
    };
    assert!(crawl_with(&seed, policy, options(), run(129))
        .await
        .is_err());
    let report = crawl_with(&seed, policy, options(), run(0)).await.unwrap();
    assert_eq!(report.javascript.unwrap().over_budget, 1);
    assert!(report.truncated);
    assert!(report.pages[0].error.is_some());
    assert_eq!(*site.requests.lock().unwrap(), ["/robots.txt", "/live"]);
}

#[tokio::test]
async fn resume_skips_completed_pages_and_revalidates_robots_and_input() {
    use std::fs;
    let site = Site::new("200 OK\n\nUser-agent: *\nDisallow: /private").await;
    let seed = format!("{}/queue", site.origin);
    let policy = NetworkPolicy::new(true);
    let dir = std::env::temp_dir().join(format!(
        "dashdom-crawl-{}-{}",
        std::process::id(),
        site.origin.rsplit(':').next().unwrap()
    ));
    let save = CrawlSettings {
        overview: true,
        checkpoint: Some(dir.clone()),
        ..CrawlSettings::default()
    };
    let opts = CrawlOptions {
        max_pages: 1,
        ..options()
    };
    let first = crawl_with(&seed, policy, opts, save.clone()).await.unwrap();
    assert_eq!(first.pages[0].overview.as_ref().unwrap().control_total, 2);
    let progress = first.progress.unwrap();
    assert_eq!(progress.pending, 1);
    assert_eq!(progress.skipped_queries, 1);
    assert!(first.truncated);
    let path = dir.join(progress.last_checkpoint.unwrap());
    let contents = fs::read_to_string(&path).unwrap();
    assert!(!contents.contains("secret") && !contents.contains("omit"));
    assert!(crawl_with(&seed, policy, opts, save).await.is_err());
    let resume = CrawlSettings {
        resume: Some(path.clone()),
        ..CrawlSettings::default()
    };
    assert!(crawl_with(&site.origin, policy, opts, resume.clone())
        .await
        .is_err());
    let second = crawl_with(&seed, policy, opts, resume.clone())
        .await
        .unwrap();
    assert_eq!(second.pages.len(), 1);
    assert_eq!(second.pages[0].text, "Done Home");
    assert_eq!(second.progress.unwrap().pending, 0);
    assert!(!second.truncated);
    // Simulate a queued path that is no longer allowed by the current robots response.
    fs::write(&path, contents.replace("/resume", "/private")).unwrap();
    let denied = crawl_with(&seed, policy, opts, resume.clone())
        .await
        .unwrap();
    assert!(denied.pages.is_empty());
    assert_eq!(denied.blocked, 1);
    for changed in ["/queue", "/resume?secret=1", "/resume#fragment"] {
        fs::write(&path, contents.replace("/resume", changed)).unwrap();
        assert!(crawl_with(&seed, policy, opts, resume.clone())
            .await
            .is_err());
    }
    let offsite = contents.replace(
        &format!("{}/resume", site.origin),
        "https://example.org/resume",
    );
    let blob = contents.replace(
        &format!("{}/resume", site.origin),
        &format!("blob:{}/resume", site.origin),
    );
    fs::write(&path, blob).unwrap();
    assert!(crawl_with(&seed, policy, opts, resume.clone())
        .await
        .is_err());
    fs::write(&path, offsite).unwrap();
    assert!(crawl_with(&seed, policy, opts, resume).await.is_err());
    assert_eq!(
        *site.requests.lock().unwrap(),
        [
            "/robots.txt",
            "/queue",
            "/robots.txt",
            "/resume",
            "/robots.txt"
        ]
    );
    fs::remove_file(path).unwrap();
    fs::remove_dir(dir).unwrap();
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
