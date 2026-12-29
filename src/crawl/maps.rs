//! Anonymous, same-origin sitemap discovery before the seed checkpoint.
use super::{
    eligible, enqueue_links, is_redirect, redirect, sitemap, Access, CrawlReport, Discovery,
    Frontier, Network, Url, MAX_URL,
};
use reqwest::{header, Response, StatusCode};
use serde::Serialize;
use std::collections::{HashSet, VecDeque};

const MAX_REQUESTS: usize = 8;
const MAX_INDEX_DEPTH: usize = 2;

#[derive(Debug, Default, Serialize)]
pub struct SitemapStats {
    /// Includes failures and every redirect hop. Never counts as a document attempt.
    pub requests: usize,
    pub indexes: usize,
    pub urlsets: usize,
    pub pages_queued: usize,
    /// Map destinations refused by robots. Refused HTML links use CrawlReport::blocked.
    pub blocked_by_robots: usize,
    /// Invalid or off-origin map and page locations, including invalid map redirects.
    pub rejected: usize,
    /// Network, status, encoding, XML or response-size failures.
    pub failed: usize,
    /// The sitemap budgets or remaining frontier space cut discovery short.
    pub truncated: bool,
}

enum Payload {
    Map(sitemap::Sitemap),
    Redirect(Url),
}

enum Failure {
    Rejected,
    Failed,
    Limit,
}

// Unlike an HTML document, an XML map cannot be repaired or transcoded by
// the snapshot reader. Enforce the smaller cap even for chunked bodies.
async fn payload(mut response: Response) -> Result<Payload, Failure> {
    if is_redirect(response.status()) {
        return redirect(&response)
            .map(Payload::Redirect)
            .map_err(|_| Failure::Rejected);
    }
    if response.status() != StatusCode::OK
        || response
            .headers()
            .get_all(header::CONTENT_ENCODING)
            .iter()
            .any(|value| !value.as_bytes().eq_ignore_ascii_case(b"identity"))
    {
        return Err(Failure::Failed);
    }
    let mut types = response.headers().get_all(header::CONTENT_TYPE).iter();
    if let Some(header) = types.next() {
        let mut parts = header.to_str().map_err(|_| Failure::Failed)?.split(';');
        let media = parts.next().unwrap_or_default().trim();
        if types.next().is_some()
            || !(media.eq_ignore_ascii_case("application/xml")
                || media.eq_ignore_ascii_case("text/xml"))
            || parts
                .filter_map(|part| part.split_once('='))
                .any(|(key, value)| {
                    key.trim().eq_ignore_ascii_case("charset")
                        && !value.trim().trim_matches('"').eq_ignore_ascii_case("utf-8")
                })
        {
            return Err(Failure::Failed);
        }
    }
    if response
        .content_length()
        .is_some_and(|n| n > sitemap::MAX_BYTES as u64)
    {
        return Err(Failure::Limit);
    }
    let mut bytes = Vec::new();
    while let Some(chunk) = response.chunk().await.map_err(|_| Failure::Failed)? {
        if chunk.len() > sitemap::MAX_BYTES - bytes.len() {
            return Err(Failure::Limit);
        }
        bytes.extend_from_slice(&chunk);
    }
    let xml = std::str::from_utf8(&bytes).map_err(|_| Failure::Failed)?;
    sitemap::parse(xml)
        .map(Payload::Map)
        .map_err(|error| match error {
            sitemap::Error::LimitExceeded => Failure::Limit,
            _ => Failure::Failed,
        })
}

async fn fetch(network: &Network, access: &Access, url: &Url) -> Result<Payload, Failure> {
    let _permit = access.start().await.map_err(|_| Failure::Failed)?;
    let response = network
        .crawl_get(&access.origin, url)
        .await
        .map_err(|_| Failure::Failed)?;
    access.observe(&response).await;
    payload(response).await
}

struct Pending<'a> {
    access: &'a Access,
    queue: VecDeque<(Url, usize)>,
    seen: HashSet<Url>,
    stats: SitemapStats,
}

impl Pending<'_> {
    // Sitemap locations are absolute. Never resolve them against the local
    // file, a document base, a caller-supplied host or another map's origin.
    fn location(&mut self, raw: &str) -> Option<Url> {
        let absolute = raw.split_once("://").is_some_and(|(scheme, rest)| {
            let authority = rest.split(['/', '?', '#']).next().unwrap_or_default();
            (scheme.eq_ignore_ascii_case("http") || scheme.eq_ignore_ascii_case("https"))
                && !authority.is_empty()
                && !authority.contains('@')
        });
        if absolute
            && raw.len() <= MAX_URL
            && !raw.contains('\\')
            && !raw.chars().any(|c| c.is_control() || c.is_whitespace())
        {
            if let Ok(mut url) = Url::parse(raw) {
                url.set_fragment(None);
                if eligible(&url, &self.access.origin) {
                    return Some(url);
                }
            }
        }
        self.stats.rejected += 1;
        None
    }

    fn enqueue(&mut self, url: Url, depth: usize, redirect: bool) {
        if self.seen.contains(&url) || !self.access.allows_path(&url) {
            return;
        }
        if !self.access.rules.allows(&url) {
            self.stats.blocked_by_robots += 1;
            return;
        }
        if depth > MAX_INDEX_DEPTH || self.queue.len() == MAX_REQUESTS {
            self.stats.truncated = true;
            return;
        }
        self.seen.insert(url.clone());
        if redirect {
            self.queue.push_front((url, depth));
        } else {
            self.queue.push_back((url, depth));
        }
    }
}

pub(super) async fn discover(
    network: &Network,
    access: &Access,
    frontier: &mut Frontier,
    report: &mut CrawlReport,
) -> SitemapStats {
    let mut maps = Pending {
        access,
        queue: VecDeque::new(),
        seen: HashSet::new(),
        stats: SitemapStats {
            truncated: access.rules.sitemaps_truncated,
            ..SitemapStats::default()
        },
    };
    for raw in &access.rules.sitemaps {
        if let Some(url) = maps.location(raw) {
            maps.enqueue(url, 0, false);
        }
    }
    while let Some((url, depth)) = maps.queue.pop_front() {
        if maps.stats.requests >= MAX_REQUESTS || frontier.seen.len() >= frontier.limit {
            maps.stats.truncated = true;
            break;
        }
        maps.stats.requests += 1;
        match fetch(network, access, &url).await {
            Ok(Payload::Redirect(next)) => maps.enqueue(next, depth, true),
            Ok(Payload::Map(map)) if map.kind == sitemap::Kind::Index => {
                maps.stats.indexes += 1;
                for raw in map.locations {
                    if let Some(child) = maps.location(&raw) {
                        maps.enqueue(child, depth + 1, false);
                    }
                }
            }
            Ok(Payload::Map(map)) => {
                maps.stats.urlsets += 1;
                let links = map
                    .locations
                    .iter()
                    .filter_map(|loc| maps.location(loc))
                    .collect();
                let before = frontier.seen.len();
                maps.stats.truncated |= enqueue_links(
                    Discovery {
                        links,
                        ..Discovery::default()
                    },
                    0,
                    access,
                    frontier,
                    report,
                );
                maps.stats.pages_queued += frontier.seen.len() - before;
            }
            Err(Failure::Rejected) => maps.stats.rejected += 1,
            Err(Failure::Limit) => {
                maps.stats.truncated = true;
                maps.stats.failed += 1;
            }
            Err(Failure::Failed) => maps.stats.failed += 1,
        }
    }
    maps.stats
}
