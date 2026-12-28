//! Pure URL parsing for the JS realm. No fetching or network permissions.
use super::{location_fields, Url, MAX_URL_BYTES};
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
    let url = match op {
        "parseURL" if value.is_empty() => Url::parse(input).map_err(|_| "invalid URL")?,
        "parseURL" => Url::parse(bounded(value)?)
            .map_err(|_| "invalid base URL")?
            .join(input)
            .map_err(|_| "invalid URL")?,
        "setURL" => {
            // A single character can take six bytes when JSON-escaped.
            if value.len() > 6 * MAX_URL_BYTES + 32 {
                return Err("URL too long".into());
            }
            let (field, raw): (String, String) =
                serde_json::from_str(value).map_err(|_| "invalid URL update")?;
            let mut url = Url::parse(input).map_err(|_| "invalid URL")?;
            let text = bounded(&raw)?;
            // Unlike href, invalid individual component assignments are ignored.
            match field.as_str() {
                "href" => quirks::set_href(&mut url, text).map_err(|_| "invalid URL")?,
                "pathname" => quirks::set_pathname(&mut url, text),
                "search" => quirks::set_search(&mut url, text),
                "hash" => quirks::set_hash(&mut url, text),
                "protocol" => quirks::set_protocol(&mut url, text).unwrap_or_default(),
                "username" => quirks::set_username(&mut url, text).unwrap_or_default(),
                "password" => quirks::set_password(&mut url, text).unwrap_or_default(),
                "host" => quirks::set_host(&mut url, text).unwrap_or_default(),
                "hostname" => quirks::set_hostname(&mut url, text).unwrap_or_default(),
                "port" => quirks::set_port(&mut url, text).unwrap_or_default(),
                _ => return Err("unknown URL property".into()),
            }
            url
        }
        _ => return Err("unknown URL operation".into()),
    };
    // The URL Standard encodes just the last opaque-path space before a
    // query or fragment. Do this after the parser removes ASCII tabs/newlines.
    // A literal space elsewhere in the opaque path remains literal.
    let url = if url.cannot_be_a_base()
        && url.path().ends_with(' ')
        && (url.query().is_some() || url.fragment().is_some())
    {
        let mut serialized = url.as_str().to_owned();
        let end = url[..url::Position::AfterPath].len();
        serialized.replace_range(end - 1..end, "%20");
        Url::parse(&serialized).map_err(|_| "invalid URL")?
    } else {
        url
    };
    bounded(url.as_str())?;
    let mut fields = location_fields(&url);
    fields["username"] = quirks::username(&url).into();
    fields["password"] = quirks::password(&url).into();
    Ok(fields)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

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
