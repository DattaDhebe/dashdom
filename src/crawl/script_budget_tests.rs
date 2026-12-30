use super::{module_recovery_tests::read_with_limit, *};

const INLINE: &str = "<script>globalThis.runs = (globalThis.runs || 0) + 1</script>";
const RESULT: &str = "<script>document.querySelector('main').textContent = String(runs)</script>";

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn limit_is_per_page_and_checked_before_loading_any_asset() {
    for (limit, slots) in [(None, 64), (Some(2), 2), (Some(96), 96), (Some(256), 256)] {
        let at_limit = format!("{}{RESULT}", INLINE.repeat(slots - 1));
        let (good, _) = read_with_limit(&at_limit, false, 0, false, limit).await;
        let page = &good.pages[0];
        assert_eq!(page.error, None, "{page:?}");
        assert_eq!(page.texts.as_ref().unwrap(), &[(slots - 1).to_string()]);
        assert_eq!(page.control.as_ref().unwrap().script_candidates, slots);
        assert_eq!(good.javascript.unwrap().max_scripts, limit);

        let over = format!("<script src='/late.js'></script>{at_limit}{INLINE}");
        let (bad, paths) = read_with_limit(&over, true, 8, false, limit).await;
        let page = &bad.pages[0];
        assert_eq!(page.error, Some("javascript"));
        assert_eq!(page.control.as_ref().unwrap().script_candidates, slots + 1);
        assert!(!page.control.as_ref().unwrap().initialized);
        assert_eq!(paths, ["/robots.txt", "/"]);
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn count_excludes_inert_and_disallowed_sources_and_includes_import_maps() {
    let scripts = format!(
        r#"<template>{INLINE}</template>
        <script type="application/json">{{}}</script>
        <script nomodule>throw 1</script>
        <script src="/late.js"></script>
        <script type="importmap">{{}}</script>{INLINE}{RESULT}"#
    );
    for (limit, expected) in [(3, None), (2, Some("javascript"))] {
        let (r, paths) = read_with_limit(&scripts, false, 8, true, Some(limit)).await;
        let page = &r.pages[0];
        assert_eq!(page.control.as_ref().unwrap().script_candidates, 3);
        assert_eq!(page.error, expected);
        assert_eq!(paths, ["/robots.txt", "/"]);
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn static_imports_share_the_budget_but_reuse_a_linked_dependency() {
    let script = r#"<script type=module>import {label} from '/shared.js';
        document.querySelector('main').textContent = label;</script>"#;
    let scripts = script.repeat(2);
    let (no_slot, paths) = read_with_limit(&scripts, true, 8, false, Some(2)).await;
    assert_eq!(no_slot.pages[0].error, Some("javascript"));
    assert_eq!(paths, ["/robots.txt", "/"]);
    let (enough, paths) = read_with_limit(&scripts, false, 8, false, Some(3)).await;
    assert_eq!(enough.pages[0].texts.as_ref().unwrap(), &["Ready"]);
    assert_eq!(paths, ["/robots.txt", "/", "/shared.js"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn late_scripts_and_dynamic_imports_share_the_limit_without_extra_requests() {
    for (script, path, expected) in [
        (
            r#"<script>const s=document.createElement("script");
        s.src="/late.js"; s.onerror=()=>document.querySelector("main").textContent="Denied";
        document.head.appendChild(s)</script>"#,
            "/late.js",
            "Inserted",
        ),
        (
            r#"<script>import("/shared.js").then(m=>m.label,()=>"Denied")
        .then(x=>document.querySelector("main").textContent=x)</script>"#,
            "/shared.js",
            "Ready",
        ),
    ] {
        let (no_slot, paths) = read_with_limit(script, false, 8, false, Some(1)).await;
        assert_eq!(no_slot.pages[0].texts.as_ref().unwrap(), &["Denied"]);
        assert_eq!(paths, ["/robots.txt", "/"]);
        let (enough, paths) = read_with_limit(script, false, 8, false, Some(2)).await;
        assert_eq!(enough.pages[0].texts.as_ref().unwrap(), &[expected]);
        assert_eq!(paths, ["/robots.txt", "/", path]);
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn raising_script_slots_does_not_raise_get_or_exception_limits() {
    let scripts = format!("{}<script src='/late.js'></script>", INLINE.repeat(80));
    let (r, paths) = read_with_limit(&scripts, true, 0, false, Some(96)).await;
    assert_eq!(r.javascript.unwrap().over_budget, 1);
    assert_eq!(
        r.pages[0].script_issues.as_ref().unwrap().blocked_sources,
        1
    );
    assert_eq!(paths, ["/robots.txt", "/"]);
    let failures = "<script>throw new Error('sensitive')</script>".repeat(65);
    let (r, _) = read_with_limit(&failures, true, 0, false, Some(96)).await;
    assert_eq!(r.pages[0].error, Some("javascript"));
    assert_eq!(r.pages[0].script_issues.as_ref().unwrap().exceptions, 64);
}

#[tokio::test]
async fn invalid_limits_are_rejected_before_requesting_robots() {
    for (enabled, limit) in [(true, 0), (true, 257), (false, 3)] {
        let result = crawl_with(
            "https://example.invalid/",
            NetworkPolicy::new(false),
            CrawlOptions::default(),
            CrawlSettings {
                javascript: enabled.then(ScriptOptions::default),
                max_scripts: Some(limit),
                ..Default::default()
            },
        )
        .await;
        assert!(
            matches!(result, Err(BrowserError::Document(_))),
            "{result:?}"
        );
    }
}
