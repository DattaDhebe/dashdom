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
                "/redirect" => "302 Found\r\nLocation: /private/asset.js\r\n\r\n",
                "/shared.js" => {
                    "200 OK\r\nContent-Type: text/javascript\r\n\r\nexport const label='Ready'"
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
                wait_for: None,
            }),
            recover_scripts: recover,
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
async fn non_source_errors_and_module_count_limits_remain_fatal() {
    for scripts in [
        "<script type=module src='/wrong-mime'></script>".to_owned(),
        "<script type=module>throw new Error('sensitive')</script>".to_owned(),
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
