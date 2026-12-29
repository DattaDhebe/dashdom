//! A bounded robots.txt parser for the dashdom product token.
use super::{invalid, BrowserError, Duration, Url, MAX_URL};

const MAX_DIRECTIVES: usize = 32;

#[derive(Default)]
pub(super) struct Robots {
    rules: Vec<(String, bool)>,
    pub delay: Duration,
    pub sitemaps: Vec<String>,
    pub sitemaps_truncated: bool,
}

impl Robots {
    pub fn parse(text: &str, collect_sitemaps: bool) -> Result<Self, BrowserError> {
        if text.len() > 512 * 1024 {
            return Err(invalid("robots.txt exceeds 512 KiB"));
        }
        // Consecutive user-agent lines form one group. Merge all matching
        // groups, falling back to '*' only when dashdom has no group.
        let mut result = Self::default();
        let mut fields = Vec::new();
        let (mut group, mut best, mut has_fields) = (0, 0, false);
        for raw in text.trim_start_matches('\u{feff}').split(['\r', '\n']) {
            let line = raw.split('#').next().unwrap_or_default();
            let Some((name, value)) = line.split_once(':') else {
                continue;
            };
            let (name, value) = (name.trim(), value.trim());
            if collect_sitemaps && name.eq_ignore_ascii_case("sitemap") {
                // Sitemap declarations apply globally and never end a user-agent group.
                if value.len() > MAX_URL || result.sitemaps.len() >= MAX_DIRECTIVES {
                    result.sitemaps_truncated = true;
                } else {
                    result.sitemaps.push(value.to_owned());
                }
            } else if name.eq_ignore_ascii_case("user-agent") {
                if has_fields {
                    group = 0;
                    has_fields = false;
                }
                let rank = if value.eq_ignore_ascii_case("dashdom") {
                    2
                } else {
                    u8::from(value == "*")
                };
                group = group.max(rank);
                best = best.max(rank);
            } else if name.eq_ignore_ascii_case("disallow")
                || name.eq_ignore_ascii_case("allow")
                || name.eq_ignore_ascii_case("crawl-delay")
                || name.eq_ignore_ascii_case("request-rate")
            {
                has_fields = true;
                if group != 0 && !value.is_empty() {
                    if fields.len() >= 4096 {
                        return Err(invalid("too many robots.txt rules"));
                    }
                    fields.push((group, name, value));
                }
            }
        }
        for (_, name, value) in fields.into_iter().filter(|f| f.0 == best) {
            if name.eq_ignore_ascii_case("crawl-delay") {
                let seconds = value
                    .parse::<f64>()
                    .ok()
                    .filter(|n| (0.0..=60.0).contains(n))
                    .ok_or_else(|| invalid("invalid or unsupported robots.txt crawl-delay"))?;
                result.delay = result.delay.max(Duration::from_secs_f64(seconds));
            } else if name.eq_ignore_ascii_case("request-rate") {
                // Apply a uniform minimum spacing instead of allowing a burst.
                let rate = value.split_once('/').and_then(|(count, seconds)| {
                    let count = count.trim().parse::<u32>().ok()?;
                    let seconds = seconds.trim().parse::<u32>().ok()?;
                    if count == 0 || seconds == 0 {
                        return None;
                    }
                    let ms = (1000 * u64::from(seconds)).div_ceil(u64::from(count));
                    (ms <= 60000).then_some(Duration::from_millis(ms))
                });
                result.delay =
                    result.delay.max(rate.ok_or_else(|| {
                        invalid("invalid or unsupported robots.txt request-rate")
                    })?);
            } else {
                result
                    .rules
                    .push((normalize(value), name.eq_ignore_ascii_case("allow")));
            }
        }
        Ok(result)
    }

    pub fn allows(&self, url: &Url) -> bool {
        let path = normalize(&url[url::Position::BeforePath..url::Position::AfterQuery]);
        self.rules
            .iter()
            .filter(|(rule, _)| matches(rule, &path))
            .map(|(rule, allow)| (rule.len(), *allow))
            .max()
            .is_none_or(|(_, allow)| allow)
    }
}

// Normalize escaped unreserved octets, keeping an escaped slash distinct
// from a path separator. Encode non-ASCII rules like the serialized URL.
pub(super) fn normalize(s: &str) -> String {
    use std::fmt::Write;
    let mut out = String::with_capacity(s.len());
    let mut bytes = s.as_bytes();
    while let Some((&c, rest)) = bytes.split_first() {
        bytes = rest;
        if c == b'%' && bytes.len() >= 2 && bytes[..2].iter().all(u8::is_ascii_hexdigit) {
            let hex = std::str::from_utf8(&bytes[..2]).unwrap();
            let b = u8::from_str_radix(hex, 16).unwrap();
            bytes = &bytes[2..];
            if b.is_ascii_alphanumeric() || b"-._~".contains(&b) {
                out.push(char::from(b));
            } else {
                write!(out, "%{b:02X}").unwrap();
            }
        } else if c.is_ascii() && c != b' ' {
            out.push(char::from(c));
        } else {
            write!(out, "%{c:02X}").unwrap();
        }
    }
    out
}

// Match fixed pieces in order, without recursive wildcard backtracking.
fn matches(rule: &str, path: &str) -> bool {
    let exact = rule.ends_with('$');
    let mut pieces = rule.strip_suffix('$').unwrap_or(rule).split('*');
    let Some(mut rest) = path.strip_prefix(pieces.next().unwrap()) else {
        return false;
    };
    if exact {
        let Some(suffix) = pieces.next_back() else {
            return rest.is_empty();
        };
        let Some(middle) = rest.strip_suffix(suffix) else {
            return false;
        };
        rest = middle;
    }
    for part in pieces {
        let Some((_, after)) = rest.split_once(part) else {
            return false;
        };
        rest = after;
    }
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn request_rates_use_the_strictest_applicable_interval() {
        let rules = Robots::parse(
            "User-agent: *\nRequest-rate: 0/10\nUser-agent: DashDOM\nCrawl-delay: 2\nRequest-rate: 3/10\nRequest-rate: 2/1",
            false,
        ).unwrap();
        assert_eq!(rules.delay, Duration::from_millis(3334));
        for rate in ["0/1", "0/0", "1/61", "10", "1/2 1800-1900"] {
            assert!(Robots::parse(&format!("User-agent: *\nRequest-rate: {rate}"), false).is_err());
        }
    }

    #[test]
    fn choose_groups_merge_and_respect_specificity() {
        let rules = Robots::parse(
            "\u{feff}User-agent: *\r\nDisallow: /\n\
            User-Agent: Other\nUser-agent: DASHDOM\nDisallow: /private # note\n\
            Allow: /private/read$\nCrawl-delay: 1.5\n\
            User-agent: dashdom\nDisallow: /img/*.jpg$\nDisallow: /check?*secret\n\
            Disallow: /~users\nDisallow: /日本\nDisallow: /equal\nAllow: /equal\n",
            false,
        )
        .unwrap();
        assert_eq!(rules.delay, Duration::from_millis(1500));
        let allowed =
            |path| rules.allows(&Url::parse(&format!("https://example.org{path}")).unwrap());
        for path in ["/", "/private/read", "/img/icon.jpg?small", "/equal"] {
            assert!(allowed(path), "{path}");
        }
        for path in [
            "/private/readmore",
            "/img/icon.jpg",
            "/check?b=secret",
            "/%7eusers",
            "/日本",
        ] {
            assert!(!allowed(path), "{path}");
        }
        assert!(Robots::parse("User-agent: *\nCrawl-delay: 1000", false).is_err());
    }
}
