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
    WebSocket,
    Script,
    Module,
    Worker,
    Base,
    Handler,
    InlineStyle,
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
            Self::InlineStyle => &["style-src-elem", "style-src", "default-src"],
            Self::Connect | Self::WebSocket => &["connect-src", "default-src"],
        }
    }
}

fn host_source(source: &str, kind: Destination, target: &Url) -> bool {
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
    let supported = match kind {
        Destination::WebSocket => matches!(url.scheme(), "ws" | "wss"),
        _ => matches!(url.scheme(), "http" | "https"),
    };
    if !supported || url.origin() != target.origin() {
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
        Destination::Connect
            | Destination::WebSocket
            | Destination::Script
            | Destination::Module
            | Destination::Worker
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
                    // An opaque sandbox cannot open a same-origin worker
                    // or socket, even with script execution enabled.
                    if matches!(kind, Destination::Worker | Destination::WebSocket)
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
                        | Destination::WebSocket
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

    // Each applicable policy must explicitly allow the object URL scheme
    // for this destination. Fetch and worker creation use different fallbacks.
    pub(crate) fn blob_connect(&self) -> bool {
        self.blob(Destination::Connect)
    }

    pub(crate) fn blob_worker(&self) -> bool {
        self.blob(Destination::Worker)
    }

    fn blob(&self, kind: Destination) -> bool {
        self.allows(kind, |list| {
            list.iter()
                .any(|source| source.eq_ignore_ascii_case("blob:"))
        })
    }

    pub fn inline(&self, nonce: Option<&str>, handler: bool) -> bool {
        let kind = if handler {
            Destination::Handler
        } else {
            Destination::Script
        };
        self.allows_inline(kind, nonce)
    }

    pub(crate) fn inline_style(&self, nonce: Option<&str>) -> bool {
        self.allows_inline(Destination::InlineStyle, nonce)
    }

    fn allows_inline(&self, kind: Destination, nonce: Option<&str>) -> bool {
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
                    if !matches!(kind, Destination::Handler)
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

    // Match the original socket URL before mapping it to an HTTP upgrade.
    // Keep the two transport schemes distinct for explicit CSP sources.
    pub(crate) fn web_socket(&self, document: &Url, target: &Url) -> bool {
        if !matches!(
            (document.scheme(), target.scheme()),
            ("http", "ws") | ("https", "wss")
        ) || document.host() != target.host()
            || document.port_or_known_default() != target.port_or_known_default()
            || !target.username().is_empty()
            || target.password().is_some()
            || target.fragment().is_some()
        {
            return false;
        }
        self.allows(Destination::WebSocket, |list| {
            list.iter()
                .any(|source| match source.to_ascii_lowercase().as_str() {
                    "'self'" | "*" => true,
                    "ws:" => target.scheme() == "ws",
                    "wss:" => target.scheme() == "wss",
                    _ => host_source(source, Destination::WebSocket, target),
                })
        })
    }

    pub fn request(&self, kind: Destination, document: &Url, target: &Url) -> bool {
        // An embedded style element never authorizes a resource request.
        if matches!(kind, Destination::InlineStyle) {
            return false;
        }
        if matches!(kind, Destination::WebSocket) {
            return self.web_socket(document, target);
        }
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
                _ => host_source(s, kind, target),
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
    fn socket_fallback_and_scheme_sources_are_separate_from_fetch() {
        let page = Url::parse("https://example.org/start").unwrap();
        let socket = Url::parse("wss://example.org/chat").unwrap();
        let http = page.join("/chat").unwrap();
        for (rule, allowed) in [
            ("default-src 'none'", false),
            ("default-src 'self'", true),
            ("default-src 'none'; connect-src 'self'", true),
            ("default-src *; connect-src 'none'", false),
            ("connect-src", false),
            ("connect-src 'none'; connect-src *", false),
            ("connect-src ws:", false),
            ("connect-src WSS:", true),
            ("connect-src https:", false),
            ("connect-src https://example.org/chat", false),
            ("connect-src WSS://EXAMPLE.org:443/chat", true),
            ("connect-src wss://example.org:8443", false),
            ("sandbox allow-scripts; connect-src *", false),
            (
                "sandbox allow-scripts allow-same-origin; connect-src *",
                true,
            ),
        ] {
            let mut policy = Policy::default();
            policy.add(rule);
            assert_eq!(policy.web_socket(&page, &socket), allowed, "{rule}");
        }
        let mut policy = Policy::default();
        policy.add("connect-src wss://example.org/chat");
        assert!(policy.web_socket(&page, &socket));
        assert!(!policy.request(Destination::Connect, &page, &http));
        policy.add("default-src 'none'");
        assert!(!policy.web_socket(&page, &socket));
    }

    #[test]
    fn socket_sources_require_the_same_origin_pair_and_literal_path() {
        let page = Url::parse("http://example.org:8123/app").unwrap();
        let mut policy = Policy::default();
        policy.add("connect-src ws://example.org:8123/Room/ ws://example.org:8123/exact");
        let allowed = |path| {
            policy.web_socket(
                &page,
                &Url::parse(&format!("ws://example.org:8123{path}")).unwrap(),
            )
        };
        assert!(allowed("/Room/a?topic=1"));
        assert!(allowed("/exact"));
        for path in [
            "/Room",
            "/room/a",
            "/Room-new/a",
            "/Room/%61",
            "/exact/path",
        ] {
            assert!(!allowed(path), "{path}");
        }
        let mut wildcard = Policy::default();
        wildcard.add("connect-src *");
        for target in [
            "ws://example.org/Room/",
            "ws://other.example.org:8123/Room/",
            "wss://example.org:8123/Room/",
            "http://example.org:8123/Room/",
            "ws://user@example.org:8123/Room/",
            "ws://example.org:8123/Room/#fragment",
        ] {
            assert!(
                !wildcard.web_socket(&page, &Url::parse(target).unwrap()),
                "{target}"
            );
        }
    }

    #[test]
    fn worker_blob_requires_its_own_permission_in_every_applicable_policy() {
        for (rule, allowed) in [
            ("connect-src 'none'", true),
            ("worker-src 'self'; connect-src blob:", false),
            ("worker-src *", false),
            ("script-src blob:; default-src 'none'", true),
            ("child-src 'none'; script-src blob:", false),
            ("worker-src BLOB:; child-src 'none'", true),
            ("sandbox allow-scripts; worker-src blob:", false),
            ("sandbox allow-same-origin; worker-src blob:", false),
            (
                "sandbox allow-same-origin allow-scripts; default-src blob:",
                true,
            ),
        ] {
            let mut policy = Policy::default();
            policy.add(rule);
            assert_eq!(policy.blob_worker(), allowed, "{rule}");
            policy.add("child-src 'none'");
            assert!(!policy.blob_worker(), "{rule}");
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
    fn embedded_styles_use_element_fallback_without_network_or_script_permissions() {
        let url = Url::parse("https://example.test/").unwrap();
        for (rule, allowed) in [
            ("", true),
            ("default-src 'none'", false),
            ("default-src 'unsafe-inline'", true),
            ("style-src 'self'; default-src 'unsafe-inline'", false),
            ("style-src 'unsafe-inline'; default-src 'none'", true),
            ("style-src-elem 'none'; style-src 'unsafe-inline'", false),
            ("style-src-elem 'unsafe-inline'; style-src 'none'", true),
            ("style-src-attr 'unsafe-inline'; style-src 'none'", false),
            ("style-src-elem; style-src-elem 'unsafe-inline'", false),
            ("style-src 'unsafe-inline' 'sha256-abc'", false),
            ("sandbox; style-src 'unsafe-inline'", true),
        ] {
            let mut p = Policy::default();
            p.add(rule);
            assert_eq!(p.inline_style(None), allowed, "{rule}");
            assert!(!p.request(Destination::InlineStyle, &url, &url));
        }
        let mut p = Policy::default();
        p.add("default-src 'none'; style-src 'unsafe-inline' *");
        assert!(p.inline_style(None));
        assert!(!p.inline(None, false));
        assert!(!p.inline(None, true));
        assert!(!p.request(Destination::Connect, &url, &url));
        assert!(!p.request(Destination::Script, &url, &url));
    }

    #[test]
    fn embedded_style_nonces_must_match_every_policy() {
        let mut p = Policy::default();
        p.add("style-src 'unsafe-inline' 'nonce-AbC', default-src 'nonce-AbC'");
        assert!(p.inline_style(Some("AbC")));
        assert!(!p.inline_style(None));
        assert!(!p.inline_style(Some("abc")));
        assert!(!p.inline(Some("AbC"), true));
        p.add("style-src-elem 'nonce-Different'; style-src 'unsafe-inline'");
        assert!(!p.inline_style(Some("AbC")));
        assert!(!p.inline_style(Some("Different")));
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
