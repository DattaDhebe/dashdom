use super::*;

fn scoped() -> CrawlSettings {
    CrawlSettings {
        path_prefix: Some("/docs/".into()),
        ..Default::default()
    }
}

#[tokio::test]
async fn prefix_filters_documents_relations_maps_and_redirects_before_requests() {
    let site = Site::start("User-agent: *\nDisallow: /docs/private\nSitemap: $SITE/index.xml\nSitemap: $SITE/docs/map-jump\nSitemap: $SITE/docs/map").await;
    let report = crawl_with(
        &format!("{}/docs/start", site.origin),
        NetworkPolicy::new(true),
        options(),
        CrawlSettings {
            pagination: true,
            canonical: true,
            sitemaps: true,
            ..scoped()
        },
    )
    .await
    .unwrap();
    assert_eq!(
        site.take(),
        [
            "/robots.txt",
            "/docs/start",
            "/docs/map-jump",
            "/docs/map",
            "/docs/start?chapter=2",
            "/docs/jump",
            "/docs",
        ]
    );
    assert_eq!(report.skipped_by_prefix, Some(7));
    assert_eq!(report.blocked, 1);
    assert_eq!(report.sitemaps.unwrap().pages_queued, 1);
    assert!(!report.truncated);
}

#[tokio::test]
async fn prefix_checks_scripts_and_each_redirect_without_spending_extra_requests() {
    let site = Site::start("").await;
    let report = crawl_with(
        &format!("{}/docs/scripts", site.origin),
        NetworkPolicy::new(true),
        options(),
        CrawlSettings {
            javascript: Some(ScriptOptions {
                max_subrequests: 1,
                idle_ms: 1,
                wait_for: None,
            }),
            recover_scripts: true,
            ..scoped()
        },
    )
    .await
    .unwrap();
    assert_eq!(
        site.take(),
        ["/robots.txt", "/docs/scripts", "/docs/script.js"]
    );
    assert_eq!(report.skipped_by_prefix, Some(2));
    let js = report.javascript.unwrap();
    assert_eq!(
        (js.subrequests, js.blocked_by_robots, js.over_budget),
        (1, 0, 0)
    );
}

#[tokio::test]
async fn checkpoint_and_incremental_manifest_bind_the_canonical_prefix() {
    use std::fs;
    let site = Site::start("User-agent: *\nDisallow: /docs/private").await;
    let seed = format!("{}/docs/start", site.origin);
    let policy = NetworkPolicy::new(true);
    let root = std::env::temp_dir().join(format!(
        "dashdom-prefix-{}-{}",
        std::process::id(),
        site.origin.rsplit(':').next().unwrap()
    ));
    fs::create_dir(&root).unwrap();
    let first = CrawlSettings {
        checkpoint: Some(root.join("first")),
        export: Some(ExportFormat::Jsonl),
        fingerprints: true,
        ..scoped()
    };
    let report = crawl_with(
        &seed,
        policy.clone(),
        CrawlOptions {
            max_pages: 1,
            ..options()
        },
        first.clone(),
    )
    .await
    .unwrap();
    let progress = report.progress.unwrap();
    assert_eq!((progress.pending, progress.skipped_queries), (1, 1));
    let path = root.join("first").join(progress.last_checkpoint.unwrap());
    let resume = CrawlSettings {
        path_prefix: Some("/%64ocs".into()),
        resume: Some(path.clone()),
        checkpoint: Some(root.join("continued")),
        ..first
    };
    for path_prefix in [None, Some("/".into())] {
        let changed = CrawlSettings {
            path_prefix,
            ..resume.clone()
        };
        assert!(crawl_with(&seed, policy.clone(), options(), changed)
            .await
            .is_err());
    }
    let saved = fs::read_to_string(&path).unwrap();
    assert!(!saved.contains("chapter"));
    fs::write(&path, saved.replace("/docs/jump", "/outside")).unwrap();
    assert!(crawl_with(&seed, policy.clone(), options(), resume.clone())
        .await
        .is_err());
    fs::write(&path, saved).unwrap();
    assert_eq!(site.take(), ["/robots.txt", "/docs/start"]);
    crawl_with(&seed, policy.clone(), options(), resume)
        .await
        .unwrap();
    assert_eq!(site.take(), ["/robots.txt", "/docs/jump"]);
    let manifest = root.join("continued/fingerprints.json");
    assert!(manifest.is_file());
    let compare = CrawlSettings {
        incremental: Some(manifest),
        checkpoint: Some(root.join("compare")),
        export: Some(ExportFormat::Jsonl),
        ..Default::default()
    };
    assert!(crawl_with(&seed, policy, options(), compare).await.is_err());
    assert!(site.take().is_empty());
    fs::remove_dir_all(root).unwrap();
}
