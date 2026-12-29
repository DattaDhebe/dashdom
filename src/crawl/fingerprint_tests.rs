use super::*;
use std::fs;

fn digest(html: &str) -> String {
    let dom = Dom::new(Url::parse("https://example.org/").unwrap(), 200, html, 0).unwrap();
    fingerprints::content(&dom, &dom.snapshot().title)
}

#[test]
fn fingerprint_normalizes_full_text_and_excludes_markup_and_form_values() {
    assert_eq!(
        digest("<title>Title</title><p>One <em>two</em></p>"),
        digest("<title>Title</title>One\n\t two<textarea>private</textarea><input value=secret><span hidden>x</span><style>p</style><script>x</script>")
    );
    assert_ne!(
        digest("<title>One</title>two"),
        digest("<title>On</title>etwo")
    );
    let prefix = "本".repeat(6000);
    assert_ne!(digest(&format!("{prefix}A")), digest(&format!("{prefix}B")));
}

#[tokio::test]
async fn fingerprints_use_the_ready_script_revision_and_skip_failed_attempts() {
    let site = Site::new("404 Not Found\n\n").await;
    let root = site.checkpoint_dir();
    fs::create_dir(&root).unwrap();
    let run = |path: &str, script| {
        let settings = CrawlSettings {
            export: Some(ExportFormat::Jsonl),
            checkpoint: Some(root.join(path)),
            fingerprints: true,
            javascript: script,
            retries: 1,
            ..Default::default()
        };
        let url = format!("{}/{path}", site.origin);
        async move {
            crawl_with(&url, NetworkPolicy::new(true), options(), settings)
                .await
                .unwrap()
        }
    };
    let live = run(
        "scripted-delta",
        Some(ScriptOptions {
            idle_ms: 10,
            ..Default::default()
        }),
    )
    .await;
    assert_eq!(
        live.pages[0].fingerprint.as_ref().unwrap().sha256,
        digest("Ready")
    );
    let retry = run("recover", None).await;
    assert!(retry.retry_failures[0].fingerprint.is_none());
    assert_eq!(retry.fingerprints.unwrap().new, 1);
    fs::remove_dir_all(root).unwrap();
}

#[tokio::test]
async fn incremental_exports_follow_unchanged_links_and_restore_duplicate_order() {
    let site = Site::new("404 Not Found\n\n").await;
    let root = site.checkpoint_dir();
    fs::create_dir(&root).unwrap();
    let policy = NetworkPolicy::new(true);
    let seed = format!("{}/delta", site.origin);
    let original = root.join("base");
    let previous = original.join("fingerprints.json");
    let baseline = CrawlSettings {
        fingerprints: true,
        checkpoint: Some(original),
        export: Some(ExportFormat::Jsonl),
        ..Default::default()
    };
    let first = crawl_with(&seed, policy.clone(), options(), baseline)
        .await
        .unwrap();
    assert_eq!(first.fingerprints.unwrap().new, 2);
    assert!(first.pages[2].fingerprint.is_none());
    let initial = fs::read_to_string(&previous).unwrap();
    assert!(
        !initial.contains("private")
            && !initial.contains("Old text")
            && !initial.contains(&site.origin)
    );
    for format in [
        ExportFormat::Jsonl,
        ExportFormat::Csv,
        ExportFormat::Markdown,
    ] {
        let folder = root.join(format.extension());
        fs::create_dir(&folder).unwrap();
        let config = |name: &str| CrawlSettings {
            checkpoint: Some(folder.join(name)),
            export: Some(format),
            incremental: Some(previous.clone()),
            changed_only: true,
            ..Default::default()
        };
        let partial = crawl_with(
            &seed,
            policy.clone(),
            CrawlOptions {
                max_pages: 2,
                ..options()
            },
            config("prefix"),
        )
        .await
        .unwrap();
        let ids = partial.fingerprints.unwrap();
        assert_eq!((ids.omitted, ids.changed, ids.manifest), (1, 1, None));
        assert!(!folder.join("prefix/fingerprints.json").exists());
        let state = folder
            .join("prefix")
            .join(partial.progress.unwrap().last_checkpoint.unwrap());
        let saved = fs::read_to_string(&state).unwrap();
        let value: serde_json::Value = serde_json::from_str(&saved).unwrap();
        assert_eq!(value["version"], 4);
        assert_eq!(value["export"]["records"], 1);
        assert!(!saved.contains("private") && !saved.contains("New text"));
        let resume = CrawlSettings {
            resume: Some(state),
            ..config("continued")
        };
        let before = site.requests.lock().unwrap().len();
        let mut damaged = value.clone();
        damaged["export"]["fingerprints"]["state"]["current"]["pages"][1]["sha256"] =
            "0".repeat(64).into();
        let damaged_path = folder.join("prefix/damaged.json");
        fs::write(&damaged_path, serde_json::to_vec(&damaged).unwrap()).unwrap();
        for invalid in [
            CrawlSettings {
                resume: Some(damaged_path),
                ..resume.clone()
            },
            CrawlSettings {
                changed_only: false,
                ..resume.clone()
            },
            CrawlSettings {
                language: Some("fr".into()),
                ..resume.clone()
            },
            CrawlSettings {
                incremental: None,
                changed_only: false,
                ..resume.clone()
            },
        ] {
            assert!(crawl_with(&seed, policy.clone(), options(), invalid)
                .await
                .is_err());
        }
        fs::write(&previous, format!("{initial}\n")).unwrap();
        assert!(crawl_with(&seed, policy.clone(), options(), resume.clone())
            .await
            .is_err());
        fs::write(&previous, &initial).unwrap();
        assert_eq!(site.requests.lock().unwrap().len(), before);
        assert!(!folder.join("continued").exists());
        let continued = crawl_with(&seed, policy.clone(), options(), resume)
            .await
            .unwrap();
        assert_eq!(continued.pages.len(), 2);
        let ids = continued.fingerprints.unwrap();
        assert_eq!(
            (
                ids.new,
                ids.changed,
                ids.unchanged,
                ids.duplicates,
                ids.omitted
            ),
            (1, 1, 1, 1, 1)
        );
        assert_eq!(ids.manifest, Some("fingerprints.json"));
        let duplicate = continued.pages[1].fingerprint.as_ref().unwrap();
        assert_eq!(duplicate.change, Change::New);
        assert_eq!(
            duplicate.duplicate_of.as_ref().unwrap(),
            &partial.pages[1].url
        );
        let complete = crawl_with(&seed, policy.clone(), options(), config("clean"))
            .await
            .unwrap();
        let labels: Vec<_> = complete
            .pages
            .iter()
            .map(|page| page.fingerprint.as_ref().map(|f| f.change))
            .collect();
        assert_eq!(
            labels,
            [
                Some(Change::Unchanged),
                Some(Change::Changed),
                None,
                Some(Change::New)
            ]
        );
        let file = format!("pages.{}", format.extension());
        let text = fs::read_to_string(folder.join("continued").join(&file)).unwrap();
        assert!(!text.contains("/delta") && text.contains("/gone") && text.contains("/copy"));
        assert!(text.contains(&duplicate.sha256) && text.contains("changed"));
        for name in [&file[..], "fingerprints.json"] {
            assert_eq!(
                fs::read(folder.join("clean").join(name)).unwrap(),
                fs::read(folder.join("continued").join(name)).unwrap()
            );
        }
    }
    fs::remove_dir_all(root).unwrap();
}

#[tokio::test]
async fn changed_only_can_resume_after_a_zero_byte_jsonl_prefix() {
    let site = Site::new("404 Not Found\n\n").await;
    let root = site.checkpoint_dir();
    let policy = NetworkPolicy::new(true);
    let seed = format!("{}/queue", site.origin);
    let settings = CrawlSettings {
        fingerprints: true,
        export: Some(ExportFormat::Jsonl),
        checkpoint: Some(root.clone()),
        ..Default::default()
    };
    crawl_with(&seed, policy.clone(), options(), settings.clone())
        .await
        .unwrap();
    let previous = root.join("fingerprints.json");
    let partial = CrawlSettings {
        incremental: Some(previous.clone()),
        changed_only: true,
        checkpoint: Some(root.join("partial")),
        ..settings
    };
    let first = crawl_with(
        &seed,
        policy.clone(),
        CrawlOptions {
            max_pages: 1,
            ..options()
        },
        partial.clone(),
    )
    .await
    .unwrap();
    assert_eq!(first.fingerprints.unwrap().omitted, 1);
    assert!(fs::read(root.join("partial/pages.jsonl"))
        .unwrap()
        .is_empty());
    let next = CrawlSettings {
        resume: Some(root.join("partial/batch-001.json")),
        checkpoint: Some(root.join("next")),
        ..partial
    };
    let result = crawl_with(&seed, policy, options(), next).await.unwrap();
    assert_eq!(result.fingerprints.unwrap().omitted, 2);
    assert!(fs::read(root.join("next/pages.jsonl")).unwrap().is_empty());
    assert_eq!(
        fs::read(root.join("next/fingerprints.json")).unwrap(),
        fs::read(previous).unwrap()
    );
    fs::remove_dir_all(root).unwrap();
}

#[tokio::test]
async fn fingerprints_reject_incomplete_or_incompatible_manifests_before_requests() {
    let site = Site::new("404 Not Found\n\n").await;
    let root = site.checkpoint_dir();
    let policy = NetworkPolicy::new(true);
    let seed = format!("{}/queue", site.origin);
    let settings = CrawlSettings {
        fingerprints: true,
        export: Some(ExportFormat::Jsonl),
        checkpoint: Some(root.clone()),
        ..Default::default()
    };
    crawl_with(&seed, policy.clone(), options(), settings.clone())
        .await
        .unwrap();
    let count = site.requests.lock().unwrap().len();
    let source = root.join("fingerprints.json");
    let original: serde_json::Value = serde_json::from_slice(&fs::read(source).unwrap()).unwrap();
    let invalid = root.join("bad.json");
    let next = CrawlSettings {
        checkpoint: Some(root.join("next")),
        incremental: Some(invalid.clone()),
        ..settings
    };
    let mut duplicate = original.clone();
    duplicate["pages"][1] = original["pages"][0].clone();
    let mut invalid_hash = original.clone();
    invalid_hash["pages"][0]["sha256"] = "broken".into();
    let mut excess = original.clone();
    excess["pages"] = serde_json::Value::Array(vec![original["pages"][0].clone(); MAX_PAGES + 1]);
    for data in [
        serde_json::to_vec(&duplicate).unwrap(),
        serde_json::to_vec(&invalid_hash).unwrap(),
        serde_json::to_vec(&excess).unwrap(),
        vec![b' '; 32769],
        b"{".to_vec(),
    ] {
        fs::write(&invalid, data).unwrap();
        assert!(crawl_with(&seed, policy.clone(), options(), next.clone())
            .await
            .is_err());
    }
    fs::write(invalid, serde_json::to_vec(&original).unwrap()).unwrap();
    assert!(crawl_with(&site.origin, policy, options(), next)
        .await
        .is_err());
    assert!(!root.join("next").exists());
    assert_eq!(site.requests.lock().unwrap().len(), count);
    fs::remove_dir_all(root).unwrap();
}
