//! Bounded, anonymous same-origin crawling of static HTML. Each invocation
//! has its own DNS-pinned client pool. No cookies or page scripts are used.
mod robots;
#[cfg(test)]
mod tests;

use crate::{
    browser::BrowserError,
    document::Dom,
    network::{is_redirect, read_bounded_body, Network},
    security::{redact_url, NetworkPolicy},
};
use reqwest::{header, Response, StatusCode};
use robots::Robots;
use serde::Serialize;
use std::{
    collections::{HashSet, VecDeque},
    time::Duration,
};
use tokio::{
    task::JoinSet,
    time::{sleep_until, Instant},
};
use url::Url;

const MAX_URL: usize = 4096;
const MAX_LINKS: usize = 256;

/// Request limits apply to the entire crawl, not to each worker.
#[derive(Clone, Copy, Debug)]
pub struct CrawlOptions {
    /// 1–100 page requests, including redirects and failed attempts.
    pub max_pages: usize,
    /// 0–10 link hops from the seed. Redirects keep the current depth.
    pub max_depth: usize,
    /// 1–8 simultaneous GETs.
    pub concurrency: usize,
    /// 0–60,000 ms between request starts. A longer robots delay wins.
    pub delay_ms: u64,
}

impl Default for CrawlOptions {
    fn default() -> Self {
        Self {
            max_pages: 10,
            max_depth: 2,
            concurrency: 2,
            delay_ms: 500,
        }
    }
}

#[derive(Debug, Serialize)]
pub struct CrawlReport {
    pub robots_status: u16,
    pub delay_ms: u64,
    /// Number of candidates skipped by robots.txt.
    pub blocked: usize,
    /// A page or per-document link limit cut short discovery.
    pub truncated: bool,
    pub pages: Vec<CrawledPage>,
}

#[derive(Debug, Serialize)]
pub struct CrawledPage {
    pub url: String,
    pub depth: usize,
    pub status: Option<u16>,
    #[serde(skip_serializing_if = "String::is_empty")]
    pub title: String,
    /// The same bounded visible-text preview as a browser snapshot.
    #[serde(skip_serializing_if = "String::is_empty")]
    pub text: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<&'static str>,
}

fn invalid(message: &str) -> BrowserError {
    BrowserError::Document(message.into())
}

fn redirect(response: &Response) -> Result<Url, BrowserError> {
    let location = response
        .headers()
        .get(header::LOCATION)
        .and_then(|value| value.to_str().ok())
        .ok_or(BrowserError::MissingRedirectLocation)?;
    let mut url = response
        .url()
        .join(location)
        .map_err(|_| BrowserError::InvalidRedirectLocation)?;
    url.set_fragment(None);
    if url.as_str().len() > MAX_URL || !url.username().is_empty() || url.password().is_some() {
        return Err(BrowserError::InvalidRedirectLocation);
    }
    if url.origin() != response.url().origin() {
        return Err(BrowserError::CrossOrigin);
    }
    Ok(url)
}

// A single clock covers every worker and every hop, including robots.txt.
struct Pace {
    last: Option<Instant>,
    delay: Duration,
}

impl Pace {
    async fn wait(&mut self) {
        if let Some(last) = self.last {
            sleep_until(last + self.delay).await;
        }
        self.last = Some(Instant::now());
    }
}

async fn permissions(
    network: &Network,
    seed: &Url,
    pace: &mut Pace,
) -> Result<(u16, Robots), BrowserError> {
    let mut url = seed
        .join("/robots.txt")
        .map_err(|_| BrowserError::InvalidNavigationTarget)?;
    for _ in 0..=5 {
        pace.wait().await;
        let response = network.crawl_get(seed, &url).await?;
        let status = response.status();
        if is_redirect(status) {
            url = redirect(&response)?;
            continue;
        }
        let rules = match status {
            StatusCode::NOT_FOUND | StatusCode::GONE => Robots::default(),
            StatusCode::OK | StatusCode::NO_CONTENT => {
                let text = read_bounded_body(response, false).await?;
                Robots::parse(&text)?
            }
            _ => {
                return Err(BrowserError::Http(format!(
                    "robots.txt returned HTTP {}",
                    status.as_u16()
                )))
            }
        };
        pace.delay = pace.delay.max(rules.delay);
        return Ok((status.as_u16(), rules));
    }
    Err(BrowserError::TooManyRedirects)
}

#[derive(Default)]
struct Discovery {
    links: Vec<Url>,
    redirect: bool,
    truncated: bool,
}

async fn visit(
    network: &Network,
    seed: &Url,
    url: Url,
    page: &mut CrawledPage,
    follow_links: bool,
) -> Result<Discovery, BrowserError> {
    let response = network.crawl_get(seed, &url).await?;
    let status = response.status();
    page.status = Some(status.as_u16());
    if is_redirect(status) {
        return Ok(Discovery {
            links: vec![redirect(&response)?],
            redirect: true,
            truncated: false,
        });
    }
    if !status.is_success() {
        page.error = Some("http_status");
        return Ok(Discovery::default());
    }
    if let Some(value) = response.headers().get(header::CONTENT_TYPE) {
        let media = value
            .to_str()
            .unwrap_or_default()
            .split(';')
            .next()
            .unwrap_or_default()
            .trim();
        if !media.eq_ignore_ascii_case("text/html")
            && !media.eq_ignore_ascii_case("application/xhtml+xml")
        {
            page.error = Some("not_html");
            return Ok(Discovery::default());
        }
    }
    let html = read_bounded_body(response, true).await?;
    let dom = Dom::new(url, status.as_u16(), &html, 0).map_err(BrowserError::Document)?;
    let snapshot = dom.snapshot();
    page.title = snapshot.title;
    page.text = snapshot.text;
    let mut found = Discovery::default();
    if follow_links {
        for (index, href) in dom.crawl_links().enumerate() {
            if index == MAX_LINKS {
                found.truncated = true;
                break;
            }
            let Ok(mut next) = dom.resolve_url(href) else {
                continue;
            };
            next.set_fragment(None);
            if next.origin() == seed.origin()
                && next.username().is_empty()
                && next.password().is_none()
                && next.as_str().len() <= MAX_URL
            {
                found.links.push(next);
            }
        }
    }
    Ok(found)
}

/// Crawl one origin in bounded breadth-first batches, following the first
/// 256 eligible anchors per document. Fragments are ignored. Redirects, errors
/// and non-HTML responses count toward the page limit. The robots.txt lookup
/// is separate, with up to five same-origin redirects. Only a missing or gone
/// robots.txt permits crawling without rules. A denied seed makes no page GET.
pub async fn crawl(
    seed: &str,
    policy: NetworkPolicy,
    options: CrawlOptions,
) -> Result<CrawlReport, BrowserError> {
    if !(1..=100).contains(&options.max_pages)
        || options.max_depth > 10
        || !(1..=8).contains(&options.concurrency)
        || options.delay_ms > 60_000
    {
        return Err(invalid(
            "expected 1–100 pages, depth 0–10, concurrency 1–8 and delay 0–60000 ms",
        ));
    }
    let mut seed = policy.parse_url(seed)?;
    seed.set_fragment(None);
    if seed.as_str().len() > MAX_URL {
        return Err(BrowserError::InvalidNavigationTarget);
    }
    let network = Network::new(policy);
    let mut pace = Pace {
        last: None,
        delay: Duration::from_millis(options.delay_ms),
    };
    let (robots_status, rules) = permissions(&network, &seed, &mut pace).await?;
    let mut report = CrawlReport {
        robots_status,
        delay_ms: pace.delay.as_millis() as u64,
        blocked: 0,
        truncated: false,
        pages: Vec::new(),
    };
    if !rules.allows(&seed) {
        report.blocked = 1;
        return Ok(report);
    }
    let mut seen = HashSet::from([seed.clone()]);
    let mut queue = VecDeque::from([(seed.clone(), 0usize)]);
    while let Some((_, depth)) = queue.front() {
        let depth = *depth;
        let mut batch = JoinSet::new();
        while batch.len() < options.concurrency && queue.front().is_some_and(|(_, d)| *d == depth) {
            let (url, _) = queue.pop_front().unwrap();
            let (network, origin) = (network.clone(), seed.clone());
            let index = batch.len();
            pace.wait().await;
            batch.spawn(async move {
                let mut page = CrawledPage {
                    url: redact_url(&url),
                    depth,
                    status: None,
                    title: String::new(),
                    text: String::new(),
                    error: None,
                };
                let found = visit(&network, &origin, url, &mut page, depth < options.max_depth)
                    .await
                    .unwrap_or_else(|err| {
                        page.error = Some(match err {
                            BrowserError::CrossOrigin => "cross_origin_redirect",
                            BrowserError::ResponseTooLarge => "response_too_large",
                            BrowserError::Document(_) => "document",
                            BrowserError::Timeout => "timeout",
                            _ => "request_failed",
                        });
                        Discovery::default()
                    });
                (index, page, found)
            });
        }
        // The fastest response must not monopolize the remaining link budget.
        let mut results = Vec::new();
        while let Some(result) = batch.join_next().await {
            results.push(result.map_err(|_| invalid("crawl worker failed"))?);
        }
        results.sort_by_key(|r| r.0);
        for (_, page, found) in results {
            report.pages.push(page);
            report.truncated |= found.truncated;
            for link in found.links {
                if seen.contains(&link) {
                    continue;
                }
                if seen.len() >= options.max_pages {
                    report.truncated = true;
                    break;
                }
                if !rules.allows(&link) {
                    report.blocked += 1;
                    continue;
                }
                seen.insert(link.clone());
                if found.redirect {
                    queue.push_front((link, depth));
                } else {
                    queue.push_back((link, depth + 1));
                }
            }
        }
    }
    Ok(report)
}
