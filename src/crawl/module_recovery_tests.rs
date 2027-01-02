use super::*;
use std::sync::Mutex;
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

const READY: &str = r#"<script type="module">
document.querySelector("main").textContent = "Ready";
</script>"#;

async fn read(scripts: &str, recover: bool, limit: usize, csp: bool) -> (CrawlReport, Vec<String>) {
    read_with_limit(scripts, recover, limit, csp, None).await
}

pub(super) async fn read_with_limit(
    scripts: &str,
    recover: bool,
    limit: usize,
    csp: bool,
    max_scripts: Option<usize>,
) -> (CrawlReport, Vec<String>) {
    read_until(scripts, recover, limit, csp, max_scripts, None).await
}

async fn read_until(
    scripts: &str,
    recover: bool,
    limit: usize,
    csp: bool,
    max_scripts: Option<usize>,
    wait_for: Option<&str>,
) -> (CrawlReport, Vec<String>) {
    let server = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let address = server.local_addr().unwrap();
    let policy = if csp {
        "Content-Security-Policy: script-src 'unsafe-inline'\r\n"
    } else {
        ""
    };
    let scripts = scripts.replace("OTHER_HOST", &format!("localhost:{}", address.port()));
    let page =
        format!("200 OK\r\n{policy}Content-Type: text/html\r\n\r\n<main>Wait</main>{scripts}");
    let requests = Arc::new(Mutex::new(Vec::new()));
    let log = requests.clone();
    let task = tokio::spawn(async move {
        while let Ok((socket, _)) = server.accept().await {
            let mut stream = BufReader::new(socket);
            let mut headers = String::new();
            while !headers.ends_with("\r\n\r\n") {
                if stream.read_line(&mut headers).await.unwrap_or(0) == 0 {
                    return;
                }
            }
            let path = headers.split_ascii_whitespace().nth(1).unwrap();
            log.lock().unwrap().push(path.to_owned());
            let response = match path {
                "/robots.txt" => "200 OK\r\n\r\nUser-agent: *\nDisallow: /private\n",
                "/" => &page,
                "/late.js" => {
                    "200 OK\r\nContent-Type: text/javascript\r\n\r\ndocument.querySelector('main').textContent='Inserted'"
                }
                "/worker.js" => {
                    "200 OK\r\nContent-Type: text/javascript\r\n\r\npostMessage('Ready'); close()"
                }
                "/throw.js" => "200 OK\r\nContent-Type: text/javascript\r\n\r\nthrow Error('sensitive')",
                "/events" => "200 OK\r\nContent-Type: text/event-stream\r\n\r\ndata: Ready\n\n",
                "/redirect" => "302 Found\r\nLocation: /private/asset.js\r\n\r\n",
                "/shared.js" => {
                    "200 OK\r\nContent-Type: text/javascript\r\n\r\nexport const label='Ready'"
                }
                "/reject.js" => {
                    "200 OK\r\nContent-Type: text/javascript\r\n\r\n\
                     await new Promise(resolve => setTimeout(resolve, 1)); throw Error('sensitive')"
                }
                "/entry.js" => {
                    "200 OK\r\nContent-Type: text/javascript\r\n\r\n\
                    import '/shared.js'; import '/child.js?token=sensitive'; globalThis.bad = true;"
                }
                "/wrong-mime" => "200 OK\r\nContent-Type: text/html\r\n\r\n<p>Not a script</p>",
                _ => "404 Not Found\r\n\r\nsensitive",
            };
            let reply = format!(
                "HTTP/1.1 {}",
                response.replacen("\r\n", "\r\nConnection: close\r\n", 1)
            );
            let _ = stream.get_mut().write_all(reply.as_bytes()).await;
        }
    });
    let result = crawl_with(
        &format!("http://{address}/"),
        NetworkPolicy::new(true).with_cross_origin_modules(true),
        CrawlOptions {
            delay_ms: 0,
            ..Default::default()
        },
        CrawlSettings {
            javascript: Some(ScriptOptions {
                max_subrequests: limit,
                idle_ms: 5,
                wait_for: wait_for.map(str::to_owned),
            }),
            recover_scripts: recover,
            max_scripts,
            extract: Some(CrawlExtraction {
                selector: "main".into(),
                limit: 1,
                compare_static: true,
            }),
            ..Default::default()
        },
    )
    .await
    .unwrap();
    task.abort();
    let paths = requests.lock().unwrap().clone();
    assert_eq!(result.pages.len(), 1);
    assert!(!serde_json::to_string(&result)
        .unwrap()
        .contains("sensitive"));
    (result, paths)
}

fn recovered(report: &CrawlReport, blocked: usize, failed: usize) {
    let page = &report.pages[0];
    assert_eq!(page.error, None, "{page:?}");
    assert_eq!(page.texts.as_ref().unwrap(), &["Ready"]);
    let control = page.control.as_ref().unwrap();
    assert!(control.initialized);
    assert_eq!(control.texts, ["Wait"]);
    let issues = page.script_issues.as_ref().unwrap();
    assert_eq!(issues.blocked_sources, blocked);
    assert_eq!(issues.failed_sources, failed);
    assert_eq!(issues.exceptions, 0);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn blob_worker_fallbacks_stay_visible_in_script_issue_counts() {
    let scripts = r#"<script>
        const url = URL.createObjectURL(new Blob(["throw Error('sensitive')"],
            {type: "text/javascript"}));
        const job = new Worker(url);
        job.onerror = () => {
            const main = document.querySelector("main");
            main.textContent = "Ready";
            main.id = "fallback";
        };
        URL.revokeObjectURL(url);
    </script>"#;
    for (csp, blocked, failed) in [(true, 1, 0), (false, 0, 1)] {
        // A blocked object URL dispatches a queued local event. Network
        // quiet alone does not mean its fallback has updated the document.
        let (report, paths) = read_until(scripts, true, 8, csp, None, Some("main#fallback")).await;
        recovered(&report, blocked, failed);
        assert_eq!(paths, ["/robots.txt", "/"]);
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn comparison_counts_worker_and_event_stream_failures_once_after_fallback() {
    for (client, path, blocked) in [
        ("Worker", "/missing.js", false),
        ("Worker", "/throw.js", false),
        ("Worker", "/private/worker.js", true),
        ("EventSource", "/missing", false),
        ("EventSource", "/wrong-mime", false),
        ("EventSource", "/private/events", true),
    ] {
        let script = format!(
            r#"<script>
                new {client}('{path}').onerror = () => {{
                    const main = document.querySelector('main');
                    main.textContent = 'Ready';
                    main.id = 'fallback';
                }};
            </script>"#
        );
        let (report, paths) = read_until(&script, true, 8, false, None, Some("#fallback")).await;
        recovered(&report, usize::from(blocked), usize::from(!blocked));
        if blocked {
            assert_eq!(paths, ["/robots.txt", "/"]);
        } else {
            assert_eq!(paths, ["/robots.txt", "/", path]);
        }
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn comparison_keeps_clean_worker_close_stream_eof_and_explicit_cancellation() {
    for client in ["Worker('/worker.js')", "EventSource('/events')"] {
        let script = format!(
            r#"<script>
                new {client}.onmessage = e => {{
                    const main = document.querySelector('main');
                    main.textContent = e.data;
                    main.id = 'delivered';
                }};
            </script>"#
        );
        let (report, _) = read_until(&script, true, 8, false, None, Some("#delivered")).await;
        recovered(&report, 0, 0);
    }
    let script = r#"<script>
        new Worker('/missing.js').terminate();
        new EventSource('/missing').close();
        document.querySelector('main').textContent = 'Ready';
    </script>"#;
    let (report, paths) = read(script, true, 8, false).await;
    recovered(&report, 0, 0);
    assert_eq!(paths, ["/robots.txt", "/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn missing_root_is_strict_by_default_and_cached_during_recovery() {
    let scripts = "<script type=module src='/missing.js'></script>".repeat(3) + READY;
    let (strict, paths) = read(&scripts, false, 8, false).await;
    assert_eq!(strict.pages[0].error, Some("javascript"));
    assert!(strict.pages[0].script_issues.is_none());
    assert!(!strict.pages[0].control.as_ref().unwrap().initialized);
    assert_eq!(paths, ["/robots.txt", "/", "/missing.js"]);
    let (partial, paths) = read(&scripts, true, 8, false).await;
    recovered(&partial, 0, 3);
    assert_eq!(paths, ["/robots.txt", "/", "/missing.js"]);
    assert_eq!(partial.javascript.unwrap().subrequests, 1);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn skip_entire_failed_graph_but_allow_an_independent_root_to_use_its_good_dependency() {
    let scripts = r#"
        <script type=module src="/entry.js"></script>
        <script type=module src="/entry.js"></script>
        <script type=module>
          import {label} from "/shared.js";
          document.querySelector("main").textContent = globalThis.bad ? "Bad" : label;
        </script>"#;
    let (partial, paths) = read(scripts, true, 8, false).await;
    recovered(&partial, 0, 2);
    assert_eq!(
        paths,
        [
            "/robots.txt",
            "/",
            "/entry.js",
            "/shared.js",
            "/child.js?token=sensitive"
        ]
    );
    assert_eq!(partial.javascript.unwrap().subrequests, 3);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn recovery_never_relaxes_origin_robots_or_request_limits() {
    let scripts = format!(
        r#"
        <script type=module>import "http://OTHER_HOST/module.js";</script>
        <script type=module src="/redirect"></script>
        <script type=module>import "/shared.js";</script>{READY}"#
    );
    let (partial, paths) = read(&scripts, true, 1, false).await;
    recovered(&partial, 3, 0);
    assert_eq!(paths, ["/robots.txt", "/", "/redirect"]);
    let stats = partial.javascript.unwrap();
    assert_eq!(stats.subrequests, 1);
    assert_eq!(stats.blocked_by_robots, 1);
    assert_eq!(stats.over_budget, 1);
    assert!(partial.truncated);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn document_policy_still_denies_static_dependencies() {
    let scripts = format!(r#"<script type=module>import "/shared.js";</script>{READY}"#);
    let (partial, paths) = read(&scripts, true, 8, true).await;
    recovered(&partial, 1, 0);
    assert_eq!(paths, ["/robots.txt", "/"]);
    assert_eq!(partial.javascript.unwrap().subrequests, 0);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn module_loading_and_count_errors_remain_fatal() {
    for scripts in [
        "<script type=module src='/wrong-mime'></script>".to_owned(),
        "<script type=module>export const = 1</script>".to_owned(),
        "<script type=importmap>bad json</script>".to_owned(),
        "<script type=module>import '/shared.js'</script>".repeat(64),
    ] {
        let (report, paths) = read(&scripts, true, 8, false).await;
        let page = &report.pages[0];
        assert_eq!(page.error, Some("javascript"), "{page:?}");
        let issues = page.script_issues.as_ref().unwrap();
        assert_eq!((issues.blocked_sources, issues.failed_sources), (0, 0));
        assert!(!paths.iter().any(|path| path == "/shared.js"));
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn rejected_module_evaluations_recover_only_on_request_without_reading_getters() {
    let scripts = r#"
        <script type=module>
          const error = new TypeError("sensitive");
          for (const field of ["name", "message"]) {
            Object.defineProperty(error, field, {get() {
              document.querySelector("main").textContent = "unexpected";
            }});
          }
          throw error;
        </script>
        <script type=module>throw new Error("sensitive")</script>
        <script type=module>
          import {label} from "/shared.js";
          document.querySelector("main").textContent = label;
        </script>"#;
    let (strict, _) = read(scripts, false, 8, false).await;
    assert_eq!(strict.pages[0].error, Some("javascript"));
    assert!(strict.pages[0].script_issues.is_none());
    let (report, paths) = read(scripts, true, 8, false).await;
    let page = &report.pages[0];
    assert_eq!(page.error, None, "{page:?}");
    assert_eq!(page.texts.as_ref().unwrap(), &["Ready"]);
    let issues = page.script_issues.as_ref().unwrap();
    assert_eq!(issues.exceptions, 2);
    assert_eq!((issues.blocked_sources, issues.failed_sources), (0, 0));
    assert_eq!(paths, ["/robots.txt", "/", "/shared.js"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn comparison_counts_only_rejections_still_unhandled_at_the_read() {
    let scripts = r#"<script>
        Promise.reject(Error("sensitive")).catch(() => {});
        const later = Promise.reject("sensitive");
        Promise.resolve().then(() => later.catch(() => {}));
        const timer = Promise.reject("sensitive");
        setTimeout(() => {
            timer.catch(() => {});
            document.querySelector("main").textContent = "Ready";
            document.querySelector("main").id = "settled";
        }, 1);
    </script>"#;
    let (handled, _) = read_until(scripts, true, 8, false, None, Some("#settled")).await;
    recovered(&handled, 0, 0);

    let unhandled = format!(
        r#"{scripts}<script>
            Promise.reject(Error("sensitive"));
            Promise.resolve().then(() => {{ throw Error("sensitive"); }});
        </script>"#
    );
    let (report, _) = read_until(&unhandled, true, 8, false, None, Some("#settled")).await;
    let page = &report.pages[0];
    assert_eq!(page.error, None);
    assert_eq!(page.texts.as_ref().unwrap(), &["Ready"]);
    assert_eq!(page.script_issues.as_ref().unwrap().exceptions, 2);
    let (normal, _) = read_until(&unhandled, false, 8, false, None, Some("#settled")).await;
    assert_eq!(normal.pages[0].error, None);
    assert!(normal.pages[0].script_issues.is_none());
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn comparison_counts_isolated_callback_failures_without_interrupting_delivery() {
    let scripts = r#"<script>
        const main = document.querySelector("main");
        const later = Promise.reject("sensitive");
        new MutationObserver(() => { throw "sensitive"; }).observe(main, {attributes:true});
        new MutationObserver(() => {
            later.catch(() => {});
            main.textContent = "Ready";
        }).observe(main, {attributes:true});
        main.id = "changed";
    </script>"#;
    for recover in [true, false] {
        let (report, _) = read(scripts, recover, 8, false).await;
        let page = &report.pages[0];
        assert_eq!(page.error, None, "{page:?}");
        assert_eq!(page.texts.as_ref().unwrap(), &["Ready"]);
        assert_eq!(
            page.script_issues.as_ref().map(|i| i.exceptions),
            recover.then_some(1)
        );
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn comparison_callback_failures_do_not_consume_the_recovery_budget() {
    let scripts = r#"<script>
        customElements.define("x-test", class extends HTMLElement {
            connectedCallback() { throw Error("sensitive"); }
        });
        for (let i = 0; i < 64; i++) document.body.appendChild(document.createElement("x-test"));
        throw Error("sensitive");
    </script><script>document.querySelector("main").textContent = "Ready"</script>"#;
    let (report, _) = read(scripts, true, 8, false).await;
    let page = &report.pages[0];
    assert_eq!(page.error, None, "{page:?}");
    assert_eq!(page.texts.as_ref().unwrap(), &["Ready"]);
    assert_eq!(page.script_issues.as_ref().unwrap().exceptions, 64);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn comparison_records_caught_import_failures_without_changing_page_fallbacks() {
    for (source, blocked, failed) in [
        ("http://OTHER_HOST/module.js", 1, 0),
        ("/private/asset.js", 1, 0),
        ("/missing.js", 0, 1),
        ("/wrong-mime", 0, 1),
        ("/entry.js", 0, 1),
        ("/reject.js", 0, 1),
        ("/shared.js", 0, 0),
    ] {
        let script = format!(
            r#"<script>
                import("{source}").then(module => module.label, () => "Ready")
                    .then(value => setTimeout(() => {{
                        const main = document.querySelector("main");
                        main.textContent = value;
                        main.id = "settled";
                    }}, 1));
            </script>"#
        );
        let (report, paths) = read_until(&script, true, 8, false, None, Some("#settled")).await;
        recovered(&report, blocked, failed);
        if blocked > 0 {
            assert_eq!(paths, ["/robots.txt", "/"]);
        }
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn comparison_bounds_rejection_counts_without_spending_the_callback_budget() {
    let scripts = r#"<script>
        for (let i = 0; i < 70; i++) Promise.reject("sensitive");
        setTimeout(() => {
            document.querySelector("main").id = "ready";
            throw Error("sensitive");
        }, 1);
    </script>"#;
    let (report, _) = read_until(scripts, true, 8, false, None, Some("#ready")).await;
    assert_eq!(report.pages[0].error, None);
    assert_eq!(
        report.pages[0].script_issues.as_ref().unwrap().exceptions,
        64
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn top_level_await_rejections_are_counted_once_on_the_settling_turn() {
    let scripts = r#"
        <script type=module>
          await new Promise(resolve => setTimeout(resolve, 1));
          document.querySelector("main").textContent += " resumed";
          throw new ReferenceError("sensitive");
        </script>
        <script type=module>document.querySelector("main").textContent = "Ready";</script>"#;
    let (strict, _) = read(scripts, false, 8, false).await;
    assert_eq!(strict.pages[0].error, Some("javascript"));
    let (report, paths) = read(scripts, true, 8, false).await;
    let page = &report.pages[0];
    assert_eq!(page.error, None, "{page:?}");
    assert_eq!(page.texts.as_ref().unwrap(), &["Ready resumed"]);
    assert_eq!(page.script_issues.as_ref().unwrap().exceptions, 1);
    assert_eq!(paths, ["/robots.txt", "/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn module_recovery_rejects_lookalikes_limits_and_uncaught_import_failures() {
    for code in [
        "throw Object.create(TypeError.prototype)",
        "throw new Proxy(new Error(), {getPrototypeOf(){throw new Error('sensitive')}})",
        "throw new RangeError('sensitive')",
        "import {missing} from '/shared.js'",
        "await import('/entry.js')",
        "await import('/wrong-mime')",
        "import.meta.resolve('./'.repeat(8193))",
        "import.meta.resolve('./' + String.fromCodePoint(35486).repeat(1900))",
        "import.meta.resolve('unmapped')",
        "await import('/private/asset.js')",
        "await fetch('/private/asset.js')",
        "for (let i=0; i<129; i++) setTimeout(() => {}, 0)",
    ] {
        let scripts = format!("<script type=module>{code}</script>{READY}");
        let (report, paths) = read(&scripts, true, 8, false).await;
        let page = &report.pages[0];
        assert_eq!(page.error, Some("javascript"), "{code} {page:?}");
        assert_eq!(page.script_issues.as_ref().unwrap().exceptions, 0, "{code}");
        assert!(!paths.iter().any(|path| path.starts_with("/private")));
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn caught_resolver_errors_keep_their_brand_and_do_not_spend_an_exception() {
    let scripts = r#"<script type=module>
        try { import.meta.resolve('./'.repeat(8193)); }
        catch (e) { if (e instanceof TypeError) document.querySelector('main').textContent='Caught'; }
        throw new TypeError("independent");
        </script>"#;
    let (report, paths) = read(scripts, true, 8, false).await;
    let page = &report.pages[0];
    assert_eq!(page.texts.as_ref().unwrap(), &["Caught"]);
    assert_eq!(page.script_issues.as_ref().unwrap().exceptions, 1);
    assert_eq!(paths, ["/robots.txt", "/"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn uncaught_dynamic_evaluation_rejections_remain_fatal() {
    // The imported script loads and links successfully, then its DOM call
    // throws. This is a loader promise rejection, not a missing source.
    let scripts = r#"<script type=module>
        document.querySelector = () => { throw new TypeError("sensitive"); };
        await import("/late.js");
        </script>"#;
    let (report, paths) = read(scripts, true, 8, false).await;
    assert_eq!(paths, ["/robots.txt", "/", "/late.js"]);
    let page = &report.pages[0];
    assert_eq!(page.error, Some("javascript"));
    assert_eq!(page.script_issues.as_ref().unwrap().exceptions, 0);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn a_caught_import_failure_does_not_mask_a_different_evaluation_error() {
    let scripts = format!(
        r#"<script type=module>
        try {{ await import("/entry.js"); }} catch {{}}
        throw new TypeError("sensitive");
        </script>{READY}"#
    );
    let (report, _) = read(&scripts, true, 8, false).await;
    let page = &report.pages[0];
    assert_eq!(page.error, None, "{page:?}");
    assert_eq!(page.texts.as_ref().unwrap(), &["Ready"]);
    assert_eq!(page.script_issues.as_ref().unwrap().exceptions, 1);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn module_rejections_share_the_startup_exception_limit() {
    for listeners in [63, 64] {
        let scripts = format!(
            r#"<script>
              for (let i=0; i<{listeners}; i++)
                document.addEventListener("DOMContentLoaded", () => {{ throw new Error("sensitive"); }});
            </script>
            <script type=module>throw new Error("sensitive")</script>{READY}"#
        );
        let (report, _) = read(&scripts, true, 8, false).await;
        let page = &report.pages[0];
        assert_eq!(page.error, (listeners == 64).then_some("javascript"));
        assert_eq!(page.script_issues.as_ref().unwrap().exceptions, 64);
    }
}
