//! Page-local import maps. Resolution produces a URL only. The module loader
//! still applies the document's network policy to every resolved URL.
use serde_json::{Map, Value};
use std::collections::BTreeMap;
use url::Url;

const MAX_JSON_BYTES: usize = 256 * 1024;
const MAX_ENTRIES: usize = 1024;
const MAX_URL_BYTES: usize = 16 * 1024;
const BLOCKED: &str = "module blocked by import map";

// A present key with no URL blocks resolution, including scope fallbacks.
type Specifiers = BTreeMap<String, Option<Url>>;

#[derive(Default)]
pub(super) struct ImportMap {
    imports: Specifiers,
    scopes: BTreeMap<String, Specifiers>,
    bytes: usize,
    entries: usize,
}

impl ImportMap {
    pub(super) fn merge(&mut self, document: &Url, json: &str) -> Result<(), String> {
        if json.len() > MAX_JSON_BYTES - self.bytes {
            return Err("import map size limit exceeded".into());
        }
        let root: Value = serde_json::from_str(json).map_err(|_| "invalid import map JSON")?;
        let root = root.as_object().ok_or("import map must be an object")?;
        let empty = Map::new();
        let section = |name: &str| match root.get(name) {
            Some(value) => value.as_object().ok_or("invalid import map section"),
            None => Ok(&empty),
        };
        let imports = section("imports")?;
        let scopes = section("scopes")?;
        if !section("integrity")?.is_empty() {
            return Err("import map integrity metadata is unsupported".into());
        }

        // Validate the whole map before changing any existing mappings. Count
        // duplicate declarations across tags and empty scopes toward the cap.
        let mut entries = self.entries + imports.len() + scopes.len();
        for value in scopes.values() {
            entries += value.as_object().ok_or("invalid import map scope")?.len();
        }
        if entries > MAX_ENTRIES {
            return Err("import map entry limit exceeded".into());
        }
        let imports = normalize(document, imports)?;
        let mut scoped = BTreeMap::new();
        for (scope, value) in scopes {
            let Ok(url) = document.join(scope) else {
                continue;
            };
            let rules = value.as_object().ok_or("invalid import map scope")?;
            scoped.insert(bounded(url)?.to_string(), normalize(document, rules)?);
        }

        extend(&mut self.imports, imports);
        for (scope, rules) in scoped {
            extend(self.scopes.entry(scope).or_default(), rules);
        }
        self.entries = entries;
        self.bytes += json.len();
        Ok(())
    }

    pub(super) fn resolve(&self, base: &Url, specifier: &str) -> Result<Url, String> {
        let url = url_like(base, specifier);
        let name = url.as_ref().map_or(specifier, Url::as_str);
        let allow_prefix = url.as_ref().is_none_or(|url| {
            matches!(
                url.scheme(),
                "ftp" | "file" | "http" | "https" | "ws" | "wss"
            )
        });
        // Matching prefixes are nested. Reverse lexical order puts the most
        // specific scope first and the longest matching key first inside it.
        let scopes = self.scopes.iter().rev().filter_map(|(scope, rules)| {
            (scope == base.as_str() || scope.ends_with('/') && base.as_str().starts_with(scope))
                .then_some(rules)
        });
        for rules in scopes.chain(std::iter::once(&self.imports)) {
            if let Some(target) = rules.get(name) {
                return target.clone().ok_or_else(|| BLOCKED.into());
            }
            if !allow_prefix {
                continue;
            }
            for (key, target) in rules.iter().rev() {
                if !key.ends_with('/') {
                    continue;
                }
                let Some(suffix) = name.strip_prefix(key) else {
                    continue;
                };
                let target = target.as_ref().ok_or(BLOCKED)?;
                let result = target.join(suffix).map_err(|_| BLOCKED)?;
                // Check after URL parsing so encoded dot segments, backslashes
                // and absolute suffixes cannot escape the package prefix.
                if !result.as_str().starts_with(target.as_str()) {
                    return Err(BLOCKED.into());
                }
                return bounded(result);
            }
        }
        bounded(url.ok_or("unsupported bare module specifier")?)
    }
}

fn bounded(url: Url) -> Result<Url, String> {
    if url.as_str().len() > MAX_URL_BYTES {
        Err("module URL size limit exceeded".into())
    } else {
        Ok(url)
    }
}

fn url_like(base: &Url, name: &str) -> Option<Url> {
    if name.starts_with('/') || name.starts_with("./") || name.starts_with("../") {
        base.join(name).ok()
    } else {
        Url::parse(name).ok()
    }
}

fn normalize(document: &Url, input: &Map<String, Value>) -> Result<Specifiers, String> {
    let mut rules = Specifiers::new();
    for (key, value) in input {
        if key.is_empty() {
            continue;
        }
        let name = match url_like(document, key) {
            Some(url) => bounded(url)?.to_string(),
            None => key.clone(),
        };
        let target = value
            .as_str()
            .and_then(|s| url_like(document, s))
            .filter(|url| !key.ends_with('/') || url.as_str().ends_with('/'))
            .map(bounded)
            .transpose()?;
        rules.insert(name, target);
    }
    Ok(rules)
}

fn extend(existing: &mut Specifiers, incoming: Specifiers) {
    for (name, target) in incoming {
        existing.entry(name).or_insert(target);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn page() -> Url {
        Url::parse("https://example.org/site/index.html").unwrap()
    }

    fn map(json: &str) -> ImportMap {
        let mut map = ImportMap::default();
        map.merge(&page(), json).unwrap();
        map
    }

    #[test]
    fn normalize_keys_and_targets_at_document_but_imports_at_referrer() {
        let map = map(r#"{"imports":{
            "./lib/../lib.js":"./published.js",
            "./assets/":"../dist/",
            "lib":"./lib.js",
            "外部":"//cdn.example.org/lib.js"
        }}"#);
        let base = page().join("nested/main.js").unwrap();
        for (input, expected) in [
            ("../lib.js", "/site/published.js"),
            ("https://EXAMPLE.org:443/site/lib.js", "/site/published.js"),
            ("../assets/x.js?a=1#ok", "/dist/x.js?a=1#ok"),
            ("./lib.js", "/site/nested/lib.js"),
            ("lib", "/site/lib.js"),
            ("外部", "https://cdn.example.org/lib.js"),
        ] {
            assert_eq!(
                map.resolve(&base, input).unwrap(),
                page().join(expected).unwrap()
            );
        }
        assert!(map
            .resolve(&base, "lib.js")
            .unwrap_err()
            .contains("bare module"));
    }

    #[test]
    fn prefer_exact_then_longest_package_and_prevent_directory_escape() {
        let map = map(r#"{"imports":{
            "pkg/":"/v1/",
            "pkg/sub/":"/v2/",
            "pkg/sub/x":"/exact.js"
        }}"#);
        for (input, path) in [
            ("pkg/main.js", "/v1/main.js"),
            ("pkg/sub/y.js", "/v2/y.js"),
            ("pkg/sub/x", "/exact.js"),
            ("pkg/sub/a/../x.js", "/v2/x.js"),
        ] {
            assert_eq!(map.resolve(&page(), input).unwrap().path(), path);
        }
        for name in [
            "pkg/sub/../other.js",
            "pkg/%2E%2e/other.js",
            "pkg/..\\other.js",
            "pkg//other.js",
            "pkg/https://example.org/other.js",
        ] {
            assert_eq!(map.resolve(&page(), name).unwrap_err(), BLOCKED);
        }
    }

    #[test]
    fn search_matching_scopes_before_global_imports() {
        let map = map(r#"{
            "imports":{"a":"/global","b":"/global","c":"/global","pkg/exact":"/global"},
            "scopes":{
                "nested/":{"a":"/outer","b":"/outer"},
                "./nested/inner/":{"a":"./inner","pkg/":"/scoped/"},
                "./nested/inner/entry":{"b":"/file"},
                "http://[":{"c":"/ignored"}
            }
        }"#);
        let entry = page().join("nested/inner/entry").unwrap();
        let sibling = page().join("nested/inner/entry.js").unwrap();
        for (name, path) in [
            ("a", "/site/inner"),
            ("b", "/file"),
            ("c", "/global"),
            ("pkg/exact", "/scoped/exact"),
        ] {
            assert_eq!(map.resolve(&entry, name).unwrap().path(), path);
        }
        assert_eq!(map.resolve(&sibling, "b").unwrap().path(), "/outer");
        assert_eq!(map.resolve(&page(), "a").unwrap().path(), "/global");
    }

    #[test]
    fn blocked_or_invalid_matches_stop_fallback() {
        let map = map(r#"{
            "imports":{"pkg/":"/fallback/","/fallback.js":"/good.js"},
            "scopes":{"/site/":{
                "pkg/null":null,"pkg/invalid":42,"pkg/bare":"other.js",
                "pkg/missing-slash/":"/dir","/fallback.js":"http://["
            }}
        }"#);
        for name in [
            "pkg/null",
            "pkg/invalid",
            "pkg/bare",
            "pkg/missing-slash/mod",
            "/fallback.js",
        ] {
            assert_eq!(map.resolve(&page(), name).unwrap_err(), BLOCKED);
        }
    }

    #[test]
    fn non_special_scheme_only_supports_exact_match() {
        let map = map(r#"{"imports":{"custom:lib/":"/dir/","custom:lib/x":"/x"}}"#);
        assert_eq!(map.resolve(&page(), "custom:lib/x").unwrap().path(), "/x");
        assert_eq!(
            map.resolve(&page(), "custom:lib/y").unwrap().as_str(),
            "custom:lib/y"
        );
    }

    #[test]
    fn merge_adds_new_keys_but_keeps_earlier_normalized_entries() {
        let mut map = map(r#"{
            "imports":{"./foo":"/original","blocked":null},
            "scopes":{"./":{"a":"/first"}}
        }"#);
        map.merge(
            &page(),
            r#"{
            "imports":{"/site/foo":"/late","blocked":"/late","extra":"/new"},
            "scopes":{"/site/":{"a":"/late","b":"/new"}}
        }"#,
        )
        .unwrap();
        for (name, path) in [
            ("./foo", "/original"),
            ("a", "/first"),
            ("b", "/new"),
            ("extra", "/new"),
        ] {
            assert_eq!(map.resolve(&page(), name).unwrap().path(), path);
        }
        assert_eq!(map.resolve(&page(), "blocked").unwrap_err(), BLOCKED);
    }

    #[test]
    fn malformed_maps_are_rejected_atomically_without_echoing_page_data() {
        let mut map = map(r#"{"imports":{"a":"/original"}}"#);
        for json in [
            "null",
            "[]",
            "{secret",
            r#"{"imports":null}"#,
            r#"{"scopes":[]}"#,
            r#"{"imports":{"b":"/secret"},"scopes":{"/":false}}"#,
            r#"{"integrity":{"/main.js":"secret"}}"#,
        ] {
            assert!(!map.merge(&page(), json).unwrap_err().contains("secret"));
        }
        assert!(map.resolve(&page(), "b").is_err());
        assert_eq!(map.resolve(&page(), "a").unwrap().path(), "/original");
    }

    #[test]
    fn document_limits_apply_across_tags_and_inside_scopes() {
        let mut large = map(&format!("{{}}{}", " ".repeat(MAX_JSON_BYTES - 2)));
        assert!(large
            .merge(&page(), "{}")
            .unwrap_err()
            .contains("size limit"));
        let keys: Map<_, _> = (1..MAX_ENTRIES)
            .map(|n| (n.to_string(), Value::Null))
            .collect();
        let mut full = map(&serde_json::json!({"scopes":{"/":keys}}).to_string());
        assert!(full
            .merge(&page(), r#"{"imports":{"extra":"/x"}}"#)
            .unwrap_err()
            .contains("entry limit"));
        assert!(full.resolve(&page(), "extra").is_err());
        let long = format!("/{}", "a".repeat(MAX_URL_BYTES));
        let mut empty = ImportMap::default();
        assert!(empty
            .merge(
                &page(),
                &serde_json::json!({"imports":{"a":long}}).to_string()
            )
            .is_err());
        assert!(empty.resolve(&page(), &long).is_err());
    }
}
