//! The map fixture records real loopback GETs and supplies a second origin.
use super::*;

pub(super) fn reply(path: &str) -> String {
    let body = match path {
        "/rel/start" => r#"<base href="/rel/">
          <link rel="alternate NeXt" href="one#heading">
          <link rel="next" href="one#again">
          <link rel="NEXT NoFoLlOw" href="ignored">
          <link rel="next" href="$OTHER/foreign">
          <link rel="next" href="$CREDENTIALS/ignored">
          <link rel="canonical" href="representative#first">
          <link rel="CANONICAL" href="representative#again">
          <template><link rel="next" href="ignored"><link rel="canonical" href="ignored"></template>
          <a href="ordinary">Other</a>
          <a href="two" rel="alternate NEXT">Next</a>
          <a href="ignored" rel="nofollow next">Skip</a>
          <a href="blocked" rel="Next">Forbidden</a>"#.to_owned(),
        "/rel/one" => "<link rel=next href='two'><link rel=canonical href='representative'>".into(),
        "/rel/two" => "<link rel=next href='start'>".into(),
        "/rel/conflict" => r#"<link rel=canonical href="first"><link rel=canonical href="third">
            <a href="first">First</a><a href="second">Second</a>"#.into(),
        "/rel/ambiguous" => r#"<link rel=canonical href="third"><link rel=canonical href="$OTHER/ignored">"#.into(),
        "/rel/incomplete" => r#"<link rel=canonical href="third"><link rel=canonical>
            <a href="first">First</a>"#.into(),
        "/rel/nofollow" => "<link rel='canonical nofollow' href='third'>".into(),
        "/rel/denied" => "<link rel='canonical' href='blocked'>".into(),
        "/rel/late" => format!("{}<a rel='next' href='one'>Next</a>", "<a href='ordinary'>Other</a>".repeat(257)),
        "/rel/many" => format!("<link rel='canonical' href='third'>{}", "<link rel=next href='one'>".repeat(16)),
        "/rel/dynamic" => "<link id='route' rel='next' href='before'><script>document.getElementById('route').setAttribute('href','after'); document.documentElement.setAttribute('data-ready','yes')</script>".into(),
        "/rel/after" => "<p data-ready>Done</p>".into(),
        "/rel/query" => r#"<link rel=next href="part?token=sample-a&amp;page=2">
            <link rel=canonical href="identity?token=sample-b"><a href="ordinary">Other</a>"#.into(),
        _ => "<p>Done</p>".into(),
    };
    format!("200 OK\r\nContent-Type: text/html\r\n\r\n{body}")
}

const RULES: &str = "User-agent: *\nDisallow: /rel/blocked";

fn hints() -> CrawlSettings {
    CrawlSettings {
        pagination: true,
        canonical: true,
        ..Default::default()
    }
}

async fn run(
    site: &Site,
    path: &str,
    options: CrawlOptions,
    settings: CrawlSettings,
) -> CrawlReport {
    crawl_with(
        &format!("{}/rel/{path}", site.origin),
        NetworkPolicy::new(true),
        options,
        settings,
    )
    .await
    .unwrap()
}

#[tokio::test]
async fn explicit_relations_follow_one_origin_in_order_and_stop_on_cycles() {
    let site = Site::start(RULES).await;
    run(&site, "start", options(), CrawlSettings::default()).await;
    assert_eq!(
        site.take(),
        ["/robots.txt", "/rel/start", "/rel/ordinary", "/rel/two"]
    );
    let deeper = CrawlOptions {
        max_depth: 4,
        ..options()
    };
    let report = run(&site, "start", deeper, hints()).await;
    assert_eq!(
        site.take(),
        [
            "/robots.txt",
            "/rel/start",
            "/rel/one",
            "/rel/two",
            "/rel/ordinary",
            "/rel/representative"
        ]
    );
    assert_eq!(report.blocked, 1);
    assert!(report.pages[1..].iter().all(|page| page.depth == 1));
    run(
        &site,
        "start",
        CrawlOptions {
            max_depth: 0,
            ..options()
        },
        hints(),
    )
    .await;
    assert_eq!(site.take(), ["/robots.txt", "/rel/start"]);
    run(
        &site,
        "late",
        CrawlOptions {
            max_pages: 2,
            ..options()
        },
        hints(),
    )
    .await;
    assert_eq!(site.take(), ["/robots.txt", "/rel/late", "/rel/one"]);
}

#[tokio::test]
async fn relation_modes_control_their_own_destinations() {
    let site = Site::start(RULES).await;
    let single = |pagination| CrawlSettings {
        pagination,
        canonical: !pagination,
        ..Default::default()
    };
    run(&site, "start", options(), single(true)).await;
    assert_eq!(
        site.take(),
        [
            "/robots.txt",
            "/rel/start",
            "/rel/one",
            "/rel/two",
            "/rel/ordinary"
        ]
    );
    run(&site, "start", options(), single(false)).await;
    assert_eq!(
        site.take(),
        [
            "/robots.txt",
            "/rel/start",
            "/rel/ordinary",
            "/rel/two",
            "/rel/representative"
        ]
    );
}

#[tokio::test]
async fn canonical_hints_neither_collapse_anchors_nor_override_denials() {
    let site = Site::start(RULES).await;
    let canonical = CrawlSettings {
        canonical: true,
        ..Default::default()
    };
    run(&site, "conflict", options(), canonical.clone()).await;
    assert_eq!(
        site.take(),
        ["/robots.txt", "/rel/conflict", "/rel/first", "/rel/second"]
    );
    run(&site, "incomplete", options(), canonical.clone()).await;
    assert_eq!(
        site.take(),
        ["/robots.txt", "/rel/incomplete", "/rel/first"]
    );
    for path in ["ambiguous", "nofollow", "denied"] {
        let report = run(&site, path, options(), canonical.clone()).await;
        assert_eq!(report.blocked, usize::from(path == "denied"));
        assert_eq!(site.take().len(), 2);
    }
    let clipped = run(&site, "many", options(), hints()).await;
    assert!(clipped.truncated);
    assert_eq!(site.take(), ["/robots.txt", "/rel/many", "/rel/one"]);
}

#[tokio::test]
async fn pagination_uses_ready_dom_and_exact_unredacted_request_targets() {
    let site = Site::start(RULES).await;
    let live = CrawlSettings {
        pagination: true,
        javascript: Some(ScriptOptions {
            idle_ms: 5,
            wait_for: Some("[data-ready]".into()),
            ..Default::default()
        }),
        ..Default::default()
    };
    let results = run(&site, "dynamic", options(), live).await;
    assert!(
        results.pages.iter().all(|p| p.error.is_none()),
        "{results:?}"
    );
    assert_eq!(site.take(), ["/robots.txt", "/rel/dynamic", "/rel/after"]);
    let page = run(&site, "query", options(), hints()).await;
    assert_eq!(
        site.take(),
        [
            "/robots.txt",
            "/rel/query",
            "/rel/part?token=sample-a&page=2",
            "/rel/ordinary",
            "/rel/identity?token=sample-b"
        ]
    );
    assert!(!serde_json::to_string(&page).unwrap().contains("sample-"));
}

#[tokio::test]
async fn checkpoint_keeps_relation_options_and_excludes_query_candidates() {
    use std::fs;
    let site = Site::start(RULES).await;
    let root = std::env::temp_dir().join(format!(
        "dashdom-relations-{}-{}",
        std::process::id(),
        site.origin.rsplit(':').next().unwrap()
    ));
    fs::create_dir(&root).unwrap();
    let save = CrawlSettings {
        checkpoint: Some(root.join("first")),
        export: Some(ExportFormat::Jsonl),
        ..hints()
    };
    let report = run(
        &site,
        "query",
        CrawlOptions {
            max_pages: 1,
            ..options()
        },
        save.clone(),
    )
    .await;
    let progress = report.progress.unwrap();
    assert_eq!((progress.pending, progress.skipped_queries), (1, 2));
    let path = root.join("first").join(progress.last_checkpoint.unwrap());
    let saved = fs::read_to_string(&path).unwrap();
    assert!(!saved.contains('?') && !saved.contains("sample-"));
    let resume = CrawlSettings {
        resume: Some(path),
        checkpoint: Some(root.join("continued")),
        ..save
    };
    for (pagination, canonical) in [(false, true), (true, false)] {
        let changed = CrawlSettings {
            pagination,
            canonical,
            ..resume.clone()
        };
        assert!(crawl_with(
            &format!("{}/rel/query", site.origin),
            NetworkPolicy::new(true),
            options(),
            changed
        )
        .await
        .is_err());
    }
    assert_eq!(site.take(), ["/robots.txt", "/rel/query"]);
    let finish = run(&site, "query", options(), resume).await;
    assert_eq!(finish.progress.unwrap().pending, 0);
    assert_eq!(site.take(), ["/robots.txt", "/rel/ordinary"]);
    fs::remove_dir_all(root).unwrap();
}
