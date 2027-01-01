//! Bounded, anonymous same-origin crawling. Static by default. Scripted pages
//! share the crawler's request limits, never its neighbors' browser state.
mod button;
pub use button::{crawl_with_button, ButtonReport};
mod checkpoint;
mod export;
mod fingerprints;
mod journal;
mod observation;
pub use export::ExportFormat;
pub use fingerprints::{Change, Fingerprint, FingerprintReport};
#[cfg(test)]
mod map_tests;
mod maps;
#[cfg(test)]
mod module_recovery_tests;
mod pacing;
mod paths;
#[cfg(test)]
mod script_budget_tests;
use pacing::Pace;
pub use pacing::PacingStats;
mod robots;
mod sitemap;
mod structured;
pub use maps::SitemapStats;
pub use structured::{DataBlock, DataFormat, SchemaOrg, StructuredOptions, StructuredPage};
#[cfg(test)]
mod tests;

use crate::{
    browser::{Browser, BrowserError},
    document::{Dom, Overview},
    network::{is_redirect, read_bounded_body, Network},
    security::{redact_url, NetworkPolicy},
};
use checkpoint::{Frontier, Job};
use reqwest::{header, Response, StatusCode};
use robots::Robots;
use serde::{Deserialize, Serialize};
use std::{
    collections::BTreeMap,
    path::PathBuf,
    sync::{
        atomic::{AtomicUsize, Ordering},
        Arc,
    },
    time::Duration,
};
use tokio::{
    sync::{Mutex as AsyncMutex, OwnedSemaphorePermit, Semaphore},
    task::JoinSet,
    time::{sleep_until, Instant},
};
use url::Url;

const MAX_URL: usize = 4096;
const MAX_LINKS: usize = 256;
const MAX_RELATIONS: usize = 16;
const MAX_PAGES: usize = 100;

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

/// Optional features for [crawl_with]. Without these the crawl stays static.
#[derive(Clone, Debug, Default)]
pub struct CrawlSettings {
    /// Restrict all requests after the initial robots lookup to a path subtree.
    pub path_prefix: Option<String>,
    /// Require an explicit successful robots response even when the file is absent.
    pub require_robots: bool,
    /// Slow all requests to this origin on a 429 or 503 response.
    pub adaptive: bool,
    /// Discover sitemap pages when committing the first successful depth-zero HTML page.
    pub sitemaps: bool,
    /// Prioritize explicit rel=next destinations within the ordinary queue.
    pub pagination: bool,
    /// Add a single non-conflicting canonical link as a new candidate.
    pub canonical: bool,
    /// Include the engine's bounded, structured preview for each HTML page.
    pub overview: bool,
    /// Read article, tables and JSON metadata. No metadata requests are made.
    pub structured: Option<StructuredOptions>,
    /// Accept-Language for documents and scripts, also used by navigator.language.
    pub language: Option<String>,
    /// Read ordered, bounded element texts in the same revision as the links.
    pub extract: Option<CrawlExtraction>,
    /// Continue after recoverable script and startup listener failures, with explicit counters.
    pub recover_scripts: bool,
    /// Per-document script slots (1–256, default 64). Separate from the shared GET budget.
    pub max_scripts: Option<usize>,
    /// Execute JS in a fresh, anonymous tab for each HTML document.
    pub javascript: Option<ScriptOptions>,
    /// Additional attempts per document URL on a transient GET failure (0–3).
    /// Each attempt consumes one page from the invocation's global budget.
    pub retries: u8,
    /// Save a new immutable queue file after every committed document attempt.
    pub checkpoint: Option<PathBuf>,
    /// Stream committed records beside the checkpoint. Requires a new directory.
    pub export: Option<ExportFormat>,
    /// Hash successful HTML documents and save the completed manifest alongside the export.
    pub fingerprints: bool,
    /// Compare against a trusted prior manifest. Implies fingerprints.
    pub incremental: Option<PathBuf>,
    /// Omit unchanged documents from the export only.
    pub changed_only: bool,
    /// Read one trusted queue file from an earlier invocation.
    pub resume: Option<PathBuf>,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
struct Relations {
    pagination: bool,
    canonical: bool,
}

impl CrawlSettings {
    fn track_content(&self) -> bool {
        self.fingerprints || self.incremental.is_some()
    }

    fn relations(&self) -> Option<Relations> {
        (self.pagination || self.canonical).then_some(Relations {
            pagination: self.pagination,
            canonical: self.canonical,
        })
    }
}

#[derive(Clone, Debug)]
pub struct CrawlExtraction {
    pub selector: String,
    /// One to 100 matches per HTML document.
    pub limit: usize,
    /// Also read the original response before running any script.
    pub compare_static: bool,
}

// Share only the compiled selector within this crawl. Every read still
// traverses its own DOM, including the control and the ready revision.
struct PreparedExtraction {
    selector: scraper::Selector,
    limit: usize,
    compare_static: bool,
}

impl PreparedExtraction {
    fn texts(&self, dom: &Dom) -> Vec<String> {
        dom.extract_texts(&self.selector, self.limit)
    }
}

/// Incomplete script execution. No source URLs, text or stack traces.
#[derive(Clone, Debug, Default, Serialize)]
pub struct ScriptIssues {
    pub blocked_sources: usize,
    pub failed_sources: usize,
    pub exceptions: usize,
}

/// A static control from the exact response used to create the live document.
#[derive(Debug, Serialize)]
pub struct StaticControl {
    pub texts: Vec<String>,
    /// Eligible candidates before network fetches, capped at the script limit plus one.
    pub script_candidates: usize,
    /// Distinguish initialization failures from subsequent readiness failures.
    pub initialized: bool,
}

#[derive(Clone, Debug)]
pub struct ScriptOptions {
    /// Maximum total GETs by page scripts, including assets and redirect hops.
    pub max_subrequests: usize,
    /// Required DOM and network quiet interval before collecting links.
    pub idle_ms: u64,
    /// Optional CSS selector required in addition to the quiet interval.
    pub wait_for: Option<String>,
}

impl Default for ScriptOptions {
    fn default() -> Self {
        Self {
            max_subrequests: 32,
            idle_ms: 150,
            wait_for: None,
        }
    }
}

#[derive(Debug, Serialize)]
pub struct ScriptStats {
    /// Only emitted for a nondefault per-document limit.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub max_scripts: Option<usize>,
    pub subrequests: usize,
    pub blocked_by_robots: usize,
    pub over_budget: usize,
}

#[derive(Debug, Serialize)]
pub struct Progress {
    pub pending: usize,
    pub skipped_queries: usize,
    /// Last complete queue file in the requested directory, if written.
    pub last_checkpoint: Option<String>,
}

#[derive(Debug, Serialize)]
pub struct CrawlReport {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub pacing: Option<PacingStats>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub fingerprints: Option<FingerprintReport>,
    pub robots_status: u16,
    pub delay_ms: u64,
    /// Number of candidates skipped by robots.txt.
    pub blocked: usize,
    /// Same-origin document, sitemap and script candidates outside the path scope.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub skipped_by_prefix: Option<usize>,
    /// A page or per-document link limit cut short discovery.
    pub truncated: bool,
    /// Final outcomes, at most one per distinct destination.
    pub pages: Vec<CrawledPage>,
    /// Transient attempts put back on the queue. They also consume max_pages.
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub retry_failures: Vec<CrawledPage>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub javascript: Option<ScriptStats>,
    /// Extra anonymous sitemap GETs, independent of the page and script budgets.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub sitemaps: Option<SitemapStats>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub progress: Option<Progress>,
}

#[derive(Debug, Serialize)]
pub struct CrawledPage {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub fingerprint: Option<Fingerprint>,
    pub url: String,
    pub depth: usize,
    /// One-based attempt number for this URL, retained across checkpoints.
    #[serde(skip_serializing_if = "is_first_attempt")]
    pub attempt: u8,
    pub status: Option<u16>,
    #[serde(skip_serializing_if = "String::is_empty")]
    pub title: String,
    /// The same bounded visible-text preview as a browser snapshot.
    #[serde(skip_serializing_if = "String::is_empty")]
    pub text: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub overview: Option<Overview>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub structured: Option<StructuredPage>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub texts: Option<Vec<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub control: Option<StaticControl>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub script_issues: Option<ScriptIssues>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<&'static str>,
}

fn is_first_attempt(attempt: &u8) -> bool {
    *attempt == 1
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
    if url.scheme() != response.url().scheme() || url.origin() != response.url().origin() {
        return Err(BrowserError::CrossOrigin);
    }
    Ok(url)
}

// Waiting for the next start holds a slot. Return it after the body is
// consumed and *before* executing scripts, even at concurrency one.
pub(crate) struct Access {
    observation: Option<observation::Gate>,
    button: Option<Arc<button::Plan>>,
    track_content: bool,
    relations: Option<Relations>,
    recover_scripts: bool,
    pub(crate) script_limit: usize,
    origin: url::Origin,
    path_prefix: Option<String>,
    outside: AtomicUsize,
    overview: bool,
    structured: Option<StructuredOptions>,
    extract: Option<PreparedExtraction>,
    rules: Robots,
    pace: AsyncMutex<Pace>,
    slots: Arc<Semaphore>,
    scripts: Option<ScriptOptions>,
    requests: AtomicUsize,
    denied: AtomicUsize,
    excess: AtomicUsize,
}

impl Access {
    pub(crate) fn compares_static(&self) -> bool {
        self.extract.as_ref().is_some_and(|e| e.compare_static)
    }

    fn allows_path(&self, url: &Url) -> bool {
        if paths::allows(self.path_prefix.as_deref(), url) {
            return true;
        }
        self.outside.fetch_add(1, Ordering::Relaxed);
        false
    }

    pub(crate) async fn observe(&self, response: &Response) {
        self.pace.lock().await.observe(response);
    }

    async fn start(&self) -> Result<OwnedSemaphorePermit, BrowserError> {
        let permit = self
            .slots
            .clone()
            .acquire_owned()
            .await
            .map_err(|_| BrowserError::Timeout)?;
        loop {
            // Release the clock before sleeping. Another response may extend
            // the delay while one or more requests are waiting for a turn.
            let until = self.pace.lock().await.reserve()?;
            match until {
                Some(time) => sleep_until(time).await,
                None => return Ok(permit),
            }
        }
    }

    pub(crate) async fn subrequest(&self, url: &Url) -> Result<OwnedSemaphorePermit, BrowserError> {
        if url.origin() != self.origin || url.as_str().len() > MAX_URL || !self.allows_path(url) {
            return Err(BrowserError::InvalidNavigationTarget);
        }
        if !self.rules.allows(url) {
            self.denied.fetch_add(1, Ordering::Relaxed);
            return Err(BrowserError::InvalidNavigationTarget);
        }
        let limit = self.scripts.as_ref().map_or(0, |js| js.max_subrequests);
        if self
            .requests
            .try_update(Ordering::Relaxed, Ordering::Relaxed, |count| {
                (count < limit).then_some(count + 1)
            })
            .is_err()
        {
            self.excess.fetch_add(1, Ordering::Relaxed);
            return Err(BrowserError::InvalidNavigationTarget);
        }
        self.start().await
    }
}

async fn permissions(
    network: &Network,
    seed: &Url,
    pace: &mut Pace,
    settings: &CrawlSettings,
) -> Result<(u16, Robots), BrowserError> {
    let mut url = seed
        .join("/robots.txt")
        .map_err(|_| BrowserError::InvalidNavigationTarget)?;
    for _ in 0..=5 {
        while let Some(time) = pace.reserve()? {
            sleep_until(time).await;
        }
        let response = network.crawl_get(&seed.origin(), &url).await?;
        let status = response.status();
        if is_redirect(status) {
            url = redirect(&response)?;
            if !paths::allows(settings.path_prefix.as_deref(), &url) {
                return Err(invalid("robots.txt redirect outside crawl path prefix"));
            }
            continue;
        }
        let rules = match status {
            StatusCode::NOT_FOUND | StatusCode::GONE if !settings.require_robots => {
                Robots::default()
            }
            StatusCode::OK | StatusCode::NO_CONTENT => {
                let text = read_bounded_body(response, false).await?;
                Robots::parse(&text, settings.sitemaps)?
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
    fingerprint: Option<String>,
    links: Vec<Url>,
    html: bool,
    redirect: bool,
    truncated: bool,
    retry_after_ms: Option<u64>,
}

fn retry_after_ms(status: StatusCode, headers: &header::HeaderMap) -> Option<u64> {
    if !matches!(status.as_u16(), 408 | 429 | 500 | 502 | 503 | 504) {
        return None;
    }
    // Never shorten a server's requested delay. Decline to retry ambiguous
    // values, HTTP dates and waits longer than the crawler's 60-second cap.
    let mut values = headers.get_all(header::RETRY_AFTER).iter();
    let Some(value) = values.next() else {
        return Some(0);
    };
    let seconds = value.to_str().ok()?.trim();
    if values.next().is_some() || !seconds.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    let seconds = seconds.parse::<u64>().ok()?;
    (seconds <= 60).then(|| seconds * 1000)
}

async fn visit(
    network: &Network,
    access: &Arc<Access>,
    permit: OwnedSemaphorePermit,
    url: Url,
    page: &mut CrawledPage,
    follow_links: bool,
) -> Result<Discovery, BrowserError> {
    let mut response = match network.crawl_get(&access.origin, &url).await {
        Err(BrowserError::Timeout) => {
            // Only timeouts before the document headers. Never replay script
            // execution, subrequests or a readiness wait that timed out.
            page.error = Some("timeout");
            return Ok(Discovery {
                retry_after_ms: Some(0),
                ..Discovery::default()
            });
        }
        result => result?,
    };
    let status = response.status();
    access.observe(&response).await;
    page.status = Some(status.as_u16());
    if is_redirect(status) {
        return Ok(Discovery {
            links: vec![redirect(&response)?],
            redirect: true,
            ..Discovery::default()
        });
    }
    if !status.is_success() {
        page.error = Some("http_status");
        return Ok(Discovery {
            retry_after_ms: retry_after_ms(status, response.headers()),
            ..Discovery::default()
        });
    }
    if let Some(value) = response.headers().get(header::CONTENT_TYPE) {
        let media = value
            .to_str()
            .unwrap_or_default()
            .split(';')
            .next()
            .unwrap_or_default()
            .trim();
        if let (Some(options), Some(format)) = (&access.structured, DataFormat::parse(media)) {
            let body = crate::network::read_bounded_bytes(&mut response).await?;
            drop(permit);
            page.structured = Some(options.document(format, &body));
            return Ok(Discovery::default());
        }
        if !media.eq_ignore_ascii_case("text/html")
            && !media.eq_ignore_ascii_case("application/xhtml+xml")
        {
            page.error = Some("not_html");
            return Ok(Discovery::default());
        }
    }
    let content = crate::content_policy::Policy::from_headers(response.headers());
    let html = read_bounded_body(response, true).await?;
    drop(permit);
    if let Some(js) = &access.scripts {
        let mut excluded = false;
        if let Some(extraction) = access.extract.as_ref().filter(|e| e.compare_static) {
            // Drop the control tree before constructing the script runtime.
            // Both reads use one response, one set of headers and one request.
            let mut dom =
                Dom::new(url.clone(), status.as_u16(), &html, 0).map_err(BrowserError::Document)?;
            dom.apply_policy(content.clone());
            let (script_candidates, blocked) = dom.script_candidates(access.script_limit);
            page.control = Some(StaticControl {
                texts: extraction.texts(&dom),
                script_candidates,
                initialized: false,
            });
            excluded = blocked;
            if blocked && access.button.is_some() {
                return Err(invalid("script excluded by document policy"));
            }
        }
        let mut page_network = network.for_crawl(access.clone());
        let issues = access
            .recover_scripts
            .then(|| Arc::new(std::sync::Mutex::new(ScriptIssues::default())));
        page_network.script_issues = issues.clone();
        let pending_rejections =
            (issues.is_some() && access.compares_static()).then(|| Arc::new(AtomicUsize::new(0)));
        page_network.pending_rejections = pending_rejections.clone();
        if excluded {
            crate::script::SourceIssue::Blocked.record(&page_network);
        }
        let loaded = Browser::from_crawl(
            page_network,
            crate::network::ResponseBody {
                url,
                status: status.as_u16(),
                body: html,
                content,
                redirects: Vec::new(),
            },
        )
        .await;
        let snapshot_issues = || issues.as_ref().map(|counts| counts.lock().unwrap().clone());
        let mut tab = loaded.inspect_err(|_| page.script_issues = snapshot_issues())?;
        if let Some(control) = &mut page.control {
            control.initialized = true;
        }
        let ready = tab
            .wait_for(
                js.wait_for.as_deref(),
                None,
                Some(Duration::from_millis(js.idle_ms)),
                Duration::from_secs(10),
            )
            .await
            .inspect_err(|_| page.script_issues = snapshot_issues())?;
        let ready = if let Some(plan) = &access.button {
            plan.activate(access, &mut tab, ready.revision, page)
                .await?
        } else {
            ready
        };
        // Use one revision for the content and its discovered links.
        let (found, texts, overview, structured) =
            tab.read_page(0, Some(ready.revision), |dom| {
                // A late script can postpone load until after initialization.
                // Collect its counters in the same turn as the extracted text.
                page.script_issues = snapshot_issues();
                // A catch can be installed in a later microtask or timer. Count only
                // rejections still outstanding at the read, without consuming the
                // recovery budget while the page is running.
                if let (Some(counts), Some(pending)) =
                    (&mut page.script_issues, &pending_rejections)
                {
                    counts.exceptions = counts
                        .exceptions
                        .saturating_add(pending.load(Ordering::Relaxed))
                        .min(64);
                }
                if let Some(plan) = &access.button {
                    plan.check_route(dom)?;
                }
                Ok((
                    discover(dom, access, follow_links, &ready.title),
                    access
                        .extract
                        .as_ref()
                        .map(|extraction| extraction.texts(dom)),
                    access.overview.then(|| dom.overview()).transpose()?,
                    access.structured.as_ref().map(|mode| mode.html(dom)),
                ))
            })?;
        if let Some(gate) = &access.observation {
            // Dropping the tab cancels queued work and joins its script thread.
            drop(tab);
            gate.verify(access.requests.load(Ordering::Relaxed))?;
        }
        page.title = ready.title;
        page.text = ready.text;
        page.texts = texts;
        page.overview = overview;
        page.structured = structured;
        return Ok(found);
    }
    let mut dom = Dom::new(url, status.as_u16(), html, 0).map_err(BrowserError::Document)?;
    dom.apply_policy(content);
    let snapshot = dom.snapshot();
    page.title = snapshot.title;
    page.text = snapshot.text;
    if let Some(extraction) = &access.extract {
        page.texts = Some(extraction.texts(&dom));
    }
    if access.overview {
        page.overview = Some(dom.overview().map_err(BrowserError::Document)?);
    }
    page.structured = access.structured.as_ref().map(|mode| mode.html(&dom));
    Ok(discover(&dom, access, follow_links, &page.title))
}

fn discover(dom: &Dom, access: &Access, follow_links: bool, title: &str) -> Discovery {
    let mut found = Discovery {
        html: true,
        fingerprint: access
            .track_content
            .then(|| fingerprints::content(dom, title)),
        ..Discovery::default()
    };
    if !follow_links {
        return found;
    }
    let resolve = |href: &str| {
        let mut url = dom.resolve_url(href).ok()?;
        url.set_fragment(None);
        eligible(&url, &access.origin).then_some(url)
    };
    let mut canonical = None;
    let mut conflict = false;
    if let Some(mode) = access.relations {
        // Scan explicit hints independently so page navigation at the end of
        // a long list can compete for a slot. Keep the final page cap intact.
        for (index, hint) in dom
            .crawl_relations(mode.pagination, mode.canonical)
            .enumerate()
        {
            if index == MAX_RELATIONS {
                found.truncated = true;
                conflict = true;
                break;
            }
            let Some(url) = resolve(hint.href).filter(|_| !hint.href.trim().is_empty()) else {
                conflict |= hint.canonical;
                continue;
            };
            if hint.canonical {
                conflict |= canonical.as_ref().is_some_and(|previous| previous != &url);
                canonical = Some(url.clone());
            }
            if hint.next && !found.links.contains(&url) {
                found.links.push(url);
            }
        }
    }
    let prioritized = found.links.len();
    for (index, href) in dom.crawl_links().enumerate() {
        if index == MAX_LINKS {
            found.truncated = true;
            break;
        }
        if let Some(url) = resolve(href) {
            if !found.links[..prioritized].contains(&url) {
                found.links.push(url);
            }
        }
    }
    // A canonical is a hint only. Never replace a request URL, merge two
    // documents or discard an ordinary link on the strength of metadata.
    if let Some(url) = canonical.filter(|url| !conflict && !found.links.contains(url)) {
        found.links.push(url);
    }
    if found.links.len() > MAX_LINKS {
        found.truncated = true;
        found.links.truncate(MAX_LINKS);
    }
    found
}

fn eligible(url: &Url, origin: &url::Origin) -> bool {
    matches!(url.scheme(), "http" | "https")
        && url.origin() == *origin
        && url.username().is_empty()
        && url.password().is_none()
        && url.as_str().len() <= MAX_URL
}

fn queue_redirect(frontier: &mut Frontier, job: Job) {
    // A checkpoint can end with a redirect while a sibling is in flight.
    // Resumable queues keep those peers ahead of the redirect destination.
    let at = if frontier.resumable() {
        frontier
            .queue
            .iter()
            .take_while(|peer| peer.depth == job.depth)
            .count()
    } else {
        0
    };
    frontier.queue.insert(at, job);
}

fn enqueue_links(
    found: Discovery,
    depth: usize,
    access: &Access,
    frontier: &mut Frontier,
    report: &mut CrawlReport,
) -> bool {
    let mut truncated = found.truncated;
    for link in found.links {
        if !access.allows_path(&link) {
            continue;
        }
        if frontier.seen.contains(&link) {
            // An earlier sibling may have linked to the same destination one
            // level deeper. Move only an unattempted job, even at capacity.
            if found.redirect {
                if let Some(index) = frontier
                    .queue
                    .iter()
                    .position(|job| job.depth > depth && job.attempt == 1 && job.url == link)
                {
                    let mut job = frontier.queue.remove(index).expect("queued destination");
                    job.depth = depth;
                    queue_redirect(frontier, job);
                }
            }
            continue;
        }
        if frontier.seen.len() >= frontier.limit {
            truncated = true;
            break;
        }
        if !access.rules.allows(&link) {
            report.blocked += 1;
            continue;
        }
        if frontier.resumable() && link.query().is_some() {
            frontier.skipped_queries += 1;
            truncated = true;
            continue;
        }
        frontier.seen.insert(link.clone());
        if found.redirect {
            queue_redirect(frontier, Job::first(link, depth));
        } else {
            frontier.queue.push_back(Job::first(link, depth + 1));
        }
    }
    report.truncated |= truncated;
    truncated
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
    crawl_with(seed, policy, options, CrawlSettings::default()).await
}

/// Opt in to JavaScript, retries and checkpoints. When saving a queue, max_pages
/// is a per-run limit. At most 100 distinct page URLs can enter one queue.
pub async fn crawl_with(
    seed: &str,
    policy: NetworkPolicy,
    options: CrawlOptions,
    settings: CrawlSettings,
) -> Result<CrawlReport, BrowserError> {
    run_crawl(seed, policy, options, settings, None).await
}

async fn run_crawl(
    seed: &str,
    policy: NetworkPolicy,
    options: CrawlOptions,
    mut settings: CrawlSettings,
    button: Option<Arc<button::Plan>>,
) -> Result<CrawlReport, BrowserError> {
    if !(1..=MAX_PAGES).contains(&options.max_pages)
        || options.max_depth > 10
        || !(1..=8).contains(&options.concurrency)
        || options.delay_ms > 60_000
    {
        return Err(invalid(
            "expected 1–100 pages, depth 0–10, concurrency 1–8 and delay 0–60000 ms",
        ));
    }
    if settings.retries > 3 {
        return Err(invalid("expected 0–3 retries per document URL"));
    }
    if settings.sitemaps && options.max_depth == 0 {
        return Err(invalid(
            "sitemap discovery requires a depth of at least one",
        ));
    }
    let extract = if let Some(extraction) = &settings.extract {
        if !(1..=100).contains(&extraction.limit) {
            return Err(invalid("expected 1–100 extracted elements per page"));
        }
        if extraction.compare_static && settings.javascript.is_none() {
            return Err(invalid("static comparison requires JavaScript"));
        }
        Some(PreparedExtraction {
            selector: crate::document::selector(&extraction.selector)
                .map_err(BrowserError::InvalidSelector)?,
            limit: extraction.limit,
            compare_static: extraction.compare_static,
        })
    } else {
        None
    };
    if settings.recover_scripts && settings.javascript.is_none() {
        return Err(invalid("script recovery requires JavaScript"));
    }
    if settings.max_scripts.is_some() && settings.javascript.is_none() {
        return Err(invalid("a script limit requires JavaScript"));
    }
    let script_limit = settings
        .max_scripts
        .unwrap_or(crate::script::DEFAULT_SCRIPT_LIMIT);
    if !(1..=256).contains(&script_limit) {
        return Err(invalid("expected max_scripts between 1 and 256"));
    }
    let mut seed = policy.parse_url(seed)?;
    seed.set_fragment(None);
    if seed.as_str().len() > MAX_URL {
        return Err(BrowserError::InvalidNavigationTarget);
    }
    if let Some(prefix) = &mut settings.path_prefix {
        *prefix = paths::normalize(prefix).ok_or_else(|| invalid("invalid crawl path prefix"))?;
        if !paths::allows(Some(prefix), &seed) {
            return Err(invalid("seed outside crawl path prefix"));
        }
    }
    if let Some(js) = &settings.javascript {
        if js.max_subrequests > 128 || !(1..=5000).contains(&js.idle_ms) {
            return Err(invalid(
                "expected 0–128 subrequests and idle_ms between 1 and 5000",
            ));
        }
        if let Some(selector) = &js.wait_for {
            crate::document::selector(selector).map_err(BrowserError::InvalidSelector)?;
        }
    }
    let network =
        Network::new(policy).for_language(settings.language.as_deref().unwrap_or("en"))?;
    let mut frontier = Frontier::new(&seed, options, &settings)?;
    let mut pace = Pace::new(options.delay_ms, frontier.delay);
    let (robots_status, rules) = permissions(&network, &seed, &mut pace, &settings).await?;
    let mut report = CrawlReport {
        pacing: None,
        fingerprints: None,
        robots_status,
        delay_ms: pace.delay.as_millis() as u64,
        blocked: 0,
        skipped_by_prefix: settings.path_prefix.as_ref().map(|_| 0),
        truncated: false,
        pages: Vec::new(),
        retry_failures: Vec::new(),
        javascript: None,
        sitemaps: settings.sitemaps.then(SitemapStats::default),
        progress: None,
    };
    if !rules.allows(&seed) {
        report.blocked = 1;
        return Ok(report);
    }
    let access = Arc::new(Access {
        observation: button.as_ref().map(|_| observation::new()),
        button,
        track_content: settings.track_content(),
        relations: settings.relations(),
        recover_scripts: settings.recover_scripts,
        script_limit,
        origin: seed.origin(),
        path_prefix: settings.path_prefix,
        outside: AtomicUsize::new(0),
        overview: settings.overview,
        structured: settings.structured,
        extract,
        rules,
        pace: AsyncMutex::new(pace),
        slots: Arc::new(Semaphore::new(options.concurrency)),
        scripts: settings.javascript,
        requests: AtomicUsize::new(0),
        denied: AtomicUsize::new(0),
        excess: AtomicUsize::new(0),
    });
    // Old permissions never transfer to a resumed invocation.
    let queued = frontier.queue.len();
    frontier.queue.retain(|job| access.rules.allows(&job.url));
    report.blocked += queued - frontier.queue.len();
    frontier.skip_denied(queued - frontier.queue.len());
    let mut maps_pending = settings.sitemaps;
    while let Some(first) = frontier.queue.front() {
        let spent = report.pages.len() + report.retry_failures.len();
        if spent == options.max_pages {
            report.truncated = true;
            break;
        }
        let depth = first.depth;
        let mut batch = JoinSet::new();
        // Keep uncommitted work in the saved queue, even while in flight.
        for (index, job) in frontier
            .queue
            .iter()
            .take(options.concurrency.min(options.max_pages - spent))
            .take_while(|job| job.depth == depth)
            .cloned()
            .enumerate()
        {
            let (network, access) = (network.clone(), access.clone());
            batch.spawn(async move {
                if job.wait_ms != 0 {
                    tokio::time::sleep(Duration::from_millis(job.wait_ms)).await;
                }
                let permit = access.start().await?;
                let mut page = CrawledPage {
                    fingerprint: None,
                    url: redact_url(&job.url),
                    depth,
                    attempt: job.attempt,
                    status: None,
                    title: String::new(),
                    text: String::new(),
                    overview: None,
                    structured: None,
                    texts: None,
                    control: None,
                    script_issues: None,
                    error: None,
                };
                let found = visit(
                    &network,
                    &access,
                    permit,
                    job.url.clone(),
                    &mut page,
                    depth < options.max_depth,
                )
                .await
                .unwrap_or_else(|err| {
                    page.error = Some(match err {
                        BrowserError::CrossOrigin => "cross_origin_redirect",
                        BrowserError::ResponseTooLarge => "response_too_large",
                        BrowserError::Document(_) => "document",
                        BrowserError::Script(_) => "javascript",
                        BrowserError::UnknownRevision => "page_changed",
                        BrowserError::Timeout => "timeout",
                        _ => "request_failed",
                    });
                    Discovery::default()
                });
                Ok::<_, BrowserError>((index, job, page, found))
            });
        }
        // Commit the ready prefix in discovery order. A slow sibling cannot
        // erase earlier progress or let a faster page take the link budget.
        let mut ready = BTreeMap::new();
        let mut next = 0;
        while let Some(result) = batch.join_next().await {
            let (index, job, page, found) =
                result.map_err(|_| invalid("crawl worker failed"))??;
            ready.insert(index, (job, page, found));
            while let Some((job, mut page, mut found)) = ready.remove(&next) {
                next += 1;
                frontier.queue.retain(|entry| entry.url != job.url);
                if let Some(delay) = found
                    .retry_after_ms
                    .filter(|_| job.attempt <= settings.retries)
                {
                    frontier.delay = access.pace.lock().await.save()?;
                    frontier.reschedule(job, delay);
                    report.retry_failures.push(page);
                } else {
                    let discover_maps = maps_pending && depth == 0 && found.html;
                    if access.track_content && page.error.is_none() {
                        if let Some(data) = &page.structured {
                            found.fingerprint =
                                fingerprints::projection(found.fingerprint.as_deref(), data)?;
                        }
                    }
                    let digest = found.fingerprint.take();
                    enqueue_links(found, depth, &access, &mut frontier, &mut report);
                    if discover_maps {
                        maps_pending = false;
                        // Save ordinary links and the extra destinations in one ordered commit.
                        let stats =
                            maps::discover(&network, &access, &mut frontier, &mut report).await;
                        report.truncated |= stats.truncated;
                        report.sitemaps = Some(stats);
                    }
                    // A page, script or map can request a pause beyond our cap.
                    // Refuse that result before making a new export row visible.
                    frontier.delay = access.pace.lock().await.save()?;
                    frontier.record(&mut page, digest)?;
                    report.pages.push(page);
                }
                frontier.save()?;
            }
        }
    }
    if access.scripts.is_some() {
        let over_budget = access.excess.load(Ordering::Relaxed);
        report.truncated |= over_budget > 0;
        report.javascript = Some(ScriptStats {
            max_scripts: (access.script_limit != crate::script::DEFAULT_SCRIPT_LIMIT)
                .then_some(access.script_limit),
            subrequests: access.requests.load(Ordering::Relaxed),
            blocked_by_robots: access.denied.load(Ordering::Relaxed),
            over_budget,
        });
    }
    if let Some(count) = &mut report.skipped_by_prefix {
        *count = access.outside.load(Ordering::Relaxed);
    }
    report.pacing = access.pace.lock().await.stats.take();
    report.fingerprints = frontier.finish_fingerprints()?;
    report.progress = frontier.progress();
    Ok(report)
}
