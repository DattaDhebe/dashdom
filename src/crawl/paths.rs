//! Optional path scope. Only the first /robots.txt lookup is exempt.
use super::{robots, Url, MAX_URL};

// Match the URL parser's serialized path and robots' unreserved-byte rules.
// Reject ambiguous input before trimming a trailing slash. In particular, a
// CLI value such as /docs/.. must never become a scope covering the origin.
pub(super) fn normalize(path: &str) -> Option<String> {
    if path.len() > MAX_URL
        || !path.starts_with('/')
        || path.contains("//")
        || path.contains(['?', '#', '\\', '"', '<', '>', '`', '{', '}'])
        || path.chars().any(char::is_control)
    {
        return None;
    }
    for rest in path.split('%').skip(1) {
        let hex = rest.get(..2)?;
        if !hex.bytes().all(|b| b.is_ascii_hexdigit()) {
            return None;
        }
        let byte = u8::from_str_radix(hex, 16).ok()?;
        if byte.is_ascii_control() || matches!(byte, b'/' | b'\\' | b'%') {
            return None;
        }
    }
    let mut key = robots::normalize(path);
    if key.len() > MAX_URL || key.split('/').any(|s| matches!(s, "." | "..")) {
        return None;
    }
    if key.len() > 1 && key.ends_with('/') {
        key.pop();
    }
    Some(key)
}

pub(super) fn allows(prefix: Option<&str>, url: &Url) -> bool {
    prefix.is_none_or(|prefix| {
        normalize(url.path()).is_some_and(|path| {
            prefix == "/"
                || path == prefix
                || path
                    .strip_prefix(prefix)
                    .is_some_and(|tail| tail.starts_with('/'))
        })
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn scope_matches_path_segments_after_url_resolution() {
        let base = Url::parse("https://example.org/docs/start").unwrap();
        let prefix = normalize("/%64ocs/").unwrap();
        assert_eq!(prefix, "/docs");
        for href in [
            "/docs",
            "/docs/",
            "a",
            "./file%20a",
            "?q=/other",
            "#heading",
            "/d%6Fcs/x",
        ] {
            assert!(allows(Some(&prefix), &base.join(href).unwrap()), "{href}");
        }
        for href in [
            "/docs2",
            "/Docs",
            "/?q=/docs",
            "../",
            "%2E./x",
            "a%2Fb",
            "%5c",
            "%252F",
            "x//y",
        ] {
            assert!(!allows(Some(&prefix), &base.join(href).unwrap()), "{href}");
        }
        assert!(allows(Some("/"), &base));
        assert!(allows(
            Some(&normalize("/café").unwrap()),
            &base.join("/caf%c3%a9/guide").unwrap()
        ));
    }

    #[test]
    fn invalid_prefix_never_widens_the_crawl() {
        for path in [
            "", "relative", "//host", "/a//", "/a/..", "/%2e", "/a/.%2E", "/a?b", "/a#b", "/a\\b",
            "/%00", "/%", "/%+1", "/%fg",
        ] {
            assert!(normalize(path).is_none(), "{path}");
        }
        assert!(normalize(&"/".repeat(MAX_URL + 1)).is_none());
    }
}
