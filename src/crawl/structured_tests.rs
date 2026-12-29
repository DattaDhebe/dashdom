//! Real anonymous loopback crawl, including live DOM and export checkpoints.
use super::*;
use std::fs;

pub(super) fn reply(path: &str) -> String {
    let (mime, body) = match path {
        "/structured/start" => (
            "text/html",
            r#"
            <script type="application/ld+json">{
                "@context":"https://schema.org","@type":"Article","headline":"Local",
                "url":"$SITE/ignored?token=private-data","password":"private-data"
            }</script>
            <script id="data" type="application/json">{"items":[1,2]}</script>
            <script type="application/json" src="/ignore.json"></script>
            <article><p id="current">First</p></article>
            <script>
                document.getElementById("data").textContent = '{"items":[4]}';
                document.getElementById("current").textContent = "Later";
            </script>
            <table><tr><th>Stop<tr><td>A</table>
            <a href="/structured/json">Next</a>
            <a href="/structured/error">Missing</a>"#,
        ),
        "/structured/json" => (
            "application/json; charset=utf-8",
            r#"{"values":[7,5],"token":"private-data","url":"$SITE/ignored","label":"<img src=x> ![image](track)"}"#,
        ),
        "/structured/ld" => (
            "application/ld+json",
            r#"{"@context":"$OTHER/context","@type":"Person"}"#,
        ),
        _ => return "404 Not Found\r\n\r\n".to_owned(),
    };
    format!("200 OK\r\nContent-Type: {mime}\r\n\r\n{body}")
}

fn on() -> CrawlSettings {
    CrawlSettings {
        structured: Some(StructuredOptions::default()),
        ..Default::default()
    }
}

async fn run(
    site: &Site,
    path: &str,
    opts: CrawlOptions,
    settings: CrawlSettings,
) -> Result<CrawlReport, BrowserError> {
    crawl_with(
        &format!("{}/structured/{path}", site.origin),
        NetworkPolicy::new(true),
        opts,
        settings,
    )
    .await
}

#[tokio::test]
async fn extraction_is_opt_in_and_metadata_does_not_discover_or_execute() {
    let site = Site::start("Sitemap: $SITE/urls.xml").await;
    let standard = run(&site, "start", options(), CrawlSettings::default())
        .await
        .unwrap();
    assert_eq!(standard.pages[1].error, Some("not_html"));
    assert!(serde_json::to_value(&standard.pages[0])
        .unwrap()
        .get("structured")
        .is_none());
    let requests = site.take();
    assert_eq!(
        requests,
        [
            "/robots.txt",
            "/structured/start",
            "/structured/json",
            "/structured/error"
        ]
    );
    let report = run(&site, "start", options(), on()).await.unwrap();
    assert_eq!(site.take(), requests);
    assert_eq!(
        report.pages[0].structured.as_ref().unwrap().data[1].value["items"][0],
        1
    );
    assert_eq!(report.pages[1].error, None);
    let json = report.pages[1].structured.as_ref().unwrap();
    assert_eq!(json.data[0].value["values"], serde_json::json!([7, 5]));
    assert!(json.article.is_none());
    assert!(!serde_json::to_string(&report)
        .unwrap()
        .contains("private-data"));
    let live = CrawlSettings {
        javascript: Some(ScriptOptions {
            idle_ms: 1,
            max_subrequests: 0,
            wait_for: None,
        }),
        ..on()
    };
    let report = run(&site, "start", options(), live.clone()).await.unwrap();
    let first = report.pages[0].structured.as_ref().unwrap();
    assert_eq!(first.data[1].value["items"][0], 4);
    assert_eq!(first.article.as_ref().unwrap().blocks[0].text, "Later");
    assert_eq!(report.javascript.unwrap().subrequests, 0);
    assert_eq!(site.take(), requests);
    let ld = run(
        &site,
        "ld",
        options(),
        CrawlSettings {
            sitemaps: true,
            ..live
        },
    )
    .await
    .unwrap();
    let page = ld.pages[0].structured.as_ref().unwrap();
    assert_eq!(page.data[0].format, DataFormat::JsonLd);
    assert!(page.schema_org.is_empty());
    assert_eq!(site.take(), ["/robots.txt", "/structured/ld"]);
}

#[tokio::test]
async fn schema_is_checked_before_network_resume_and_after_redaction_in_every_export() {
    let site = Site::start("").await;
    let root = std::env::temp_dir().join(format!(
        "dashdom-structured-{}-{}",
        std::process::id(),
        site.origin.rsplit(':').next().unwrap()
    ));
    fs::create_dir(&root).unwrap();
    let schema = root.join("local-rules.json");
    for bad in [r#"{"$ref":"private-data"}"#.to_owned(), "x".repeat(8193)] {
        fs::write(&schema, bad).unwrap();
        let error = StructuredOptions::with_schema(&schema)
            .unwrap_err()
            .to_string();
        assert!(!error.contains("private-data") && !error.contains("local-rules"));
    }
    fs::write(
        &schema,
        r#"{"type":"object","required":["article","data"],"properties":{
        "data":{"type":"array","minItems":2,"items":{"type":"object","required":["value"]}}
    }}"#,
    )
    .unwrap();
    let mode = StructuredOptions::with_schema(&schema).unwrap();
    fs::write(&schema, r#"{"type":"object","required":["changed"]}"#).unwrap();
    let changed = StructuredOptions::with_schema(&schema).unwrap();
    for format in [
        ExportFormat::Jsonl,
        ExportFormat::Csv,
        ExportFormat::Markdown,
    ] {
        let first = root.join(format!("first-{}", format.extension()));
        let continued = root.join(format!("second-{}", format.extension()));
        let settings = CrawlSettings {
            structured: Some(mode.clone()),
            checkpoint: Some(first.clone()),
            export: Some(format),
            ..Default::default()
        };
        let report = run(
            &site,
            "start",
            CrawlOptions {
                max_pages: 1,
                ..options()
            },
            settings.clone(),
        )
        .await
        .unwrap();
        assert_eq!(
            report.pages[0].structured.as_ref().unwrap().schema_valid,
            Some(true)
        );
        let checkpoint = first.join(report.progress.unwrap().last_checkpoint.unwrap());
        let queue = fs::read_to_string(&checkpoint).unwrap();
        assert!(
            !queue.contains("local-rules")
                && !queue.contains("minItems")
                && !queue.contains("private-data")
        );
        let resume = CrawlSettings {
            resume: Some(checkpoint),
            checkpoint: Some(continued.clone()),
            ..settings
        };
        for structured in [
            None,
            Some(StructuredOptions::default()),
            Some(changed.clone()),
        ] {
            assert!(run(
                &site,
                "start",
                options(),
                CrawlSettings {
                    structured,
                    ..resume.clone()
                }
            )
            .await
            .is_err());
            assert!(!continued.exists());
        }
        assert_eq!(site.take(), ["/robots.txt", "/structured/start"]);
        let next = run(&site, "start", options(), resume).await.unwrap();
        assert_eq!(
            next.pages[0].structured.as_ref().unwrap().schema_valid,
            Some(false)
        );
        assert_eq!(
            site.take(),
            ["/robots.txt", "/structured/json", "/structured/error"]
        );
        let filename = format!("pages.{}", format.extension());
        let text = fs::read_to_string(continued.join(&filename)).unwrap();
        assert!(text.starts_with(&fs::read_to_string(first.join(&filename)).unwrap()));
        assert!(!text.contains("private-data"));
        match format {
            ExportFormat::Csv => {
                assert!(text.starts_with("url,depth,attempt,status,title,text,overview,texts,control,script_issues,structured,error\r\n"));
                assert!(text.contains("\"\"schema_valid\"\":false"));
                assert!(text.ends_with(",,,,,,\"http_status\"\r\n"));
            }
            ExportFormat::Markdown => {
                assert!(
                    text.contains("### Structured data") && text.contains("**Schema** Invalid")
                );
                assert!(text.contains("**Article** First") && text.contains("**Columns** Stop"));
                assert!(!text.contains("<img") && !text.contains("![image]"));
            }
            ExportFormat::Jsonl => {
                let records: Vec<serde_json::Value> = text
                    .lines()
                    .map(|line| serde_json::from_str(line).unwrap())
                    .collect();
                assert_eq!(records.len(), 3);
                assert_eq!(
                    records[0]["structured"]["schema_org"][0]["headline"],
                    "Local"
                );
                assert_eq!(records[1]["structured"]["schema_valid"], false);
                assert!(records[2].get("structured").is_none());
            }
        }
    }
    fs::remove_dir_all(root).unwrap();
}
