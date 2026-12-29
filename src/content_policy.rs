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
            Self::Handler => &["script-src-attr", "script-src", "default-src"],
            Self::Connect => &["connect-src", "default-src"],
        }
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
                    let permission = match kind {
                        Destination::Frame | Destination::Ancestor => return false,
                        Destination::Script | Destination::Module | Destination::Handler => {
                            "allow-scripts"
                        }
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
            if matches!(kind, Destination::Script | Destination::Module)
                && list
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
                _ => {
                    // Exact HTTP(S) origins only. Never broaden a path or wildcard.
                    if s.starts_with('\'') || s.contains(['*', '?', '#', '@', '\\']) {
                        return false;
                    }
                    let Some((_, host)) = s.split_once("://") else {
                        return false;
                    };
                    if host.trim_end_matches('/').contains('/') || host.ends_with("//") {
                        return false;
                    }
                    Url::parse(s).is_ok_and(|u| {
                        matches!(u.scheme(), "http" | "https")
                            && u.origin() == target.origin()
                            && u.path() == "/"
                    })
                }
            })
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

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
