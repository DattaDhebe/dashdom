use super::*;
use std::sync::{Arc, Mutex};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
    sync::Barrier,
};

#[path = "fingerprint_tests.rs"]
mod fingerprint_tests;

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
    fn checkpoint_dir(&self) -> PathBuf {
        std::env::temp_dir().join(format!(
            "dashdom-crawl-{}-{}",
            std::process::id(),
            self.origin.rsplit(':').next().unwrap()
        ))
    }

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
                    let first = {
                        let mut log = log.lock().unwrap();
                        let first = !log.iter().any(|p| p == path);
                        log.push(path.to_owned());
                        first
                    };
                    if headers.to_ascii_lowercase().contains("\r\ncookie:") {
                        return;
                    }
                    let response = match path {
                        "/robots.txt" => robots,
                        "/delta" if first => "200 OK\n\n<title>Index</title><a href='/post'>Story</a><a href='/gone'>Gone</a><a href='/q?token=private'>Skip</a>",
                        "/delta" => "200 OK\n\n<title>Index</title><a href='/post'>Story</a><a href='/gone'>Gone</a><a href='/q?token=private'>Skip</a><a href='/copy'></a>",
                        "/post" if first => "200 OK\n\n<p>Old text</p>",
                        "/post" | "/copy" => "200 OK\n\n<p>New text</p>",
                        "/scripted-delta" => "200 OK\n\n<p>Loading</p><script>document.querySelector('p').textContent = 'Ready'</script>",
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
                        "/partial" => r#"200 OK

<main>Wait</main>
<script src="https://example.org/blocked.js"></script>
<script src="/private"></script>
<script src="/missing"></script>
<script>throw new Error("sensitive message")</script>
<script>document.querySelector("main").textContent = "Ready"</script>"#,
                        "/startup" => r#"200 OK

<main>Wait</main><script>
const log = [];
document.addEventListener("readystatechange", () => {
    log.push("once");
    throw new TypeError("private callback detail");
}, {once: true, passive: true});
document.addEventListener("readystatechange", () => log.push(document.readyState));
document.addEventListener("DOMContentLoaded", {
    handleEvent(event) {
        log.push("ready");
        event.stopImmediatePropagation();
        throw new ReferenceError("private callback detail");
    }
});
document.addEventListener("DOMContentLoaded", () => log.push("unexpected"));
window.onload = () => {
    log.push("property");
    throw new Error("private callback detail");
};
window.addEventListener("load", () => log.push("load"));
window.addEventListener("pageshow", () => {
    const main = document.querySelector("main");
    main.textContent = log.join(" ");
    main.id = "done";
});
</script>"#,
                        "/late-load" => r#"200 OK

<main>Wait</main><script>
document.addEventListener("DOMContentLoaded", () => {
    const script = document.createElement("script");
    script.src = "/late.js";
    document.body.appendChild(script);
});
window.addEventListener("load", () => { throw new Error("private callback detail"); });
window.addEventListener("load", () => queueMicrotask(() => {
    const main = document.querySelector("main");
    main.textContent += " loaded";
    main.id = "done";
}));
</script>"#,
                        "/late.js" => r#"200 OK
Content-Type: application/javascript

document.querySelector("main").textContent = "Chunk";"#,
                        "/late-errors" => r#"200 OK

<main>Wait</main><script>
let errors = 0;
for (const src of ["/missing", "/private", "/throws.js"]) {
    const script = document.createElement("script");
    script.src = src;
    script.onerror = () => ++errors;
    document.body.appendChild(script);
}
window.addEventListener("load", () => {
    const main = document.querySelector("main");
    main.textContent = "Fallback " + errors;
    main.id = "done";
});
</script>"#,
                        "/throws.js" => r#"200 OK
Content-Type: application/javascript

throw new TypeError("private callback detail");"#,
                        "/fake-exception" => r#"200 OK

<main>Wait</main><script>
document.addEventListener("DOMContentLoaded", () => {
    throw Object.create(TypeError.prototype);
});
window.onload = () => { document.querySelector("main").id = "done"; };
</script>"#,
                        "/listeners-64" | "/listeners-65" => r#"200 OK

<main>Wait</main><script>
const count = location.pathname.endsWith("65") ? 65 : 64;
for (let i = 0; i < count; ++i) {
    document.addEventListener("DOMContentLoaded", () => { throw new Error("private callback detail"); });
}
document.addEventListener("DOMContentLoaded", () => {
    const main = document.querySelector("main");
    main.textContent = "Ready";
    main.id = "done";
});
</script>"#,
                        "/frame-error" => r#"200 OK

<main>Wait</main><script>
const log = [], main = document.querySelector("main");
let stamp;
requestAnimationFrame(time => {
    stamp = time;
    log.push("first");
    Promise.resolve().then(() => {
        log.push("microtask");
        cancelAnimationFrame(unwanted);
    });
    throw new TypeError("private callback detail");
});
const unwanted = requestAnimationFrame(() => log.push("cancelled"));
const last = requestAnimationFrame(time => {
    log.push(time === stamp ? "same frame" : "late");
    main.textContent = log.join(" ");
    main.id = "done";
});
clearInterval(last);
</script>"#,
                        "/frame-32" | "/frame-33" => r#"200 OK

<main>Wait</main><script>
const count = location.pathname.endsWith("33") ? 33 : 32;
let calls = 0;
for (let i = 0; i < count; i++) requestAnimationFrame(() => {
    if (++calls === count) {
        const main = document.querySelector("main");
        main.textContent = "Ran " + calls;
        main.id = "done";
    }
});
</script>"#,
                        "/replace-timers" => r#"200 OK

<main>Wait</main><script>
const ids = Array.from({length:31}, () => setInterval(() => {}, 60000));
requestAnimationFrame(() => {
    ids.forEach(clearInterval);
    const main = document.querySelector("main");
    setTimeout(() => main.textContent = "Replaced", 0);
    setTimeout(() => main.id = "done", 0);
});
</script>"#,
                        "/tasks-512" | "/tasks-513" => r#"200 OK

<main>Wait</main><script>
// Sixteen firings and 31 cancelled registrations per tick cost 512 tasks.
let ticks = 0;
const id = setInterval(() => {
    ++ticks;
    const count = ticks === 16 && location.pathname.endsWith("513") ? 32 : 31;
    for (let i = 0; i < count; i++) {
        cancelAnimationFrame(requestAnimationFrame(() => { throw new Error("unexpected"); }));
    }
    if (ticks === 16) {
        clearTimeout(id);
        const main = document.querySelector("main");
        main.textContent = "Ran " + ticks;
        main.id = "done";
    }
}, 0);
</script>"#,
                        "/scheduled-chain" => r#"200 OK

<main>Wait</main><script>
const log = [], main = document.querySelector("main");
setTimeout(label => {
    log.push(label);
    queueMicrotask(() => log.push("promise"));
    requestIdleCallback(deadline => {
        if (deadline instanceof IdleDeadline) log.push("idle");
        setTimeout(() => {
            main.textContent = log.join(" ");
            main.id = "done";
        }, 0);
        throw new ReferenceError("private callback detail");
    });
    const error = new TypeError("private callback detail");
    for (const key of ["name", "message", "stack"])
        Object.defineProperty(error, key, {get() { log.push("inspected"); return "private callback detail"; }});
    throw error;
}, 0, "timer");
</script>"#,
                        "/callback-64" | "/callback-65" => r#"200 OK

<main>Wait</main><script>
const count = location.pathname.endsWith("65") ? 64 : 63;
for (let i = 0; i < count; ++i)
    document.addEventListener("DOMContentLoaded", () => { throw new Error("private callback detail"); });
setTimeout(() => {
    const main = document.querySelector("main");
    main.textContent = "Ready";
    main.id = "done";
    throw new Error("private callback detail");
}, 0);
</script>"#,
                        "/callback-limit" | "/callback-quota" | "/callback-object" | "/callback-proxy" => r#"200 OK

<main>Wait</main><script>
setTimeout(() => {
    document.querySelector("main").id = "done";
    if (location.pathname.endsWith("limit")) throw new RangeError("private callback detail");
    if (location.pathname.endsWith("quota")) localStorage.setItem("too-big", "x".repeat(131073));
    if (location.pathname.endsWith("proxy")) throw new Proxy(new Error(), {});
    throw Object.create(TypeError.prototype);
}, 0);
</script>"#,
                        "/callback-import" => r#"200 OK

<main>Wait</main><script>
import("/private/asset.js").catch(reason => setTimeout(() => {
    document.querySelector("main").id = "done";
    throw reason;
}, 0));
</script>"#,
                        "/synthetic" => r#"200 OK

<main>Wait</main><script>
setTimeout(() => {
    document.addEventListener("DOMContentLoaded", () => { throw new Error("private callback detail"); });
    document.querySelector("main").id = "done";
    document.dispatchEvent(new Event("DOMContentLoaded"));
}, 0);
</script>"#,
                        "/compare" => r#"200 OK

<main><p>Loading</p><p>Other</p></main>
<script>setTimeout(() => {
  document.querySelector("p").textContent = navigator.language;
  document.querySelector("main").id = "done";
}, 15)</script>"#,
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
                        "/recover" if first => "503 Busy\nRetry-After: 0\n\n",
                        "/recover" => "200 OK\n\nReady <a href='/recover#same'>Self</a>",
                        "/limited" => "200 OK\n\n<a href='/always-busy'>Busy</a><a href='/guide/final'>Done</a>",
                        "/always-busy" => "429 Slow Down\n\n",
                        "/over-limit" => "503 Busy\nRetry-After: 61\n\n",
                        "/retry-links" => "200 OK\n\n<a href='/recover'>Next</a><a href='/recover#2'>Duplicate</a><a href='/private'>Forbidden</a><a href='/missing'>Gone</a>",
                        "/retry-script" => "200 OK\n\n<body><script>fetch('/always-busy').catch(() => {});</script>",
                        "/interrupted" => "200 OK\n\n<a href='/fast'>First</a><a href='/slow'>Second</a>",
                        "/fast" => "200 OK\n\nCommitted",
                        "/slow" if first => {
                            // Let the test interrupt the crawl with this request in flight.
                            let _ = stream.fill_buf().await;
                            return;
                        }
                        "/slow" => "200 OK\n\nRecovered",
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
async fn partial_crawls_report_skipped_classics_without_replaying_blocked_requests() {
    let site = Site::new("200 OK\n\nUser-agent: *\nDisallow: /private\n").await;
    let seed = format!("{}/partial", site.origin);
    let policy = NetworkPolicy::new(true);
    let mut settings = CrawlSettings {
        javascript: Some(ScriptOptions {
            idle_ms: 5,
            ..Default::default()
        }),
        extract: Some(CrawlExtraction {
            selector: "main".into(),
            limit: 1,
            compare_static: true,
        }),
        ..Default::default()
    };
    let strict = crawl_with(&seed, policy.clone(), options(), settings.clone())
        .await
        .unwrap();
    assert!(strict.pages[0].error.is_some());
    assert!(strict.pages[0].script_issues.is_none());
    assert_eq!(*site.requests.lock().unwrap(), ["/robots.txt", "/partial"]);
    site.requests.lock().unwrap().clear();
    settings.recover_scripts = true;
    let result = crawl_with(&seed, policy.clone(), options(), settings.clone())
        .await
        .unwrap();
    let page = &result.pages[0];
    assert_eq!(page.error, None, "{page:?}");
    let issues = page.script_issues.as_ref().unwrap();
    assert_eq!(issues.blocked_sources, 2);
    assert_eq!(issues.failed_sources, 1);
    assert_eq!(issues.exceptions, 1);
    assert_eq!(page.texts.as_ref().unwrap(), &["Ready"]);
    assert_eq!(page.control.as_ref().unwrap().texts, ["Wait"]);
    assert_eq!(result.javascript.as_ref().unwrap().blocked_by_robots, 1);
    assert!(!serde_json::to_string(&result)
        .unwrap()
        .contains("sensitive message"));
    assert_eq!(
        *site.requests.lock().unwrap(),
        ["/robots.txt", "/partial", "/missing"]
    );
    site.requests.lock().unwrap().clear();
    settings.javascript.as_mut().unwrap().max_subrequests = 0;
    let result = crawl_with(&seed, policy, options(), settings)
        .await
        .unwrap();
    assert_eq!(result.javascript.unwrap().over_budget, 1);
    assert_eq!(*site.requests.lock().unwrap(), ["/robots.txt", "/partial"]);
}

async fn lifecycle_read(site: &Site, path: &str, recover_scripts: bool) -> CrawledPage {
    let settings = CrawlSettings {
        recover_scripts,
        javascript: Some(ScriptOptions {
            idle_ms: 5,
            wait_for: Some("#done".into()),
            ..Default::default()
        }),
        extract: Some(CrawlExtraction {
            selector: "main".into(),
            limit: 1,
            compare_static: true,
        }),
        ..Default::default()
    };
    let url = format!("{}{path}", site.origin);
    let mut result = crawl_with(&url, NetworkPolicy::new(true), options(), settings)
        .await
        .unwrap();
    assert!(!serde_json::to_string(&result)
        .unwrap()
        .contains("private callback detail"));
    assert_eq!(result.pages.len(), 1);
    result.pages.pop().unwrap()
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn startup_listener_recovery_preserves_order_once_and_propagation() {
    let site = Site::new("404 Not Found\n\n").await;
    let strict = lifecycle_read(&site, "/startup", false).await;
    assert_eq!(strict.error, Some("javascript"));
    assert!(!strict.control.unwrap().initialized);
    assert!(strict.script_issues.is_none());

    let page = lifecycle_read(&site, "/startup", true).await;
    assert_eq!(page.error, None, "{page:?}");
    let control = page.control.unwrap();
    assert!(control.initialized);
    assert_eq!(control.texts, ["Wait"]);
    assert_eq!(
        page.texts.unwrap(),
        ["once interactive ready complete property load"]
    );
    let issues = page.script_issues.unwrap();
    assert_eq!(issues.exceptions, 3);
    assert_eq!((issues.failed_sources, issues.blocked_sources), (0, 0));
    assert_eq!(
        *site.requests.lock().unwrap(),
        ["/robots.txt", "/startup", "/robots.txt", "/startup"]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn recovery_reports_late_classic_errors_and_respects_robots() {
    let site = Site::new("200 OK\n\nUser-agent: *\nDisallow: /private\n").await;
    let page = lifecycle_read(&site, "/late-errors", true).await;
    assert_eq!(page.error, None, "{page:?}");
    assert_eq!(page.texts.unwrap(), ["Fallback 2"]);
    let issues = page.script_issues.unwrap();
    assert_eq!(issues.exceptions, 1);
    assert_eq!((issues.failed_sources, issues.blocked_sources), (1, 1));
    let mut requests = site.requests.lock().unwrap().clone();
    requests.sort();
    assert_eq!(
        requests,
        ["/late-errors", "/missing", "/robots.txt", "/throws.js"]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn startup_recovery_requires_an_actual_error() {
    let site = Site::new("404 Not Found\n\n").await;
    let page = lifecycle_read(&site, "/fake-exception", true).await;
    assert_eq!(page.error, Some("javascript"));
    assert_eq!(page.script_issues.unwrap().exceptions, 0);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn load_listener_recovery_counts_errors_after_a_dynamic_classic() {
    let site = Site::new("404 Not Found\n\n").await;
    let page = lifecycle_read(&site, "/late-load", true).await;
    assert_eq!(page.error, None, "{page:?}");
    assert_eq!(page.texts.unwrap(), ["Chunk loaded"]);
    let issues = page.script_issues.unwrap();
    assert_eq!(issues.exceptions, 1);
    assert_eq!((issues.failed_sources, issues.blocked_sources), (0, 0));
    assert_eq!(
        *site.requests.lock().unwrap(),
        ["/robots.txt", "/late-load", "/late.js"]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn startup_listener_recovery_stops_after_64_exceptions() {
    let site = Site::new("404 Not Found\n\n").await;
    let at_limit = lifecycle_read(&site, "/listeners-64", true).await;
    assert_eq!(at_limit.error, None, "{at_limit:?}");
    assert_eq!(at_limit.texts.unwrap(), ["Ready"]);
    assert_eq!(at_limit.script_issues.unwrap().exceptions, 64);
    let over = lifecycle_read(&site, "/listeners-65", true).await;
    assert_eq!(over.error, Some("javascript"));
    assert!(over.texts.is_none());
    assert_eq!(over.script_issues.unwrap().exceptions, 64);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn frame_recovery_keeps_later_callbacks_and_honors_microtask_cancellation() {
    let site = Site::new("404 Not Found\n\n").await;
    let strict = lifecycle_read(&site, "/frame-error", false).await;
    assert_eq!(strict.error, Some("javascript"));
    assert!(strict.texts.is_none());

    let page = lifecycle_read(&site, "/frame-error", true).await;
    assert_eq!(page.error, None, "{page:?}");
    assert_eq!(page.control.unwrap().texts, ["Wait"]);
    assert_eq!(page.texts.unwrap(), ["first microtask same frame"]);
    assert_eq!(page.script_issues.unwrap().exceptions, 1);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn frame_batches_and_interval_ticks_obey_pending_and_total_task_limits() {
    let site = Site::new("404 Not Found\n\n").await;
    for (path, expected) in [
        ("/frame-32", "Ran 32"),
        ("/replace-timers", "Replaced"),
        ("/tasks-512", "Ran 16"),
    ] {
        let page = lifecycle_read(&site, path, true).await;
        assert_eq!(page.error, None, "{path} {page:?}");
        assert_eq!(page.texts.unwrap(), [expected]);
        assert_eq!(page.script_issues.unwrap().exceptions, 0);
    }
    for path in ["/frame-33", "/tasks-513"] {
        let page = lifecycle_read(&site, path, true).await;
        assert_eq!(page.error, Some("javascript"), "{path} {page:?}");
        assert!(page.texts.is_none());
        assert_eq!(page.script_issues.unwrap().exceptions, 0);
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn scheduled_recovery_flushes_prior_jobs_once_and_keeps_strict_reads_strict() {
    let site = Site::new("404 Not Found\n\n").await;
    let strict = lifecycle_read(&site, "/scheduled-chain", false).await;
    assert_eq!(strict.error, Some("javascript"));
    assert!(strict.texts.is_none());
    assert!(strict.script_issues.is_none());

    let page = lifecycle_read(&site, "/scheduled-chain", true).await;
    assert_eq!(page.error, None, "{page:?}");
    assert_eq!(page.control.unwrap().texts, ["Wait"]);
    assert_eq!(page.texts.unwrap(), ["timer promise idle"]);
    let issues = page.script_issues.unwrap();
    assert_eq!(issues.exceptions, 2);
    assert_eq!((issues.blocked_sources, issues.failed_sources), (0, 0));
    assert_eq!(
        *site.requests.lock().unwrap(),
        [
            "/robots.txt",
            "/scheduled-chain",
            "/robots.txt",
            "/scheduled-chain"
        ]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn scheduled_recovery_shares_the_page_exception_budget() {
    let site = Site::new("404 Not Found\n\n").await;
    let page = lifecycle_read(&site, "/callback-64", true).await;
    assert_eq!(page.error, None, "{page:?}");
    assert_eq!(page.texts.unwrap(), ["Ready"]);
    assert_eq!(page.script_issues.unwrap().exceptions, 64);
    let over = lifecycle_read(&site, "/callback-65", true).await;
    assert_eq!(over.error, Some("javascript"));
    assert!(over.texts.is_none());
    assert_eq!(over.script_issues.unwrap().exceptions, 64);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn scheduled_recovery_excludes_limits_import_failures_and_error_lookalikes() {
    let site = Site::new("200 OK\n\nUser-agent: *\nDisallow: /private\n").await;
    for path in [
        "/callback-limit",
        "/callback-quota",
        "/callback-object",
        "/callback-proxy",
        "/callback-import",
    ] {
        let page = lifecycle_read(&site, path, true).await;
        assert_eq!(page.error, Some("javascript"), "{path} {page:?}");
        assert!(page.texts.is_none());
        assert_eq!(page.script_issues.unwrap().exceptions, 0, "{path}");
    }
    assert!(!site
        .requests
        .lock()
        .unwrap()
        .iter()
        .any(|path| path.starts_with("/private")));
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn synthetic_ready_event_in_a_timer_stays_strict() {
    let site = Site::new("404 Not Found\n\n").await;
    let page = lifecycle_read(&site, "/synthetic", true).await;
    assert!(page.control.unwrap().initialized);
    assert_eq!(page.error, Some("javascript"));
    assert!(page.texts.is_none());
    assert_eq!(page.script_issues.unwrap().exceptions, 0);
}

#[test]
fn prepared_extraction_preserves_order_limits_and_current_dom_text() {
    fn assert_send_sync<T: Send + Sync>() {}
    assert_send_sync::<PreparedExtraction>();
    let css = "main > a[href], main > span, main > button";
    let mut plan = PreparedExtraction {
        selector: crate::document::selector(css).unwrap(),
        limit: 100,
        compare_static: true,
    };
    let url = Url::parse("https://example.org/").unwrap();
    let mut dom = Dom::new(
        url.clone(),
        200,
        "<template><main><span>Ignored</span></main></template>\
         <main><button> A   B </button><span hidden>Hidden</span><a href='/link'>京都</a></main>",
        1,
    )
    .unwrap();
    let full = |dom: &Dom, limit| {
        dom.extract(css, limit)
            .unwrap()
            .into_iter()
            .map(|item| item.text)
            .collect::<Vec<_>>()
    };
    assert_eq!(plan.texts(&dom), ["A B", "", "京都"]);
    assert_eq!(plan.texts(&dom), full(&dom, plan.limit));
    let main = dom.call("query", -1, "main", "").unwrap().as_i64().unwrap() as i32;
    dom.call("setHtml", main, "<span>Ready</span>", "").unwrap();
    assert_eq!(plan.texts(&dom), ["Ready"]);

    let html = format!(
        "<main><span>{}</span>{}</main>",
        "語".repeat(1001),
        "<span>More</span>".repeat(105)
    );
    let second = Dom::new(url, 200, &html, 2).unwrap();
    for limit in [1, 3, 100] {
        plan.limit = limit;
        let texts = plan.texts(&second);
        assert_eq!(texts.len(), limit);
        assert_eq!(texts[0], format!("{}…", "語".repeat(1000)));
        assert_eq!(texts, full(&second, limit));
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn extraction_uses_one_response_and_the_ready_revision() {
    let site = Site::new("404 Not Found\n\n").await;
    let url = format!("{}/compare", site.origin);
    let mut settings = CrawlSettings {
        language: Some("fr-CA".into()),
        extract: Some(CrawlExtraction {
            selector: "main p".into(),
            limit: 1,
            compare_static: true,
        }),
        javascript: Some(ScriptOptions {
            idle_ms: 5,
            wait_for: Some("#done".into()),
            ..Default::default()
        }),
        ..Default::default()
    };
    let policy = NetworkPolicy::new(true);
    let result = crawl_with(&url, policy.clone(), options(), settings.clone())
        .await
        .unwrap();
    let page = &result.pages[0];
    assert_eq!(page.error, None);
    let control = page.control.as_ref().unwrap();
    assert_eq!(control.texts, ["Loading"]);
    assert_eq!(control.script_candidates, 1);
    assert!(control.initialized);
    assert_eq!(page.texts.as_ref().unwrap(), &["fr-CA"]);
    assert_eq!(*site.requests.lock().unwrap(), ["/robots.txt", "/compare"]);

    settings.javascript = None;
    assert!(
        crawl_with(&url, policy.clone(), options(), settings.clone())
            .await
            .is_err()
    );
    settings.extract.as_mut().unwrap().compare_static = false;
    let result = crawl_with(&url, policy.clone(), options(), settings.clone())
        .await
        .unwrap();
    assert_eq!(result.pages[0].texts.as_ref().unwrap(), &["Loading"]);
    assert!(result.pages[0].control.is_none());
    site.requests.lock().unwrap().clear();
    settings.extract.as_mut().unwrap().selector = "[".into();
    assert!(matches!(
        crawl_with(&url, policy, options(), settings).await,
        Err(BrowserError::InvalidSelector(_))
    ));
    assert!(site.requests.lock().unwrap().is_empty());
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
    let static_report = crawl(&seed, policy.clone(), opts).await.unwrap();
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
    assert!(crawl_with(&seed, policy.clone(), options(), run(129))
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
    let dir = site.checkpoint_dir();
    let save = CrawlSettings {
        overview: true,
        checkpoint: Some(dir.clone()),
        ..CrawlSettings::default()
    };
    let opts = CrawlOptions {
        max_pages: 1,
        ..options()
    };
    let first = crawl_with(&seed, policy.clone(), opts, save.clone())
        .await
        .unwrap();
    assert_eq!(first.pages[0].overview.as_ref().unwrap().control_total, 2);
    let progress = first.progress.unwrap();
    assert_eq!(progress.pending, 1);
    assert_eq!(progress.skipped_queries, 1);
    assert!(first.truncated);
    let path = dir.join(progress.last_checkpoint.unwrap());
    let contents = fs::read_to_string(&path).unwrap();
    assert!(!contents.contains("secret") && !contents.contains("omit"));
    assert!(crawl_with(&seed, policy.clone(), opts, save).await.is_err());
    let resume = CrawlSettings {
        resume: Some(path.clone()),
        ..CrawlSettings::default()
    };
    let restricted = policy
        .clone()
        .with_allowed_origins(["https://example.org"])
        .unwrap();
    assert!(matches!(
        crawl_with(&seed, restricted, opts, resume.clone()).await,
        Err(BrowserError::UrlPolicy(_))
    ));
    assert_eq!(*site.requests.lock().unwrap(), ["/robots.txt", "/queue"]);
    assert!(
        crawl_with(&site.origin, policy.clone(), opts, resume.clone())
            .await
            .is_err()
    );
    let second = crawl_with(&seed, policy.clone(), opts, resume.clone())
        .await
        .unwrap();
    assert_eq!(second.pages.len(), 1);
    assert_eq!(second.pages[0].text, "Done Home");
    assert_eq!(second.progress.unwrap().pending, 0);
    assert!(!second.truncated);
    // Simulate a queued path that is no longer allowed by the current robots response.
    fs::write(&path, contents.replace("/resume", "/private")).unwrap();
    let denied = crawl_with(&seed, policy.clone(), opts, resume.clone())
        .await
        .unwrap();
    assert!(denied.pages.is_empty());
    assert_eq!(denied.blocked, 1);
    for changed in ["/queue", "/resume?secret=1", "/resume#fragment"] {
        fs::write(&path, contents.replace("/resume", changed)).unwrap();
        assert!(crawl_with(&seed, policy.clone(), opts, resume.clone())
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
    assert!(crawl_with(&seed, policy.clone(), opts, resume.clone())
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

#[test]
fn retries_respect_server_delays_and_the_transient_status_list() {
    let mut headers = header::HeaderMap::new();
    for status in [408, 429, 500, 502, 503, 504] {
        assert_eq!(
            retry_after_ms(StatusCode::from_u16(status).unwrap(), &headers),
            Some(0)
        );
    }
    for status in [301, 401, 403, 404, 409, 501, 505] {
        assert_eq!(
            retry_after_ms(StatusCode::from_u16(status).unwrap(), &headers),
            None
        );
    }
    let busy = StatusCode::SERVICE_UNAVAILABLE;
    for invalid in [
        "+1",
        "1.5",
        "61",
        "Fri, 31 Dec 2099 23:59:59 GMT",
        "18446744073709551615",
    ] {
        headers.insert(header::RETRY_AFTER, invalid.parse().unwrap());
        assert_eq!(retry_after_ms(busy, &headers), None);
    }
    headers.insert(header::RETRY_AFTER, "60".parse().unwrap());
    assert_eq!(retry_after_ms(busy, &headers), Some(60_000));
    headers.append(header::RETRY_AFTER, "5".parse().unwrap());
    assert_eq!(retry_after_ms(busy, &headers), None);
}

#[tokio::test]
async fn retries_are_opt_in_and_apply_only_to_transient_document_gets() {
    let site = Site::new("200 OK\n\nUser-agent: *\nDisallow: /private").await;
    let policy = NetworkPolicy::new(true);
    let busy = format!("{}/always-busy", site.origin);
    let run = |retries| CrawlSettings {
        retries,
        ..Default::default()
    };
    assert!(crawl_with(&busy, policy.clone(), options(), run(4))
        .await
        .is_err());
    let once = crawl(&busy, policy.clone(), options()).await.unwrap();
    assert_eq!(once.pages[0].status, Some(429));
    assert!(once.retry_failures.is_empty());
    let serialized = serde_json::to_string(&once).unwrap();
    assert!(!serialized.contains("attempt") && !serialized.contains("retry_failures"));
    let over = crawl_with(
        &format!("{}/over-limit", site.origin),
        policy.clone(),
        options(),
        run(3),
    )
    .await
    .unwrap();
    assert_eq!(over.pages[0].status, Some(503));
    assert!(over.retry_failures.is_empty());
    let js = CrawlSettings {
        javascript: Some(ScriptOptions {
            idle_ms: 20,
            ..ScriptOptions::default()
        }),
        ..run(3)
    };
    let script = crawl_with(
        &format!("{}/retry-script", site.origin),
        policy.clone(),
        options(),
        js,
    )
    .await
    .unwrap();
    assert_eq!(script.javascript.unwrap().subrequests, 1);
    assert_eq!(
        *site.requests.lock().unwrap(),
        [
            "/robots.txt",
            "/always-busy",
            "/robots.txt",
            "/over-limit",
            "/robots.txt",
            "/retry-script",
            "/always-busy"
        ]
    );
    site.requests.lock().unwrap().clear();
    let started = Instant::now();
    let report = crawl_with(
        &format!("{}/retry-links", site.origin),
        policy,
        CrawlOptions {
            max_pages: 4,
            ..options()
        },
        run(2),
    )
    .await
    .unwrap();
    assert!(started.elapsed() >= Duration::from_millis(250));
    assert_eq!(report.blocked, 1);
    assert!(!report.truncated);
    assert_eq!(report.pages.len(), 3);
    assert_eq!(report.retry_failures.len(), 1);
    assert_eq!(report.retry_failures[0].status, Some(503));
    assert_eq!(report.pages[1].status, Some(404));
    assert_eq!(report.pages[2].text, "Ready Self");
    assert_eq!(report.pages[2].attempt, 2);
    let mut requests = site.requests.lock().unwrap().clone();
    requests.sort();
    assert_eq!(
        requests,
        [
            "/missing",
            "/recover",
            "/recover",
            "/retry-links",
            "/robots.txt"
        ]
    );
}

#[tokio::test]
async fn checkpoints_preserve_the_page_budget_and_retry_limit() {
    use std::fs;
    let site = Site::new("404 Not Found\n\n").await;
    let seed = format!("{}/always-busy", site.origin);
    let policy = NetworkPolicy::new(true);
    let dir = site.checkpoint_dir();
    let opts = CrawlOptions {
        max_pages: 1,
        ..options()
    };
    let first = crawl_with(
        &seed,
        policy.clone(),
        opts,
        CrawlSettings {
            retries: 1,
            checkpoint: Some(dir.clone()),
            ..Default::default()
        },
    )
    .await
    .unwrap();
    assert!(first.truncated && first.pages.is_empty());
    assert_eq!(first.retry_failures.len(), 1);
    let progress = first.progress.unwrap();
    assert_eq!(progress.pending, 1);
    let path = dir.join(progress.last_checkpoint.unwrap());
    let json: serde_json::Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
    let resume = |retries| CrawlSettings {
        retries,
        resume: Some(path.clone()),
        ..Default::default()
    };
    assert!(crawl_with(&seed, policy.clone(), opts, resume(2))
        .await
        .is_err());
    for (column, value) in [(2, 1), (2, 3), (3, 0), (3, 60_001)] {
        let mut bad = json.clone();
        bad["pending"][0][column] = value.into();
        assert!(fs::write(&path, serde_json::to_vec(&bad).unwrap()).is_ok());
        assert!(crawl_with(&seed, policy.clone(), opts, resume(1))
            .await
            .is_err());
    }
    fs::write(&path, serde_json::to_vec(&json).unwrap()).unwrap();
    let second = crawl_with(&seed, policy, opts, resume(1)).await.unwrap();
    assert!(!second.truncated && second.retry_failures.is_empty());
    assert_eq!(second.pages[0].status, Some(429));
    assert_eq!(second.pages[0].attempt, 2);
    assert_eq!(second.progress.unwrap().pending, 0);
    assert_eq!(
        *site.requests.lock().unwrap(),
        ["/robots.txt", "/always-busy", "/robots.txt", "/always-busy"]
    );
    fs::remove_file(path).unwrap();
    fs::remove_dir(dir).unwrap();
}

#[tokio::test]
async fn interrupting_a_batch_preserves_its_committed_prefix() {
    use std::fs;
    let site = Site::new("404 Not Found\n\n").await;
    let seed = format!("{}/interrupted", site.origin);
    let policy = NetworkPolicy::new(true);
    let dir = site.checkpoint_dir();
    let save = CrawlSettings {
        checkpoint: Some(dir.clone()),
        ..Default::default()
    };
    let first_seed = seed.clone();
    let first_policy = policy.clone();
    let task =
        tokio::spawn(async move { crawl_with(&first_seed, first_policy, options(), save).await });
    let path = dir.join("batch-002.json");
    tokio::time::timeout(Duration::from_secs(5), async {
        while !path.is_file() || site.requests.lock().unwrap().len() < 4 {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    })
    .await
    .unwrap();
    task.abort();
    assert!(task.await.unwrap_err().is_cancelled());
    let second = crawl_with(
        &seed,
        policy,
        options(),
        CrawlSettings {
            resume: Some(path.clone()),
            ..Default::default()
        },
    )
    .await
    .unwrap();
    assert_eq!(second.pages.len(), 1);
    assert_eq!(second.pages[0].text, "Recovered");
    assert_eq!(second.progress.unwrap().pending, 0);
    assert_eq!(
        &site.requests.lock().unwrap()[4..],
        ["/robots.txt", "/slow"]
    );
    fs::remove_file(dir.join("batch-001.json")).unwrap();
    fs::remove_file(path).unwrap();
    fs::remove_dir(dir).unwrap();
}

#[tokio::test]
async fn origin_allowlist_checks_the_seed_before_robots_and_keeps_crawls_on_origin() {
    let site = Site::new("404 Not Found\n\n").await;
    let other = Site::new("404 Not Found\n\n").await;
    let policy = NetworkPolicy::new(true)
        .with_allowed_origins([&site.origin])
        .unwrap();
    assert!(matches!(
        crawl(&other.origin, policy.clone(), options()).await,
        Err(BrowserError::UrlPolicy(_))
    ));
    assert!(other.requests.lock().unwrap().is_empty());
    let report = crawl(&format!("{}/allowed", site.origin), policy, options())
        .await
        .unwrap();
    assert_eq!(report.pages.last().unwrap().text, "Final");
    assert_eq!(
        *site.requests.lock().unwrap(),
        ["/robots.txt", "/allowed", "/guide/final"]
    );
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

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn exported_prefix_survives_an_interrupted_write_in_each_format() {
    use std::fs;
    use std::io::Write;
    for format in [
        ExportFormat::Jsonl,
        ExportFormat::Csv,
        ExportFormat::Markdown,
    ] {
        let site = Site::new("404 Not Found\n\n").await;
        let seed = format!("{}/queue", site.origin);
        let policy = NetworkPolicy::new(true);
        let root = site.checkpoint_dir();
        fs::create_dir(&root).unwrap();
        let configure = |subdir: &str, resume: Option<PathBuf>| CrawlSettings {
            resume,
            checkpoint: Some(root.join(subdir)),
            export: Some(format),
            ..CrawlSettings::default()
        };
        let one = CrawlOptions {
            max_pages: 1,
            ..options()
        };
        let first = crawl_with(&seed, policy.clone(), one, configure("partial", None))
            .await
            .unwrap();
        let progress = first.progress.unwrap();
        assert_eq!(progress.pending, 1);
        let state = root.join("partial").join(progress.last_checkpoint.unwrap());
        let saved = fs::read_to_string(&state).unwrap();
        let file = format!("pages.{}", format.extension());
        assert_eq!(
            serde_json::from_str::<serde_json::Value>(&saved).unwrap()["version"],
            3
        );
        assert!(!saved.contains("secret"));
        let original = root.join("partial").join(&file);
        {
            let mut f = fs::OpenOptions::new().append(true).open(&original).unwrap();
            f.write_all(b"partial next record").unwrap();
        }
        let resumed = crawl_with(
            &seed,
            policy.clone(),
            one,
            configure("resumed", Some(state.clone())),
        )
        .await
        .unwrap();
        assert_eq!(resumed.pages.len(), 1);
        assert_eq!(
            *site.requests.lock().unwrap(),
            ["/robots.txt", "/queue", "/robots.txt", "/resume"]
        );
        let complete = crawl_with(&seed, policy.clone(), options(), configure("clean", None))
            .await
            .unwrap();
        assert_eq!(complete.pages.len(), 2);
        let restored = fs::read(root.join("resumed").join(&file)).unwrap();
        assert_eq!(restored, fs::read(root.join("clean").join(&file)).unwrap());
        assert!(fs::read(&original)
            .unwrap()
            .ends_with(b"partial next record"));
        assert!(!restored.windows(19).any(|w| w == b"partial next record"));
        if format == ExportFormat::Jsonl {
            assert_eq!(String::from_utf8(restored).unwrap().lines().count(), 2);
        }
        let count = site.requests.lock().unwrap().len();
        let mut other = configure("other", Some(state.clone()));
        other.language = Some("es".into());
        assert!(crawl_with(&seed, policy.clone(), one, other).await.is_err());
        assert!(!root.join("other").exists());
        let mut changed = fs::read(&original).unwrap();
        changed[0] ^= 1;
        fs::write(&original, &changed).unwrap();
        assert!(crawl_with(
            &seed,
            policy.clone(),
            one,
            configure("damaged", Some(state.clone()))
        )
        .await
        .is_err());
        assert!(!root.join("damaged").join(&file).exists());
        fs::write(&original, []).unwrap();
        assert!(
            crawl_with(&seed, policy, one, configure("short", Some(state)))
                .await
                .is_err()
        );
        assert_eq!(count, site.requests.lock().unwrap().len());
        fs::remove_dir_all(root).unwrap();
    }
}

#[tokio::test]
async fn export_omits_requeued_attempts_and_rejects_an_incompatible_resume() {
    use std::fs;
    let site = Site::new("404 Not Found\n\n").await;
    let seed = format!("{}/recover", site.origin);
    let root = site.checkpoint_dir();
    let policy = NetworkPolicy::new(true);
    fs::create_dir(&root).unwrap();
    let options = CrawlOptions {
        max_pages: 1,
        ..options()
    };
    let settings = CrawlSettings {
        checkpoint: Some(root.join("first")),
        export: Some(ExportFormat::Jsonl),
        retries: 1,
        ..CrawlSettings::default()
    };
    let first = crawl_with(&seed, policy.clone(), options, settings.clone())
        .await
        .unwrap();
    assert_eq!(first.retry_failures.len(), 1);
    assert!(fs::read(root.join("first/pages.jsonl")).unwrap().is_empty());
    let saved = root
        .join("first")
        .join(first.progress.unwrap().last_checkpoint.unwrap());
    let resume = CrawlSettings {
        resume: Some(saved),
        checkpoint: Some(root.join("second")),
        ..settings
    };
    let invalid = CrawlSettings {
        export: None,
        ..resume.clone()
    };
    assert!(crawl_with(&seed, policy.clone(), options, invalid)
        .await
        .is_err());
    assert!(!root.join("second").exists());
    let second = crawl_with(&seed, policy, options, resume).await.unwrap();
    assert_eq!(second.pages.len(), 1);
    let page: serde_json::Value =
        serde_json::from_slice(&fs::read(root.join("second/pages.jsonl")).unwrap()).unwrap();
    assert_eq!(page["attempt"], 2);
    assert_eq!(page["status"], 200);
    fs::remove_dir_all(root).unwrap();
}

#[tokio::test]
async fn path_scope_checks_the_seed_before_robots_and_requires_in_scope_robots_redirects() {
    let site = Site::new("302 Found\nLocation: /outside\n\n").await;
    for (path, prefix) in [
        ("/guide/final", "/guide/.."),
        ("/other", "/guide"),
        ("/guide/final", "/guide"),
    ] {
        let settings = CrawlSettings {
            path_prefix: Some(prefix.into()),
            ..Default::default()
        };
        assert!(crawl_with(
            &format!("{}{path}", site.origin),
            NetworkPolicy::new(true),
            options(),
            settings
        )
        .await
        .is_err());
    }
    assert_eq!(*site.requests.lock().unwrap(), ["/robots.txt"]);
}

#[tokio::test]
async fn require_robots_rejects_missing_files_without_contacting_the_seed() {
    for response in ["404 Not Found\n\n", "410 Gone\n\n"] {
        let site = Site::new(response).await;
        let seed = format!("{}/guide/final", site.origin);
        let settings = CrawlSettings {
            require_robots: true,
            ..Default::default()
        };
        assert!(
            crawl_with(&seed, NetworkPolicy::new(true), options(), settings)
                .await
                .is_err()
        );
        assert_eq!(*site.requests.lock().unwrap(), ["/robots.txt"]);
        let report = crawl(&seed, NetworkPolicy::new(true), options())
            .await
            .unwrap();
        assert!(report.pacing.is_none());
        assert_eq!(report.pages[0].status, Some(200));
    }
}

#[tokio::test]
async fn adaptive_cooldown_affects_other_documents_and_survives_restart() {
    let site = Site::new("200 OK\n\nUser-agent: *\nAllow: /").await;
    let seed = format!("{}/limited", site.origin);
    let root = site.checkpoint_dir();
    let policy = NetworkPolicy::new(true);
    let settings = CrawlSettings {
        checkpoint: Some(root.clone()),
        adaptive: true,
        require_robots: true,
        ..Default::default()
    };
    let opts = CrawlOptions {
        concurrency: 1,
        max_pages: 2,
        ..options()
    };
    let first = crawl_with(&seed, policy.clone(), opts, settings)
        .await
        .unwrap();
    let stats = first.pacing.unwrap();
    assert_eq!((stats.slowdowns, stats.longest_wait_ms), (1, 250));
    assert_eq!(first.pages[1].status, Some(429));
    let path = root.join(first.progress.unwrap().last_checkpoint.unwrap());
    let mut again = CrawlSettings {
        resume: Some(path),
        ..Default::default()
    };
    assert!(crawl_with(&seed, policy.clone(), opts, again.clone())
        .await
        .is_err());
    assert_eq!(site.requests.lock().unwrap().len(), 3);
    again.adaptive = true;
    assert!(crawl_with(&seed, policy.clone(), opts, again.clone())
        .await
        .is_err());
    assert_eq!(site.requests.lock().unwrap().len(), 3);
    again.require_robots = true;
    let start = Instant::now();
    let resumed = crawl_with(&seed, policy.clone(), opts, again)
        .await
        .unwrap();
    assert!(start.elapsed() >= Duration::from_millis(250));
    assert_eq!(resumed.pages.len(), 1);
    assert_eq!(resumed.pages[0].status, Some(200));
    std::fs::remove_dir_all(root).unwrap();
    let settings = CrawlSettings {
        adaptive: true,
        ..Default::default()
    };
    let start = Instant::now();
    let full = crawl_with(
        &seed,
        policy,
        CrawlOptions {
            max_pages: 3,
            ..opts
        },
        settings,
    )
    .await
    .unwrap();
    assert!(start.elapsed() >= Duration::from_millis(250));
    assert_eq!(full.pages[2].status, Some(200));
}

#[tokio::test]
async fn adaptive_refuses_to_shorten_a_long_retry_after() {
    let site = Site::new("200 OK\n\nUser-agent: *\nAllow: /").await;
    let seed = format!("{}/over-limit", site.origin);
    let root = site.checkpoint_dir();
    let settings = CrawlSettings {
        export: Some(ExportFormat::Jsonl),
        checkpoint: Some(root.clone()),
        adaptive: true,
        retries: 1,
        ..Default::default()
    };
    let error = crawl_with(&seed, NetworkPolicy::new(true), options(), settings)
        .await
        .unwrap_err();
    assert!(error.to_string().contains("Retry-After"));
    assert_eq!(
        std::fs::metadata(root.join("pages.jsonl")).unwrap().len(),
        0
    );
    assert!(!root.join("batch-001.json").exists());
    std::fs::remove_dir_all(root).unwrap();
    assert_eq!(
        *site.requests.lock().unwrap(),
        ["/robots.txt", "/over-limit"]
    );
}
