//! A conservative subset of Content Security Policy. Every enforced policy
//! must allow the operation. No directive grants additional transport access.
use reqwest::header::HeaderMap;
use std::collections::HashMap;
use url::Url;

#[derive(Default, Clone)]
pub(crate) struct Policy {
    lists: Vec<HashMap<String, Vec<String>>>,
    bytes: usize,
    blocked: bool,
}

#[derive(Clone, Copy)]
pub(crate) enum Destination {
    Document,
    Frame,
    Ancestor,
    Form,
    Connect,
    Script,
    Module,
    Worker,
    Base,
    Handler,
}

impl Destination {
    fn directives(self) -> &'static [&'static str] {
        match self {
            Self::Document => &[],
            Self::Frame => &["frame-src", "child-src", "default-src"],
            Self::Ancestor => &["frame-ancestors"],
            Self::Form => &["form-action"],
            Self::Base => &["base-uri"],
            Self::Script | Self::Module => &["script-src-elem", "script-src", "default-src"],
            Self::Worker => &["worker-src", "child-src", "script-src", "default-src"],
            Self::Handler => &["script-src-attr", "script-src", "default-src"],
            Self::Connect => &["connect-src", "default-src"],
        }
    }
}

fn http_source(source: &str, kind: Destination, target: &Url) -> bool {
    // A URL parser can normalize an invalid source into a different, broader
    // permission. Keep the literal path and check it against the parsed URL.
    if source.starts_with('\'')
        || source.contains(['*', '?', '#', '@', '\\', '%'])
        || source.bytes().any(|b| b.is_ascii_control())
    {
        return false;
    }
    let Some((_, rest)) = source.split_once("://") else {
        return false;
    };
    let (authority, path) = rest.split_at(rest.find('/').unwrap_or(rest.len()));
    if authority.is_empty() || authority.ends_with(':') {
        return false;
    }
    let Ok(url) = Url::parse(source) else {
        return false;
    };
    if !matches!(url.scheme(), "http" | "https") || url.origin() != target.origin() {
        return false;
    }
    if path.is_empty() || path == "/" {
        return url.path() == "/";
    }
    // These paths are checked on every redirect, even though a browser can
    // relax path matching after the first hop. Other destinations continue
    // to require an explicit origin without a path.
    if !matches!(
        kind,
        Destination::Connect | Destination::Script | Destination::Module | Destination::Worker
    ) || path != url.path()
        || path.contains("//")
        || !path
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"/-._~".contains(&b))
        || target.path().contains('%')
    {
        return false;
    }
    if path.ends_with('/') {
        target.path().starts_with(path)
    } else {
        target.path() == path
    }
}

impl Policy {
    pub fn from_headers(headers: &HeaderMap) -> Self {
        let mut p = Self::default();
        for value in headers.get_all("content-security-policy") {
            match value.to_str() {
                Ok(text) => p.add(text),
                Err(_) => p.blocked = true,
            }
        }
        p
    }

    pub fn add(&mut self, text: &str) {
        self.bytes = self.bytes.saturating_add(text.len());
        if self.bytes > 32768 || self.blocked {
            self.blocked = true;
            return;
        }
        for item in text.split(',') {
            if self.lists.len() >= 16 {
                self.blocked = true;
                return;
            }
            let mut directives = HashMap::new();
            for directive in item.split(';') {
                let mut words = directive.split_ascii_whitespace();
                if let Some(key) = words.next() {
                    directives
                        .entry(key.to_ascii_lowercase())
                        .or_insert_with(|| words.map(str::to_owned).collect());
                }
            }
            if !directives.is_empty() {
                self.lists.push(directives);
            }
        }
    }

    fn allows(&self, kind: Destination, check: impl Fn(&[String]) -> bool) -> bool {
        if matches!(kind, Destination::Document) {
            return true;
        }
        !self.blocked
            && self.lists.iter().all(|policy| {
                if let Some(sandbox) = policy.get("sandbox") {
                    // Without allow-same-origin the sandbox has an opaque
                    // origin and cannot start a same-origin worker.
                    if matches!(kind, Destination::Worker)
                        && !sandbox
                            .iter()
                            .any(|s| s.eq_ignore_ascii_case("allow-same-origin"))
                    {
                        return false;
                    }
                    let permission = match kind {
                        Destination::Frame | Destination::Ancestor => return false,
                        Destination::Script
                        | Destination::Module
                        | Destination::Worker
                        | Destination::Handler => "allow-scripts",
                        Destination::Form => "allow-forms",
                        _ => "",
                    };
                    if !permission.is_empty()
                        && !sandbox.iter().any(|s| s.eq_ignore_ascii_case(permission))
                    {
                        return false;
                    }
                }
                kind.directives()
                    .iter()
                    .find_map(|key| policy.get(*key))
                    .is_none_or(|list| check(list))
            })
    }

    pub fn inline(&self, nonce: Option<&str>, handler: bool) -> bool {
        let kind = if handler {
            Destination::Handler
        } else {
            Destination::Script
        };
        self.allows(kind, |list| {
            let mut unsafe_inline = false;
            let mut signed = false;
            for source in list {
                let keyword = source.to_ascii_lowercase();
                if keyword == "'unsafe-inline'" {
                    unsafe_inline = true;
                }
                if ["'nonce-", "'sha256-", "'sha384-", "'sha512-"]
                    .iter()
                    .any(|p| keyword.starts_with(p))
                {
                    signed = true;
                    if !handler
                        && keyword.starts_with("'nonce-")
                        && source.ends_with('\'')
                        && source.len() > 8
                        && nonce == Some(&source[7..source.len() - 1])
                    {
                        return true;
                    }
                }
                if keyword == "'strict-dynamic'" {
                    signed = true;
                }
            }
            unsafe_inline && !signed
        })
    }

    pub fn request(&self, kind: Destination, document: &Url, target: &Url) -> bool {
        self.allows(kind, |list| {
            // We cannot infer trust propagation for strict-dynamic.
            if matches!(
                kind,
                Destination::Script | Destination::Module | Destination::Worker
            ) && list
                .iter()
                .any(|s| s.eq_ignore_ascii_case("'strict-dynamic'"))
            {
                return false;
            }
            list.iter().any(|s| match s.to_ascii_lowercase().as_str() {
                "'self'" => target.origin() == document.origin(),
                "*" => matches!(target.scheme(), "http" | "https"),
                "http:" => matches!(target.scheme(), "http" | "https"),
                "https:" => target.scheme() == "https",
                _ => http_source(s, kind, target),
            })
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fetch_and_script_paths_preserve_case_and_boundaries() {
        let page = Url::parse("https://example.org/app").unwrap();
        let mut p = Policy::default();
        p.add("default-src 'none'; connect-src https://example.org/api/; script-src https://EXAMPLE.org:443/Module.js");
        let check = |kind, path| p.request(kind, &page, &page.join(path).unwrap());
        assert!(check(Destination::Connect, "/api/"));
        assert!(check(Destination::Connect, "/api/read?q=1"));
        for path in [
            "/api",
            "/api-next/",
            "/API/one",
            "/api/%61",
            "https://example.org:8443/api/one",
            "https://other.example.org/api/one",
            "http://example.org/api/one",
        ] {
            assert!(!check(Destination::Connect, path));
        }
        for kind in [Destination::Script, Destination::Module] {
            assert!(check(kind, "/Module.js?v=2#entry"));
            assert!(!check(kind, "/module.js"));
            assert!(!check(kind, "/Module.js/more"));
            assert!(!check(kind, "/api/one"));
        }
        p.add("script-src-elem 'none'; connect-src 'none'");
        assert!(!p.request(
            Destination::Module,
            &page,
            &page.join("/Module.js").unwrap()
        ));
        assert!(!p.request(Destination::Connect, &page, &page.join("/api/").unwrap()));
    }

    #[test]
    fn unsupported_paths_never_become_origin_wide_permissions() {
        let page = Url::parse("https://example.org/app").unwrap();
        for source in [
            "https://example.org/assets/../",
            "https://example.org/a/../app",
            "https://example.org/%61pp",
            "https://example.org//",
            "https://example.org/app?version=1",
            "https://example.org/app#page",
            "https://example.org/*",
            "https://example.org:/app",
            "https:///example.org/app",
            "https://example.org:invalid/app",
        ] {
            let mut p = Policy::default();
            p.add(&format!("default-src {source}"));
            assert!(!p.request(Destination::Script, &page, &page));
            assert!(!p.request(Destination::Connect, &page, &page));
        }
        let mut p = Policy::default();
        p.add("default-src https://example.org/app; base-uri https://example.org/app; form-action https://example.org/app");
        assert!(p.request(Destination::Connect, &page, &page));
        for kind in [Destination::Base, Destination::Form, Destination::Frame] {
            assert!(!p.request(kind, &page, &page));
        }
    }

    #[test]
    fn worker_directives_have_independent_fallback_and_preserve_path_boundaries() {
        let here = Url::parse("https://example.org/app").unwrap();
        let worker = here.join("/workers/main.js").unwrap();
        for (rule, allowed) in [
            ("default-src 'none'", false),
            (
                "default-src 'none'; script-src 'self'; script-src-elem 'none'",
                true,
            ),
            ("script-src 'self'; child-src 'none'", false),
            ("script-src 'none'; child-src 'self'", true),
            ("child-src 'self'; worker-src 'none'", false),
            ("child-src 'none'; worker-src 'self'", true),
            ("script-src-elem 'self'; default-src 'none'", false),
            ("sandbox allow-scripts; worker-src 'self'", false),
            ("sandbox allow-same-origin; worker-src 'self'", false),
            (
                "sandbox allow-scripts allow-same-origin; worker-src 'self'",
                true,
            ),
            ("script-src 'self' 'strict-dynamic'", false),
        ] {
            let mut policy = Policy::default();
            policy.add(rule);
            assert_eq!(
                policy.request(Destination::Worker, &here, &worker),
                allowed,
                "{rule}"
            );
        }
        let mut policy = Policy::default();
        policy.add("worker-src https://example.org/workers/; script-src 'none'");
        assert!(policy.request(Destination::Worker, &here, &worker));
        assert!(!policy.request(
            Destination::Worker,
            &here,
            &here.join("/workers-new/main.js").unwrap()
        ));
        assert!(!policy.request(Destination::Script, &here, &worker));
        policy.add("child-src 'none'");
        assert!(!policy.request(Destination::Worker, &here, &worker));
    }

    #[test]
    fn frame_policy_checks_owners_and_embedded_responses_separately() {
        let here = Url::parse("https://example.org/start").unwrap();
        let mut p = Policy::default();
        p.add("default-src 'none'; child-src 'self'");
        assert!(p.request(Destination::Frame, &here, &here));
        assert!(p.request(Destination::Ancestor, &here, &here));
        p.add("frame-src 'none'; child-src *");
        assert!(!p.request(Destination::Frame, &here, &here));
        assert!(p.request(Destination::Ancestor, &here, &here));
        p.add("frame-ancestors 'none'");
        assert!(!p.request(Destination::Ancestor, &here, &here));
    }

    #[test]
    fn source_lists_are_intersected_with_directive_fallback_and_nonce_case_preserved() {
        let mut p = Policy::default();
        p.add("default-src 'none'; script-src 'self' 'unsafe-inline' 'nonce-AbC'; script-src-attr 'none'; connect-src https://data.example");
        let page = Url::parse("https://page.example/start").unwrap();
        let data = Url::parse("https://data.example/items").unwrap();
        assert!(p.inline(Some("AbC"), false));
        assert!(!p.inline(Some("abc"), false));
        assert!(!p.inline(None, true));
        assert!(!p.request(Destination::Connect, &page, &page));
        assert!(p.request(Destination::Connect, &page, &data));
        assert!(p.request(Destination::Script, &page, &page));
        assert!(!p.request(Destination::Module, &page, &data));
        assert!(p.request(Destination::Form, &page, &page));
        p.add("script-src-elem 'none'; connect-src 'none'; connect-src *");
        assert!(!p.inline(Some("AbC"), false));
        assert!(!p.request(Destination::Connect, &page, &data));
        assert!(!p.request(Destination::Script, &page, &page));
    }

    #[test]
    fn excessive_or_unsupported_sources_do_not_grant_access() {
        let url = Url::parse("https://example.test/").unwrap();
        let mut p = Policy::default();
        p.add("connect-src https://example.test/unrelated; script-src 'strict-dynamic' 'self'");
        assert!(!p.request(Destination::Connect, &url, &url));
        assert!(!p.request(Destination::Script, &url, &url));
        p.add(&"x".repeat(32769));
        assert!(!p.request(Destination::Form, &url, &url));
        assert!(p.request(Destination::Document, &url, &url));
    }
}
