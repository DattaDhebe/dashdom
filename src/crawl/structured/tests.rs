use super::*;
use serde_json::json;

fn html(body: &str) -> StructuredPage {
    let dom = Dom::new(
        Url::parse("https://example.org/?token=hidden").unwrap(),
        200,
        body,
        1,
    )
    .unwrap();
    StructuredOptions::default().html(&dom)
}

#[test]
fn fingerprints_ignore_source_locations_but_keep_link_targets_and_json_fields() {
    use crate::crawl::fingerprints::projection;
    let mut data = html(
        r#"<article><p>News <a href="/story">Link</a></p></article>
        <table><tr><th>Price</th></tr><tr><td>20</td></tr></table>
        <script type="application/json">{"revision":1,"url":"https://example.org/item"}</script>"#,
    );
    let digest = |page: &StructuredPage| projection(Some("document"), page).unwrap().unwrap();
    let original = digest(&data);
    let article = data.article.as_mut().unwrap();
    article.revision += 1;
    article.url = "https://example.org/elsewhere".into();
    data.tables[0].revision += 1;
    data.tables[0].url = "https://example.org/elsewhere".into();
    assert_eq!(original, digest(&data));
    data.data[0].value["revision"] = json!(2);
    let changed = digest(&data);
    assert_ne!(original, changed);
    data.article.as_mut().unwrap().blocks[0].links[0]
        .href
        .push_str("/2");
    assert_ne!(changed, digest(&data));
    data.truncated = true;
    assert!(projection(None, &data).unwrap().is_none());
}

#[test]
fn inexact_numbers_never_merge_distinct_structured_records() {
    let options = StructuredOptions::default();
    for token in [
        "18446744073709551616",
        "18446744073709551617",
        "-9223372036854775809",
        "12.300000000000000001",
        "12.300000000000000002",
        "1e-500",
    ] {
        for text in [token.to_owned(), format!(r#"{{"items":[1,{token}]}}"#)] {
            let page = options.document(DataFormat::Json, text.as_bytes());
            assert!(page.truncated, "{text}");
            assert!(page.data.is_empty());
            assert!(crate::crawl::fingerprints::projection(None, &page)
                .unwrap()
                .is_none());
        }
    }
    let page = html(
        r#"<script type="application/ld+json">{"@type":"https://schema.org/Product","price":12.300000000000000001}</script>
        <script type="application/json">{"name":"\"18446744073709551617","ok":true}</script>"#,
    );
    assert!(page.truncated);
    assert!(page.schema_org.is_empty());
    assert_eq!(page.data.len(), 1);
    assert_eq!(page.data[0].value["ok"], true);
}

#[test]
fn exact_integers_and_equivalent_decimal_notations_are_retained() {
    let text = br#"[18446744073709551615,-9223372036854775808,12.300,1.23e1,0.0000123E+6,-0,0e-9]"#;
    let page = StructuredOptions::default().document(DataFormat::Json, text);
    assert!(!page.truncated);
    let values = page.data[0].value.as_array().unwrap();
    assert_eq!(values[0].as_u64(), Some(u64::MAX));
    assert_eq!(values[1].as_i64(), Some(i64::MIN));
    for n in &values[2..5] {
        assert_eq!(n.as_f64(), Some(12.3));
    }
    assert_eq!(values[5].as_f64(), Some(0.0));
    assert_eq!(values[6].as_f64(), Some(0.0));
}

#[test]
fn malformed_json_bytes_are_never_fingerprinted_as_replacement_text() {
    let options = StructuredOptions::default();
    let malformed = options.document(DataFormat::Json, b"{\"name\":\"\xff\"}");
    assert_eq!(malformed.invalid_json, 1);
    assert!(malformed.data.is_empty());
    assert!(crate::crawl::fingerprints::projection(None, &malformed)
        .unwrap()
        .is_none());
    let valid = options.document(DataFormat::Json, b"{\"name\":\"\xef\xbf\xbd\"}");
    assert_eq!(valid.invalid_json, 0);
    assert_eq!(valid.data.len(), 1);
    assert!(crate::crawl::fingerprints::projection(None, &valid)
        .unwrap()
        .is_some());
}

#[test]
fn connected_data_blocks_keep_order_and_index_explicit_vocabularies() {
    let page = html(
        r#"
        <template><script type="application/json">"hidden"</script></template>
        <script type="application/json" src="/ignore">"hidden"</script>
        <script type="Application/JSON; charset=UTF-8">[3,2,1]</script>
        <script type="application/ld+json">{"@context":"https://schema.org","@graph":[
            {"@type":["Article","NewsArticle"],"headline":"News"},
            {"@context":"https://other.example/", "@type":"Person"},
            {"@type":"Product","name":"Train","offers":{"price":36}}
        ]}</script>
        <script type="application/ld+json">[{"@type":"http://schema.org/Place"},{"@type":"Park"}]</script>
        <script type="application/json">"x\"[{{{{"</script>
        <script type="application/json">not JSON</script>
        <script>throw new Error("hidden")</script>"#,
    );
    assert_eq!(page.data.len(), 4);
    assert_eq!(page.data[0].value, json!([3, 2, 1]));
    assert_eq!(page.data[1].value["@graph"][2]["offers"]["price"], 36);
    assert_eq!(page.data[3].value, "x\"[{{{{");
    assert_eq!(page.invalid_json, 1);
    assert!(!page.truncated);
    assert_eq!(page.schema_org.len(), 3);
    assert_eq!(page.schema_org[0].data_index, 1);
    assert_eq!(page.schema_org[0].types, ["Article", "NewsArticle"]);
    assert_eq!(page.schema_org[0].headline.as_deref(), Some("News"));
    assert_eq!(page.schema_org[1].name.as_deref(), Some("Train"));
    assert_eq!(page.schema_org[2].types, ["Place"]);
    assert!(!serde_json::to_string(&page).unwrap().contains("hidden"));
}

#[test]
fn data_redaction_applies_to_nested_objects_urls_and_metadata() {
    let page = html(
        r#"<script type="application/ld+json">{
        "@context":{"@vocab":"http://schema.org/"},
        "@type":"Thing",
        "password":"hidden",
        "child":[{"apiKey":"hidden","SessionId":"hidden","access_token":"hidden",
            "url":"https://u:hidden@example.org/?token=hidden&v=7#code=hidden",
            "other":"//u:hidden@example.org/?auth=hidden",
            "relative":"/path?sig=hidden", "otherUrl":"?sessionId=hidden",
            "title":"Still here?",
            "phone":"1234","zip":"02139"}]
        }</script>
        <article><p><a href="/x?token=hidden">First</a></p><input value="hidden"></article>
        <table><tr><th>Stop<tr><td>North<input value="hidden"></table>
        <table><tr><td>South</table>"#,
    );
    assert!(!serde_json::to_string(&page).unwrap().contains("hidden"));
    let node = &page.data[0].value["child"][0];
    assert!(node["url"].as_str().unwrap().contains("v=7"));
    assert!(node.get("apiKey").is_none());
    assert_eq!(node["zip"], "02139");
    assert_eq!(node["title"], "Still here?");
    assert_eq!(page.schema_org[0].types, ["Thing"]);
    assert_eq!(page.article.unwrap().blocks[0].text, "First");
    assert_eq!(page.tables[0].rows[0][0], "North");
    assert_eq!(page.tables[1].rows[0][0], "South");
}

#[test]
fn limits_do_not_publish_partial_blocks_or_mask_clipped_tables() {
    let read = |s: &str| StructuredOptions::default().document(DataFormat::Json, s.as_bytes());
    for s in [
        format!(
            "{}1{}",
            "[".repeat(MAX_DEPTH + 1),
            "]".repeat(MAX_DEPTH + 1)
        ),
        format!("[{}0]", "0,".repeat(MAX_VALUES)),
        format!("\"{}\"", "x".repeat(2049)),
        format!("{}0", " ".repeat(MAX_SOURCE)),
        format!("{{\"{}\":2}}", "x".repeat(129)),
    ] {
        let page = read(&s);
        assert!(page.truncated && page.data.is_empty());
    }
    assert_eq!(read("broken").invalid_json, 1);
    let page = html(&"<script type=application/json>1</script>".repeat(MAX_BLOCKS + 1));
    assert!(page.truncated);
    assert_eq!(page.data.len(), MAX_BLOCKS);
    let page = html(&format!("<table>{}</table>", "<tr><td>ok".repeat(7)));
    assert_eq!(page.tables[0].rows.len(), 6);
    assert!(page.truncated);
    let page = html(&"<table><tr><td>X</table>".repeat(MAX_TABLES + 1));
    assert_eq!(page.tables.len(), MAX_TABLES);
    assert!(page.truncated);
}

#[test]
fn rules_are_local_typed_and_bounded() {
    let rule = schema::Rule::parse(
        br#"{"type":"object","required":["a"],"properties":{
        "a":{"type":"array","minItems":1,"maxItems":2,"items":{"type":"integer"}}
    }}"#,
    )
    .unwrap();
    assert!(rule.matches(&json!({"a":[1,2.0]})));
    for value in [
        json!({}),
        json!({"a":[]}),
        json!({"a":[3.25]}),
        json!({"a":[1,2,3]}),
    ] {
        assert!(!rule.matches(&value));
    }
    for s in [
        r#"{"type":"array"}"#,
        r#"{"type":"object","$ref":"https://example.org"}"#,
        r#"{"type":"object","required":["x","x"]}"#,
        r#"{"type":"object","properties":{"a":{"type":"array","items":null}}}"#,
        r#"{"type":"object","properties":{"a":{"type":"array","minItems":4,"maxItems":3}}}"#,
        r#"{"type":"object","properties":{"a":{"type":"string","pattern":".*"}}}"#,
        r#"{"type":"object","properties":{"a":{"type":"invalid"}}}"#,
        r#"{"type":"object","properties":{"a":{"type":"string"},"a":{"type":"integer"}}}"#,
    ] {
        assert!(schema::Rule::parse(s.as_bytes()).is_none(), "accepted {s}");
    }
    let many = (0..64)
        .map(|i| format!(r#""p{i}":{{"type":"boolean"}}"#))
        .collect::<Vec<_>>()
        .join(",");
    let large = format!(r#"{{"type":"object","properties":{{{many}}}}}"#);
    assert!(schema::Rule::parse(large.as_bytes()).is_none());
}
