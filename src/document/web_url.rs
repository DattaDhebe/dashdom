//! Pure URL parsing for the JS realm. No fetching or network permissions.
mod path;
mod record;
use super::{location_fields, Url, MAX_URL_BYTES};
use record::Record;
use serde_json::Value;
use url::quirks;

fn bounded(input: &str) -> Result<&str, String> {
    if input.len() > MAX_URL_BYTES {
        Err("URL too long".into())
    } else {
        Ok(input)
    }
}

pub(super) fn operation(op: &str, key: &str, value: &str) -> Result<Value, String> {
    let input = bounded(key)?;
    let record = match op {
        "parseURL" => {
            let base = if value.is_empty() {
                None
            } else {
                Some(Record::parse(bounded(value)?, None).map_err(|_| "invalid base URL")?)
            };
            Record::parse(input, base.as_ref())?
        }
        "setURL" => {
            // A single character can take six bytes when JSON-escaped.
            if value.len() > 6 * MAX_URL_BYTES + 32 {
                return Err("URL too long".into());
            }
            let (field, raw): (String, String) =
                serde_json::from_str(value).map_err(|_| "invalid URL update")?;
            let mut record = Record::parse(input, None)?;
            record.set(&field, bounded(&raw)?)?;
            record
        }
        _ => return Err("unknown URL operation".into()),
    };
    record.fields()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn file_paths_resolve_drive_roots_unc_hosts_and_empty_segments() {
        let base = "file://Server/E:/docs/chapter";
        for (input, expected) in [
            ("/next", "file://server/E:/next"),
            ("../../../index", "file://server/E:/index"),
            ("d|\n\\branch", "file://server/d:/branch"),
            ("file:/Z|/index", "file://server/Z:/index"),
            ("//localhost//etc", "file:////etc"),
            ("//other///one/%2E%2e/two", "file://other///two"),
            ("//c:/dir", "file:///c:/dir"),
            ("///a//b", "file:///a//b"),
            ("C|name", "file://server/E:/docs/C|name"),
        ] {
            let record = operation("parseURL", input, base).unwrap();
            assert_eq!(record["href"], expected, "{input}");
            assert_eq!(record["origin"], "null");
        }
        let uri = "file:////one/two?source#frag";
        let parsed = operation("parseURL", "", uri).unwrap();
        assert_eq!(parsed["href"], "file:////one/two?source");
        let changed = operation("setURL", uri, r#"["search","?new"]"#).unwrap();
        assert_eq!(changed["href"], "file:////one/two?new#frag");
        assert_eq!(changed["pathname"], "//one/two");
        assert!(operation("parseURL", "file://user@remote/", "").is_err());
        assert!(operation("parseURL", "file://server:8000/dir", "").is_err());
    }

    #[test]
    fn hierarchical_backslashes_and_drive_lookalikes_depend_on_the_scheme() {
        let parse = |input, base| operation("parseURL", input, base).unwrap()["href"].clone();
        assert_eq!(
            parse(r"///\\test.example/a/../b", "https://origin.example/"),
            "https://test.example/b"
        );
        assert_eq!(
            parse(r"\part", "custom://example/dir/a"),
            r"custom://example/dir/\part"
        );
        assert_eq!(
            parse(r"\\host", "custom://example/dir/a"),
            r"custom://example/dir/\\host"
        );
        assert_eq!(parse("..", "custom://example/C:/"), "custom://example/");
        assert_eq!(parse("..", "https://example/C:/"), "https://example/");
    }

    #[test]
    fn script_ascii_domains_preserve_authority_and_do_not_relax_fetch_parsing() {
        let raw = "https://u:p@docs.XN--:8443/base";
        let parsed = operation("parseURL", "child", raw).unwrap();
        assert_eq!(parsed["href"], "https://u:p@docs.xn--:8443/child");
        assert_eq!(parsed["origin"], "https://docs.xn--:8443");
        assert_eq!(parsed["hostname"], "docs.xn--");
        assert_eq!(parsed["host"], "docs.xn--:8443");
        assert_eq!(
            operation("setURL", raw, r#"["hostname","other.example"]"#).unwrap()["hostname"],
            "other.example"
        );
        assert_eq!(
            operation("parseURL", "http://%78n--/", "").unwrap()["hostname"],
            "xn--"
        );
        for input in [
            "https://xn--%2fhost",
            "https://xn--%23",
            "http://xn--%00",
            "https://xn--%40something",
            "https://xn--.7/",
            "https://xn--:99999/",
        ] {
            assert!(operation("parseURL", input, "").is_err(), "{input}");
        }
        assert!(crate::security::NetworkPolicy::new(false)
            .parse_url("https://xn--/")
            .is_err());
    }

    #[test]
    fn hostless_paths_stay_unambiguous_when_adding_or_removing_empty_segments() {
        let parsed = operation("parseURL", "a/..//part", "app:/root").unwrap();
        assert_eq!(parsed["href"], "app:/.//part");
        assert_eq!(parsed["pathname"], "//part");
        assert_eq!(parsed["host"], "");
        let shortened = operation("parseURL", "../leaf", "app:/.//part").unwrap();
        assert_eq!(shortened["href"], "app:/leaf");
    }

    #[test]
    fn opaque_paths_keep_internal_spaces_and_encode_the_last_one() {
        for tail in ["?q", "#anchor", "?"] {
            let value = format!("example:two words  \t{tail}");
            let parsed = operation("parseURL", &value, "").unwrap();
            assert_eq!(parsed["href"], format!("example:two words %20{tail}"));
            assert_eq!(parsed["pathname"], "two words %20");
        }
    }

    #[test]
    fn relative_urls_use_the_explicit_base_and_preserve_encoded_components() {
        let url = operation(
            "parseURL",
            "../stop a?q=a+b#次",
            "https://Example.org:443/a/b/",
        )
        .unwrap();
        assert_eq!(
            url["href"],
            "https://example.org/a/stop%20a?q=a+b#%E6%AC%A1"
        );
        assert_eq!(url["origin"], "https://example.org");
        assert_eq!(url["search"], "?q=a+b");
        assert!(operation("parseURL", "next", "").is_err());
        assert!(operation("parseURL", "https://example.org", "bad").is_err());
        assert_eq!(
            operation("parseURL", "mailto:a@example.org", "").unwrap()["origin"],
            "null"
        );
    }

    #[test]
    fn setters_follow_url_rules_without_affecting_the_document() {
        let update = |url: &str, field: &str, text: &str| {
            operation("setURL", url, &json!([field, text]).to_string())
        };
        let initial = "https://example.org/a?x#old";
        assert_eq!(update(initial, "port", "99999").unwrap()["href"], initial);
        assert_eq!(
            update(initial, "host", "[::1]:8080").unwrap()["host"],
            "[::1]:8080"
        );
        assert_eq!(
            update(initial, "pathname", "new?path").unwrap()["pathname"],
            "/new%3Fpath"
        );
        assert_eq!(
            update(initial, "search", "").unwrap()["href"],
            "https://example.org/a#old"
        );
        assert_eq!(
            update(initial, "username", "a b").unwrap()["username"],
            "a%20b"
        );
        assert!(update(initial, "href", "relative").is_err());
        assert!(update(initial, "origin", "https://invalid.test").is_err());
    }

    #[test]
    fn raw_encoded_and_updated_url_lengths_are_bounded() {
        let huge = "x".repeat(MAX_URL_BYTES + 1);
        let encoded = "é".repeat(MAX_URL_BYTES / 4);
        assert!(operation("parseURL", &huge, "").is_err());
        assert!(operation("parseURL", "/", &huge).is_err());
        assert!(operation("parseURL", &encoded, "https://example.org").is_err());
        let value = json!(["hash", encoded]).to_string();
        assert!(operation("setURL", "https://example.org", &value).is_err());
    }
}
