mod profile;
#[cfg(test)]
mod revalidation_tests;
pub use profile::StorageProfile;
use serde_json::{json, Value};
use std::{
    collections::VecDeque,
    sync::{
        atomic::{AtomicU64, Ordering},
        Arc, Mutex,
    },
    time::Duration,
};
use thiserror::Error;
use url::Url;

use crate::{
    content_policy::Destination,
    document::{
        self, ArticlePage, ControlPage, Dom, ExtractedElement, PageSnapshot, TablePage, TextPage,
    },
    network::{Network, Request, ResponseBody, MAX_RESPONSE_BYTES},
    script::{ActionResult, Kind, Script, SourceIssue, State, Stores},
    security::{NetworkPolicy, UrlPolicyError},
};

const NAVIGATION_TIMEOUT: Duration = Duration::from_secs(30);
// References must not become valid again after another tab or a reopened session navigates.
static NEXT_GENERATION: AtomicU64 = AtomicU64::new(1);

// A broker can split a connection over isolated processes. Keep references
// and revisions disjoint even when two children load identical first pages.
fn document_generation() -> Result<u64, BrowserError> {
    let local = NEXT_GENERATION.fetch_add(1, Ordering::Relaxed);
    let Some(slot) = std::env::var_os("DASHDOM_WORKER_SLOT") else {
        return Ok(local);
    };
    let slot = slot
        .to_str()
        .and_then(|s| s.parse::<std::num::NonZeroU16>().ok())
        .ok_or_else(|| BrowserError::Document("invalid worker slot".into()))?;
    let serial = (local - 1)
        .checked_mul(65536)
        .and_then(|n| n.checked_add(u64::from(slot.get())))
        .filter(|id| *id < 9_007_199_254)
        .ok_or_else(|| BrowserError::Document("worker revision limit reached".into()))?;
    Ok(serial)
}

#[derive(Debug, Error)]
pub enum BrowserError {
    #[error("profile unavailable, locked, mismatched or over budget")]
    Profile,
    #[error(transparent)]
    UrlPolicy(#[from] UrlPolicyError),
    #[error("DNS lookup failed: {0}")]
    Dns(String),
    #[error("HTTP request failed: {0}")]
    Http(String),
    #[error("redirect limit exceeded")]
    TooManyRedirects,
    #[error("origin client limit exceeded")]
    TooManyOrigins,
    #[error("response exceeded the {MAX_RESPONSE_BYTES} byte limit")]
    ResponseTooLarge,
    #[error("the current page has no links or content to inspect")]
    NoCurrentPage,
    #[error("there is no page in that direction in the navigation history")]
    NoHistoryEntry,
    #[error("navigation response did not include a redirect destination")]
    MissingRedirectLocation,
    #[error("navigation response has an invalid redirect destination")]
    InvalidRedirectLocation,
    #[error("navigation target is not an allowed HTML destination")]
    InvalidNavigationTarget,
    #[error("element reference is invalid or stale: {0}")]
    InvalidElementReference(String),
    #[error("CSS selector is invalid: {0}")]
    InvalidSelector(String),
    #[error("operation timed out")]
    Timeout,
    #[error("cross-origin script or form request blocked")]
    CrossOrigin,
    #[error("request blocked by document content policy")]
    ContentPolicy,
    #[error("script error: {0}")]
    Script(String),
    #[error("invalid document: {0}")]
    Document(String),
    #[error("revision unavailable, take a new snapshot")]
    UnknownRevision,
}

impl BrowserError {
    /// Stable categories for automated recovery. Never copy a page, URL,
    /// script exception or submitted value into this description.
    pub fn diagnostic(&self) -> Value {
        let (code, stage, hint) = match self {
            Self::Profile => ("profile","storage","Check profile settings and file permissions. A page action may have completed. Do not repeat it automatically."),
            Self::ContentPolicy => ("policy", "request", "Check the document content restrictions."),
            Self::UrlPolicy(_) | Self::CrossOrigin => (
                "policy",
                "request",
                "Check the destination and the page origin.",
            ),
            Self::Dns(_) => ("dns", "request", "Check the hostname and resolver."),
            Self::Http(_) => (
                "http",
                "request",
                "Check the server response before retrying.",
            ),
            Self::TooManyRedirects
            | Self::MissingRedirectLocation
            | Self::InvalidRedirectLocation => ("redirect", "request", "Check the redirect chain."),
            Self::ResponseTooLarge | Self::TooManyOrigins => {
                ("limit", "request", "Use a smaller page or fewer origins.")
            }
            Self::InvalidNavigationTarget => ("url", "navigation", "Check the destination URL."),
            Self::NoCurrentPage => ("no_page", "navigation", "Navigate in this session first."),
            Self::NoHistoryEntry => (
                "history",
                "navigation",
                "Keep the current history position.",
            ),
            Self::Timeout => ("timeout", "wait", "Check the selector and the time budget."),
            Self::Script(_) => (
                "javascript",
                "script",
                "Check module loading and supported web APIs.",
            ),
            Self::InvalidElementReference(_) | Self::UnknownRevision => (
                "stale_reference",
                "interaction",
                "Read the current snapshot and resolve the control again.",
            ),
            Self::InvalidSelector(_) => ("selector", "document", "Check the CSS selector."),
            Self::Document(_) => (
                "document",
                "document",
                "Check the requested operation and page limits.",
            ),
        };
        json!({"code":code,"stage":stage,"hint":hint})
    }
}

struct Page {
    state: Arc<State>,
    script: Option<Script>,
    redirects: Vec<crate::network::RedirectHop>,
}

/// Settings for an explicit navigation and the links, forms and history
/// visits that follow it in the same tab.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct NavigationOptions {
    /// Language tag for Accept-Language and navigator.language, such as ja-JP.
    pub language: String,
    /// Whether to fetch and run page scripts. Static controls work in either mode.
    pub javascript: bool,
}

impl Default for NavigationOptions {
    fn default() -> Self {
        Self {
            language: "en".to_owned(),
            javascript: true,
        }
    }
}

/// A reference denotes one node. A name is resolved afresh on the current page.
#[derive(Clone, Copy, Debug)]
pub enum ControlTarget<'a> {
    Reference(&'a str),
    Named { role: &'a str, name: &'a str },
}

/// A single keyboard gesture in the active tab. Printable text uses fill.
#[derive(Debug, Clone, Copy, serde::Serialize, serde::Deserialize, rmcp::schemars::JsonSchema)]
#[schemars(crate = "rmcp::schemars")]
pub enum Key {
    Enter,
    Space,
    Tab,
    #[serde(rename = "Shift+Tab")]
    ShiftTab,
    ArrowDown,
    ArrowUp,
    ArrowLeft,
    ArrowRight,
    Escape,
}

/// A DOM control action. DispatchEvent carries a name, never executable code.
#[derive(Debug, Clone, Copy, serde::Serialize, serde::Deserialize, rmcp::schemars::JsonSchema)]
#[schemars(crate = "rmcp::schemars")]
#[serde(rename_all = "snake_case")]
pub enum Interaction {
    Focus,
    Blur,
    SelectText,
    InsertText,
    Type,
    Backspace,
    Delete,
    ShiftDown,
    ShiftUp,
    DispatchEvent,
}

enum Gesture<'a> {
    Click,
    Link,
    Fill(&'a str),
    Select(&'a [String]),
    Press(Key),
    Interact(Interaction, Option<&'a str>),
}

enum Load {
    Navigate(NavigationOptions),
    Revalidate(NavigationOptions),
    Follow,
    History(usize, document::History),
}

/// A single isolated tab. Dropping it releases its document, VM and in-memory session.
pub struct Browser {
    network: Arc<Network>,
    validation: Option<Box<crate::network::StoredDocument>>,
    javascript: bool,
    stores: Arc<Mutex<Stores>>,
    page: Option<Page>,
    snapshots: Mutex<VecDeque<PageSnapshot>>,
    closed_history: document::History,
}

impl Browser {
    pub fn new(policy: NetworkPolicy) -> Self {
        Self::with_network(Network::new(policy))
    }

    fn with_network(network: Network) -> Self {
        Self {
            network: Arc::new(network),
            validation: None,
            javascript: true,
            stores: Arc::default(),
            page: None,
            snapshots: Mutex::default(),
            closed_history: document::History::default(),
        }
    }

    pub(crate) fn restrict_frame_origin(&mut self, origin: &str) -> Result<(), BrowserError> {
        if self.page.is_some() {
            return Err(BrowserError::ContentPolicy);
        }
        Arc::make_mut(&mut self.network).restrict_frame_origin(origin)
    }

    /// Loads a document with language en and page JavaScript enabled.
    /// Use [Self::wait] for content that depends on timers or network responses.
    pub async fn navigate(&mut self, address: &str) -> Result<PageSnapshot, BrowserError> {
        self.navigate_with_options(address, NavigationOptions::default())
            .await
    }

    /// Loads a document with the supplied tab settings. Failed navigations
    /// preserve the previous page and its settings.
    pub async fn navigate_with_options(
        &mut self,
        address: &str,
        options: NavigationOptions,
    ) -> Result<PageSnapshot, BrowserError> {
        self.load(Request::get(address), None, Load::Navigate(options))
            .await
    }

    /// Explicit static GET with conditional validation of the last eligible
    /// public document in this tab. Reusing a stored body requires a round trip.
    pub async fn navigate_static_revalidated(
        &mut self,
        address: &str,
        language: &str,
    ) -> Result<PageSnapshot, BrowserError> {
        let options = NavigationOptions {
            language: language.to_owned(),
            javascript: false,
        };
        self.load(Request::get(address), None, Load::Revalidate(options))
            .await
    }

    pub async fn go_back(&mut self) -> Result<PageSnapshot, BrowserError> {
        self.traverse(-1).await
    }

    pub async fn go_forward(&mut self) -> Result<PageSnapshot, BrowserError> {
        self.traverse(1).await
    }

    /// Read up to 50 redacted entries without exposing script state.
    pub fn navigation_history(&self) -> Result<Value, BrowserError> {
        self.read_page(0, None, |dom| Ok(dom.navigation_history()))
    }

    pub(crate) fn document_redirects(&self) -> Result<Value, BrowserError> {
        let page = self.page.as_ref().ok_or(BrowserError::NoCurrentPage)?;
        Ok(json!(page.redirects))
    }

    /// Visit an existing entry, or reload the current one with a checked GET.
    /// Never reconstruct a request from the redacted URLs returned to clients.
    pub(crate) async fn visit_history(
        &mut self,
        entry_id: Option<u64>,
        expected: Option<u64>,
    ) -> Result<(), BrowserError> {
        if self.page.is_none() {
            return Err(BrowserError::NoCurrentPage);
        }
        let (history, revision) = self.history();
        if expected.is_some_and(|value| value != revision) {
            return Err(BrowserError::UnknownRevision);
        }
        let delta = match entry_id {
            Some(id) => match history.delta(id).ok_or(BrowserError::NoHistoryEntry)? {
                0 => return Ok(()),
                delta => delta,
            },
            None => 0,
        };
        self.traverse_at(delta, history, revision).await?;
        Ok(())
    }

    fn history(&self) -> (document::History, u64) {
        self.page
            .as_ref()
            .map(|page| page.state.history())
            .unwrap_or_else(|| (self.closed_history.clone(), 0))
    }

    async fn traverse(&mut self, delta: i32) -> Result<PageSnapshot, BrowserError> {
        let (history, revision) = self.history();
        self.traverse_at(delta, history, revision).await
    }

    async fn traverse_at(
        &mut self,
        delta: i32,
        history: document::History,
        revision: u64,
    ) -> Result<PageSnapshot, BrowserError> {
        let (index, url, local) = history
            .target(delta as isize)
            .ok_or(BrowserError::NoHistoryEntry)?;
        if delta != 0 && local && self.page.is_some() {
            return self.route("traverse", delta, "", revision).await;
        }
        self.load(
            Request::get(url.as_str()),
            None,
            Load::History(index, history),
        )
        .await
    }

    async fn route(
        &self,
        op: &str,
        delta: i32,
        url: &str,
        revision: u64,
    ) -> Result<PageSnapshot, BrowserError> {
        let page = self.page.as_ref().ok_or(BrowserError::NoCurrentPage)?;
        if let Some(script) = &page.script {
            script
                .act(json!({"type":op, "delta":delta, "url":url}), revision)
                .await?;
        } else {
            page.state.route(op, delta, url, revision)?;
        }
        self.snapshot()
    }

    async fn load(
        &mut self,
        request: Request,
        source: Option<Url>,
        load: Load,
    ) -> Result<PageSnapshot, BrowserError> {
        let same_settings = match &load {
            Load::Follow => true,
            Load::Navigate(options) | Load::Revalidate(options) => {
                options.javascript == self.javascript && options.language == self.network.language
            }
            Load::History(..) => false,
        };
        if same_settings && !request.form && !request.post && request.url.contains('#') {
            self.validation = None;
            if let (Some(page), Ok(target)) = (&self.page, Url::parse(&request.url)) {
                let revision = page.state.read(|dom| {
                    (target[..url::Position::AfterQuery] == dom.url[..url::Position::AfterQuery])
                        .then_some(dom.revision)
                })?;
                if let Some(revision) = revision {
                    return self.route("fragment", 0, target.as_str(), revision).await;
                }
            }
        }
        // A document and its external scripts share a deadline. Each script
        // fetch must not restart a full navigation timeout.
        tokio::time::timeout(NAVIGATION_TIMEOUT, self.load_page(request, source, load))
            .await
            .map_err(|_| BrowserError::Timeout)?
    }

    async fn load_page(
        &mut self,
        request: Request,
        source: Option<Url>,
        load: Load,
    ) -> Result<PageSnapshot, BrowserError> {
        // Take the slot before the first await. Cancellation, ordinary navigation,
        // form submission, history traversal or any failure discards the entry.
        let mut entry = self.validation.take();
        let (network, javascript) = match &load {
            Load::Navigate(options) | Load::Revalidate(options) => {
                let network = if options.language == self.network.language {
                    self.network.clone()
                } else {
                    Arc::new(self.network.for_language(&options.language)?)
                };
                (network, options.javascript)
            }
            Load::Follow | Load::History(..) => (self.network.clone(), self.javascript),
        };
        let kind = if source.is_some() {
            Destination::Form
        } else {
            Destination::Document
        };
        let eligible = matches!(&load, Load::Revalidate(_))
            && !javascript
            && source.is_none()
            && self.page.as_ref().is_none_or(|page| page.script.is_none());
        let response = if eligible {
            network.revalidate_document(request, &mut entry).await?
        } else {
            network.fetch_for(request, source.as_ref(), kind).await?
        };
        let page = self
            .install_document(network, javascript, response, load)
            .await?;
        if eligible {
            self.validation = entry;
        }
        Ok(page)
    }

    // Crawls have already scheduled the document GET and every redirect.
    // Reuse that exact response and the ordinary script loader in a fresh tab.
    pub(crate) async fn from_crawl(
        network: Network,
        response: ResponseBody,
    ) -> Result<Self, BrowserError> {
        let mut tab = Self::with_network(network);
        tokio::time::timeout(NAVIGATION_TIMEOUT, async {
            let (network, page) = tab
                .prepare_document(tab.network.clone(), true, response, Load::Follow)
                .await?;
            // Keep the startup turn/error barrier. A crawl reads its first
            // snapshot only after the requested selector and quiet interval.
            page.state.read(|_| ())?;
            tab.network = network;
            tab.page = Some(page);
            Ok(tab)
        })
        .await
        .map_err(|_| BrowserError::Timeout)?
    }

    async fn install_document(
        &mut self,
        network: Arc<Network>,
        javascript: bool,
        response: ResponseBody,
        load: Load,
    ) -> Result<PageSnapshot, BrowserError> {
        let (network, page) = self
            .prepare_document(network, javascript, response, load)
            .await?;
        // Commit settings, page and history together after successful initialization.
        let snapshot = page.state.read(Dom::snapshot)?;
        self.network = network;
        self.javascript = javascript;
        self.closed_history = document::History::default();
        self.page = Some(page);
        self.snapshots.lock().unwrap().clear();
        Ok(self.remember(snapshot))
    }

    async fn prepare_document(
        &self,
        mut network: Arc<Network>,
        javascript: bool,
        response: ResponseBody,
        load: Load,
    ) -> Result<(Arc<Network>, Page), BrowserError> {
        let ResponseBody {
            url,
            status,
            body: html,
            content,
            redirects,
        } = response;
        if !(200..300).contains(&status) {
            return Err(BrowserError::Http(format!("server returned HTTP {status}")));
        }
        let generation = document_generation()?;
        let mut dom =
            Dom::new(url.clone(), status, html, generation).map_err(BrowserError::Document)?;
        dom.apply_policy(content);
        let active = Arc::make_mut(&mut network);
        active.content = dom.content.clone();
        // A replaced page's late completions must stay with the old document.
        active.events = Default::default();
        let (mut history, at) = match load {
            Load::History(index, history) => (history, Some(index)),
            _ => (self.history().0, None),
        };
        history.load(url.clone(), generation, dom.revision, at);
        dom.history = history;
        let scripts = if javascript {
            dom.scripts(network.script_limit())
                .ok_or_else(|| BrowserError::Script("too many scripts".into()))?
        } else {
            Vec::new()
        };
        // Modules are deferred. QuickJS loads their roots and imports through
        // the same checked transport, sharing a module map for this page.
        let mut sources = scripts;
        sources.sort_by_key(|script| script.kind == Kind::Module);
        let mut total = 0;
        for script in &mut sources {
            if let Some(src) = script
                .src
                .as_deref()
                .filter(|_| script.kind == Kind::Classic)
            {
                // The base determines the destination, never the allowed origin.
                let fetched = match dom.resolve_url(src) {
                    Ok(target) => {
                        network
                            .fetch_for(
                                Request::get(target.as_str()),
                                Some(&url),
                                Destination::Script,
                            )
                            .await
                    }
                    Err(_) => Err(BrowserError::InvalidNavigationTarget),
                };
                // A refused resource must never be retried with weaker policy.
                // In a recovery crawl, leave an empty classic in its original
                // position so module identifiers and ordering remain stable.
                match fetched {
                    Ok(asset) if (200..300).contains(&asset.status) => {
                        script.code = asset.body;
                        script.src = Some(asset.url.into());
                    }
                    Ok(asset) => {
                        if !SourceIssue::Failed.record(&network) {
                            return Err(BrowserError::Script(format!(
                                "script returned HTTP {}",
                                asset.status
                            )));
                        }
                    }
                    Err(error) => {
                        if !SourceIssue::classify(&error)
                            .is_some_and(|issue| issue.record(&network))
                        {
                            return Err(error);
                        }
                    }
                }
            }
            total += script.code.len();
            if total > MAX_RESPONSE_BYTES {
                return Err(BrowserError::Script("script size limit exceeded".into()));
            }
        }
        let state = State::new(dom);
        let script = if sources.is_empty() {
            None
        } else {
            Some(
                Script::start(
                    state.clone(),
                    sources,
                    network.clone(),
                    self.stores.clone(),
                    javascript,
                )
                .await?,
            )
        };
        Ok((
            network,
            Page {
                state,
                script,
                redirects,
            },
        ))
    }

    fn state(&self) -> Result<&State, BrowserError> {
        self.page
            .as_ref()
            .map(|p| p.state.as_ref())
            .ok_or(BrowserError::NoCurrentPage)
    }

    fn remember(&self, snapshot: PageSnapshot) -> PageSnapshot {
        let mut seen = self.snapshots.lock().unwrap();
        if seen.back().is_none_or(|p| p.revision != snapshot.revision) {
            if seen.len() >= 8 {
                seen.pop_front();
            }
            seen.push_back(snapshot.clone());
        }
        snapshot
    }

    pub fn snapshot(&self) -> Result<PageSnapshot, BrowserError> {
        Ok(self.remember(self.state()?.read(Dom::snapshot)?))
    }

    /// Build the optional light DOM outline and the snapshot at the same turn boundary.
    pub(crate) fn snapshot_with_structure(&self) -> Result<Value, BrowserError> {
        let (page, outline) = self
            .state()?
            .read(|dom| (dom.snapshot(), dom.structure()))?;
        let mut result = json!(self.remember(page));
        result["structure"] = outline;
        Ok(result)
    }

    /// Read a bounded content and interaction overview in one document revision.
    pub fn overview(&self, revision: Option<u64>) -> Result<document::Overview, BrowserError> {
        self.read_page(0, revision, Dom::overview)
    }

    /// Read a bounded Markdown preview including visible results at one revision.
    pub fn markdown(&self, revision: Option<u64>) -> Result<String, BrowserError> {
        self.read_page(0, revision, Dom::markdown)
    }

    /// Inspect native controls. Continue a page using its revision and next_offset.
    pub fn controls(
        &self,
        role: Option<&str>,
        name: Option<&str>,
        offset: usize,
        limit: usize,
        revision: Option<u64>,
    ) -> Result<ControlPage, BrowserError> {
        self.read_page(offset, revision, |dom| {
            dom.controls(role, name, offset, limit)
        })
    }

    /// Read a range of normalized body text or find a literal phrase with context.
    /// Offsets and limits count Unicode scalar values. Use the returned revision
    /// and next_offset to continue without mixing different document versions.
    pub fn read_text(
        &self,
        query: Option<&str>,
        offset: usize,
        limit: usize,
        revision: Option<u64>,
    ) -> Result<TextPage, BrowserError> {
        self.read_page(offset, revision, |dom| dom.text_page(query, offset, limit))
    }

    /// Read 1–20 ordered content blocks, including headings and source links.
    /// Continue with the returned revision and next block offset.
    pub fn article(
        &self,
        offset: usize,
        limit: usize,
        revision: Option<u64>,
    ) -> Result<ArticlePage, BrowserError> {
        self.read_page(offset, revision, |dom| dom.article(offset, limit))
    }

    /// Read 1–20 rows of a visible HTML table with its caption and columns.
    /// Table indices and data row offsets are zero-based.
    pub fn table(
        &self,
        index: usize,
        offset: usize,
        limit: usize,
        revision: Option<u64>,
    ) -> Result<TablePage, BrowserError> {
        self.read_page(offset, revision, |dom| dom.table(index, offset, limit))
    }

    // Check the revision under the same DOM lock that produces the result.
    pub(crate) fn read_page<T>(
        &self,
        offset: usize,
        revision: Option<u64>,
        inspect: impl FnOnce(&Dom) -> Result<T, String>,
    ) -> Result<T, BrowserError> {
        if offset != 0 && revision.is_none() {
            return Err(BrowserError::Document(
                "continuation requires a revision".into(),
            ));
        }
        self.state()?.read(|dom| {
            if revision.is_some_and(|v| v != dom.revision) {
                return Err(BrowserError::UnknownRevision);
            }
            inspect(dom).map_err(BrowserError::Document)
        })?
    }

    /// Returns new and changed controls, removed references and any changed page text.
    pub fn changes(&self, since: u64) -> Result<Value, BrowserError> {
        let old = self
            .snapshots
            .lock()
            .unwrap()
            .iter()
            .find(|s| s.revision == since)
            .cloned()
            .ok_or(BrowserError::UnknownRevision)?;
        let new = self.snapshot()?;
        let mut changes = json!({"url":new.url,"revision":new.revision,
            "elements":new.elements.iter().filter(|el|!old.elements.contains(el)).collect::<Vec<_>>(),
            "removed":old.elements.iter().filter(|el|!new.elements.iter().any(|n|n.reference==el.reference))
                .map(|el|&el.reference).collect::<Vec<_>>()});
        if old.title != new.title {
            changes["title"] = json!(new.title)
        }
        if old.text != new.text {
            changes["text"] = json!(new.text)
        }
        Ok(changes)
    }

    pub fn extract(
        &self,
        selector: &str,
        limit: usize,
    ) -> Result<Vec<ExtractedElement>, BrowserError> {
        self.state()?
            .read(|dom| dom.extract(selector, limit))?
            .map_err(BrowserError::InvalidSelector)
    }

    // A text-only reply needs neither references nor resolved link targets.
    // Keep its URL and texts on the same document revision.
    pub(crate) fn extract_texts(
        &self,
        css: &str,
        limit: usize,
    ) -> Result<(String, Vec<String>), BrowserError> {
        let state = self.state()?;
        let selector = crate::document::selector(css).map_err(BrowserError::InvalidSelector)?;
        state.read(|dom| {
            (
                crate::security::redact_url(&dom.url),
                dom.extract_texts(&selector, limit),
            )
        })
    }

    pub fn source_url(&self) -> Result<String, BrowserError> {
        self.state()?
            .read(|dom| crate::security::redact_url(&dom.url))
    }

    pub(crate) fn network_events(
        &self,
        document_id: Option<u64>,
        after: u64,
        include_document: bool,
        timing: bool,
        console: bool,
    ) -> Result<Value, BrowserError> {
        let state = self.state()?;
        let scheduled = state.scheduled();
        let (generation, document, console_entries) = state.read(|dom| {
            (
                dom.generation,
                include_document.then(|| (crate::security::redact_url(&dom.url), dom.revision)),
                console.then(|| state.console_snapshot()),
            )
        })?;
        if document_id.is_some_and(|id| id != generation) || (after > 0 && document_id.is_none()) {
            return Err(BrowserError::UnknownRevision);
        }
        let mut result = self
            .network
            .events
            .snapshot(after, scheduled, timing)
            .ok_or(BrowserError::UnknownRevision)?;
        result["document_id"] = json!(generation);
        if let Some(entries) = console_entries {
            result["console"] = entries;
        }
        if let Some((url, revision)) = document {
            result["document_url"] = json!(url);
            result["document_revision"] = json!(revision);
        }
        Ok(result)
    }

    pub async fn click_link(&mut self, reference: &str) -> Result<PageSnapshot, BrowserError> {
        self.activate(ControlTarget::Reference(reference), Gesture::Link, None)
            .await
    }

    pub async fn click(&mut self, reference: &str) -> Result<PageSnapshot, BrowserError> {
        self.click_target(ControlTarget::Reference(reference), None)
            .await
    }

    /// Activate exactly one control, optionally requiring a specific page revision.
    pub async fn click_target(
        &mut self,
        target: ControlTarget<'_>,
        revision: Option<u64>,
    ) -> Result<PageSnapshot, BrowserError> {
        self.activate(target, Gesture::Click, revision).await
    }

    /// One reviewed local observation, with the crawler's request guard
    /// already active. Never follow a destination proposed by the page.
    pub(crate) async fn observe_button(
        &mut self,
        name: &str,
        revision: u64,
    ) -> Result<(), BrowserError> {
        let page = self.page.as_ref().ok_or(BrowserError::NoCurrentPage)?;
        let (index, generation, url) = page.state.read(|dom| {
            if dom.revision != revision {
                return Err(BrowserError::UnknownRevision);
            }
            if dom.history_changed {
                return Err(BrowserError::InvalidNavigationTarget);
            }
            let index = dom
                .observation_button(name)
                .map_err(BrowserError::Document)?;
            Ok((index, dom.generation, dom.url.clone()))
        })??;
        let event = json!({
            "type": "click", "index": index, "capturePopup": true, "observeButton": true
        });
        let script = page.script.as_ref().ok_or_else(|| {
            BrowserError::Document("button observation requires an initialized script".into())
        })?;
        let result = script.act(event, revision).await?;
        if result.navigation.is_some()
            || result.popup.is_some()
            || page
                .state
                .read(|dom| dom.history_changed || dom.generation != generation || dom.url != url)?
        {
            return Err(BrowserError::InvalidNavigationTarget);
        }
        Ok(())
    }

    /// Focus a live control and send a single key, including its default action.
    /// Enter can submit a form. A failed or stale action is never retried.
    pub async fn press(
        &mut self,
        target: ControlTarget<'_>,
        key: Key,
        revision: Option<u64>,
    ) -> Result<PageSnapshot, BrowserError> {
        self.activate(target, Gesture::Press(key), revision).await
    }

    pub async fn fill(
        &mut self,
        reference: &str,
        value: &str,
    ) -> Result<PageSnapshot, BrowserError> {
        self.fill_target(ControlTarget::Reference(reference), value, None)
            .await
    }

    /// Fill exactly one live control. No implicit retries on a changed page.
    pub async fn fill_target(
        &mut self,
        target: ControlTarget<'_>,
        value: &str,
        revision: Option<u64>,
    ) -> Result<PageSnapshot, BrowserError> {
        if value.len() > 65536 {
            return Err(BrowserError::Document("field length limit exceeded".into()));
        }
        self.activate(target, Gesture::Fill(value), revision).await
    }

    /// Replace the selected option values in document order. An empty slice clears the field.
    pub async fn select(
        &mut self,
        target: ControlTarget<'_>,
        values: &[String],
        revision: Option<u64>,
    ) -> Result<PageSnapshot, BrowserError> {
        if values.len() > 100 || values.iter().map(String::len).sum::<usize>() > 65536 {
            return Err(BrowserError::Document("selection limit exceeded".into()));
        }
        self.activate(target, Gesture::Select(values), revision)
            .await
    }

    /// Focus a control or edit its selection. An omitted target means the
    /// currently focused control, captured together with its page revision.
    pub async fn interact(
        &mut self,
        target: Option<ControlTarget<'_>>,
        action: Interaction,
        text: Option<&str>,
        revision: Option<u64>,
    ) -> Result<PageSnapshot, BrowserError> {
        match (action, text) {
            (Interaction::InsertText, Some(t)) if t.len() <= 65536 => {}
            (Interaction::Type, Some(t)) if t.len() <= 1024 && !t.contains(['\n', '\r']) => {}
            (
                Interaction::ShiftDown | Interaction::ShiftUp,
                None | Some("ShiftLeft" | "ShiftRight"),
            ) => {}
            (Interaction::DispatchEvent, name) => {
                if target.is_none()
                    || !name.is_some_and(|s| {
                        s.len() <= 64
                            && s.as_bytes().first().is_some_and(u8::is_ascii_alphabetic)
                            && s.bytes()
                                .all(|c| c.is_ascii_alphanumeric() || b"_.:-".contains(&c))
                    })
                {
                    return Err(BrowserError::Document(
                        "expected an explicit control and valid event name".into(),
                    ));
                }
            }
            (Interaction::Type | Interaction::InsertText, _) | (_, Some(_)) => {
                return Err(BrowserError::Document(
                    "invalid interaction text or length".into(),
                ));
            }
            _ => {}
        }
        let gesture = Gesture::Interact(action, text);
        if let Some(target) = target {
            return self.activate(target, gesture, revision).await;
        }
        if matches!(action, Interaction::Focus) {
            return Err(BrowserError::Document("focus requires a target".into()));
        }
        let (reference, current) = self.state()?.read(|d| (d.focus_reference(), d.revision))?;
        let reference =
            reference.ok_or_else(|| BrowserError::Document("no focused control".into()))?;
        self.activate(
            ControlTarget::Reference(&reference),
            gesture,
            Some(revision.unwrap_or(current)),
        )
        .await
    }

    async fn activate(
        &mut self,
        target: ControlTarget<'_>,
        gesture: Gesture<'_>,
        revision: Option<u64>,
    ) -> Result<PageSnapshot, BrowserError> {
        self.perform_action(target, gesture, revision, false)
            .await
            .map(|(page, _)| page)
    }

    /// Let the adapter decide whether to create a separate, origin-pinned
    /// page. The ordinary click API never issues an extra request.
    pub(crate) async fn click_with_popup(
        &mut self,
        target: ControlTarget<'_>,
        revision: Option<u64>,
    ) -> Result<(PageSnapshot, Option<String>), BrowserError> {
        self.perform_action(target, Gesture::Click, revision, true)
            .await
    }

    async fn perform_action(
        &mut self,
        target: ControlTarget<'_>,
        gesture: Gesture<'_>,
        revision: Option<u64>,
        capture_popup: bool,
    ) -> Result<(PageSnapshot, Option<String>), BrowserError> {
        let page = self.page.as_mut().ok_or(BrowserError::NoCurrentPage)?;
        // Unpinned named button clicks can be resolved once on the active
        // page worker. Preserve strict revision checks for references, waits,
        // popup capture and caller-provided revisions.
        if let (Some(script), ControlTarget::Named { role, name }, Gesture::Click, None, false) =
            (&page.script, target, &gesture, revision, capture_popup)
        {
            // Keep queued names bounded. Larger inputs use the normal
            // control scan, which limits names after whitespace normalization.
            if role.trim() == "button" && name.len() <= 1024 {
                let route = page.state.read(|dom| dom.history.last_route)?;
                let result = script.click_button(name, route).await?;
                return self.finish_action(result, false).await;
            }
        }
        let fill = matches!(
            gesture,
            Gesture::Fill(_)
                | Gesture::Select(_)
                | Gesture::Interact(
                    Interaction::Type
                        | Interaction::InsertText
                        | Interaction::Delete
                        | Interaction::Backspace,
                    _
                )
        );
        let (index, base, href, inline_click, guard) = page.state.read(|d| {
            if revision.is_some_and(|v| v != d.revision) {
                return Err(BrowserError::UnknownRevision);
            }
            let index = match target {
                ControlTarget::Reference(reference) => {
                    let index = if matches!(
                        gesture,
                        Gesture::Interact(
                            Interaction::Focus
                                | Interaction::Blur
                                | Interaction::ShiftDown
                                | Interaction::ShiftUp
                                | Interaction::DispatchEvent,
                            _
                        )
                    ) {
                        d.focusable_reference(reference)
                    } else if matches!(gesture, Gesture::Click) {
                        d.click_reference(reference)
                    } else {
                        d.reference(reference)
                    }
                    .map_err(BrowserError::InvalidElementReference)?;
                    d.check_control_state(index, fill)
                        .map_err(BrowserError::Document)?;
                    index
                }
                ControlTarget::Named { role, name } => d
                    .resolve_control(role, name, fill)
                    .map_err(BrowserError::Document)?,
            };
            if let Gesture::Select(values) = gesture {
                d.validate_selection(index, values)
                    .map_err(BrowserError::Document)?;
            }
            let href = d.link(index);
            let inline = self.javascript
                && page.script.is_none()
                && href.is_ok()
                && d.has_click_handler(index);
            Ok((index, d.base_url().clone(), href, inline, d.revision))
        })??;
        if matches!(gesture, Gesture::Link) && href.is_err() {
            return Err(BrowserError::InvalidElementReference(
                "expected a link".into(),
            ));
        }
        if matches!(gesture, Gesture::Click | Gesture::Link)
            && page.script.is_none()
            && !inline_click
            && !capture_popup
        {
            if let Ok(href) = href {
                let target = base
                    .join(&href)
                    .map_err(|_| BrowserError::InvalidNavigationTarget)?;
                return self
                    .load(Request::get(target.as_str()), None, Load::Follow)
                    .await
                    .map(|page| (page, None));
            }
        }
        if page.script.is_none() {
            page.script = Some(
                Script::start(
                    page.state.clone(),
                    vec![],
                    self.network.clone(),
                    self.stores.clone(),
                    self.javascript,
                )
                .await?,
            );
        }
        let event = match gesture {
            Gesture::Interact(action, text) => {
                json!({"type":"interact","action":action,"index":index,"text":text})
            }
            Gesture::Press(key) => json!({"type":"press", "index":index, "key":key}),
            Gesture::Fill(value) => json!({"type":"fill", "index":index, "value":value}),
            Gesture::Select(values) => json!({"type":"select", "index":index, "values":values}),
            Gesture::Click | Gesture::Link => {
                json!({"type":"click", "index":index, "capturePopup":capture_popup})
            }
        };
        let result = page.script.as_ref().unwrap().act(event, guard).await?;
        self.finish_action(result, capture_popup).await
    }

    async fn finish_action(
        &mut self,
        result: ActionResult,
        capture_popup: bool,
    ) -> Result<(PageSnapshot, Option<String>), BrowserError> {
        let page = self.page.as_ref().ok_or(BrowserError::NoCurrentPage)?;
        if let Some(mut request) = result.navigation {
            let url = page.state.read(|dom| dom.url.clone())?;
            let target = url
                .join(&request.url)
                .map_err(|_| BrowserError::InvalidNavigationTarget)?;
            request.url = target.to_string();
            let source = (request.form || request.post).then_some(url);
            self.load(request, source, Load::Follow)
                .await
                .map(|page| (page, None))
        } else {
            let popup = if let Some(raw) = result.popup.filter(|_| capture_popup) {
                page.state.read(|dom| {
                    let url = Url::parse(&raw).ok()?;
                    (raw.len() <= 2048
                        && matches!(url.scheme(), "http" | "https")
                        && url.origin() == dom.url.origin()
                        && url.query().is_none()
                        && crate::security::redact_url(&url) == raw)
                        .then_some(raw)
                })?
            } else {
                None
            };
            Ok((self.snapshot()?, popup))
        }
    }

    /// Resolve a unique, enabled named control before dispatch. Bind the
    /// result to this revision so a changed target cannot receive the action.
    pub(crate) async fn wait_for_control(
        &self,
        role: &str,
        name: &str,
        editable: bool,
        revision: Option<u64>,
        timeout: Duration,
    ) -> Result<u64, BrowserError> {
        let state = self.state()?;
        tokio::time::timeout(timeout, async {
            loop {
                let changed = state.changed.notified();
                let ready = state.read(|dom| {
                    if revision.is_some_and(|v| v != dom.revision) {
                        return Err(BrowserError::UnknownRevision);
                    }
                    let control = dom
                        .named_control(role, name)
                        .map_err(BrowserError::Document)?;
                    Ok(control
                        .filter(|c| !c.disabled && !(editable && c.readonly))
                        .map(|_| dom.revision))
                })??;
                if let Some(current) = ready {
                    return Ok(current);
                }
                changed.await;
            }
        })
        .await
        .map_err(|_| BrowserError::Timeout)?
    }

    /// Wait for a matching node, optionally containing normalized text.
    pub async fn wait(
        &self,
        css: &str,
        text: Option<&str>,
        timeout: Duration,
    ) -> Result<PageSnapshot, BrowserError> {
        self.wait_for(Some(css), text, None, timeout).await
    }

    /// Wait for a selector, a quiet interval, or both within one deadline.
    /// Pending requests and module evaluations prevent readiness. A future
    /// timer alone does not. Use an explicit selector for late content.
    pub async fn wait_for(
        &self,
        css: Option<&str>,
        text: Option<&str>,
        idle: Option<Duration>,
        timeout: Duration,
    ) -> Result<PageSnapshot, BrowserError> {
        self.wait_for_match(css, text, false, idle, timeout).await
    }

    pub(crate) async fn wait_for_match(
        &self,
        css: Option<&str>,
        text: Option<&str>,
        exact: bool,
        idle: Option<Duration>,
        timeout: Duration,
    ) -> Result<PageSnapshot, BrowserError> {
        let expected = if exact {
            let value = text.unwrap_or_default();
            if css.is_none() || value.trim().is_empty() || value.chars().count() > 4000 {
                return Err(BrowserError::Document(
                    "exact requires a selector and 1 to 4000 nonblank text characters".into(),
                ));
            }
            Some(value.split_whitespace().collect::<Vec<_>>().join(" "))
        } else {
            None
        };
        if css.is_none() && (idle.is_none() || text.is_some()) {
            return Err(BrowserError::Document(
                "provide a selector or idle_ms; text requires a selector".into(),
            ));
        }
        if idle.is_some_and(|d| d.is_zero() || d > Duration::from_secs(5) || d >= timeout) {
            return Err(BrowserError::Document(
                "idle_ms must be 1 to 5000 and less than timeout_ms".into(),
            ));
        }
        let selector = css
            .map(document::selector)
            .transpose()
            .map_err(BrowserError::InvalidSelector)?;
        let state = self.state()?;
        tokio::time::timeout(timeout, async {
            let mut quiet = None;
            loop {
                let changed = state.changed.notified();
                let ready = state.read_activity(|dom, epoch| {
                    let matches = selector.as_ref().is_none_or(|s| match &expected {
                        Some(value) => dom.matches_exact_text(s, value),
                        None => dom.matches(s, text),
                    });
                    if !matches || (idle.is_some() && epoch.is_none()) {
                        quiet = None;
                        return None;
                    }
                    if let Some(interval) = idle {
                        let version = (dom.revision, epoch);
                        let now = tokio::time::Instant::now();
                        if quiet.is_none_or(|(previous, _)| previous != version) {
                            quiet = Some((version, now + interval));
                        }
                        if quiet.is_some_and(|(_, deadline)| deadline > now) {
                            return None;
                        }
                    }
                    Some(dom.snapshot())
                })?;
                if let Some(page) = ready {
                    return Ok(self.remember(page));
                }
                if let Some((_, deadline)) = quiet {
                    tokio::select! {
                        _ = changed => {},
                        _ = tokio::time::sleep_until(deadline) => {},
                    }
                } else {
                    changed.await;
                }
            }
        })
        .await
        .map_err(|_| BrowserError::Timeout)?
    }

    pub fn clear(&mut self) {
        self.validation = None;
        if let Some(page) = self.page.take() {
            self.closed_history = page.state.history().0;
        }
        self.snapshots.lock().unwrap().clear();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::network::is_redirect;
    use reqwest::StatusCode;

    #[test]
    fn redirect_statuses_are_explicitly_recognized() {
        assert!(is_redirect(StatusCode::FOUND));
        assert!(is_redirect(StatusCode::TEMPORARY_REDIRECT));
        assert!(!is_redirect(StatusCode::OK));
        assert!(!is_redirect(StatusCode::BAD_REQUEST));
    }

    #[tokio::test]
    async fn observation_button_dispatches_once_and_never_follows_effects() {
        for (effect, allowed) in [
            ("history.replaceState({open:true}, '', '/read')", true),
            ("window.open('/other')", false),
            ("document.querySelector('form').requestSubmit()", false),
            ("history.pushState(null, '', '/read')", false),
            (
                "history.replaceState(null, '', '/other'); history.replaceState(null, '', '/read')",
                false,
            ),
        ] {
            let mut tab = Browser::new(NetworkPolicy::new(false));
            let response = ResponseBody {
                url: Url::parse("http://127.0.0.1/read").unwrap(),
                status: 200,
                content: Default::default(),
                redirects: vec![],
                body: format!(
                    r#"<title>Before</title><form action="/next" method="post"></form>
                        <button type="button">Show</button>
                        <script>
                        const button = document.querySelector("button");
                        button.addEventListener("click", () => {{
                            document.title += "!";
                            {effect};
                        }});
                        </script>"#
                ),
            };
            let page = tab
                .install_document(tab.network.clone(), true, response, Load::Follow)
                .await
                .unwrap();
            assert!(matches!(
                tab.observe_button("Show", page.revision + 1).await,
                Err(BrowserError::UnknownRevision)
            ));
            assert_eq!(tab.snapshot().unwrap().title, "Before");
            let result = tab.observe_button("Show", page.revision).await;
            if allowed {
                result.unwrap();
            } else {
                assert!(
                    matches!(result, Err(BrowserError::InvalidNavigationTarget)),
                    "{effect}"
                );
            }
            let after = tab.snapshot().unwrap();
            assert_eq!(after.title, "Before!");
            assert_eq!(after.url, page.url);
        }
    }

    #[tokio::test]
    async fn crawl_waits_for_the_selected_revision_before_retaining_a_snapshot() {
        let response = |body: &str| ResponseBody {
            url: Url::parse("https://example.org/read").unwrap(),
            status: 200,
            content: Default::default(),
            redirects: Vec::new(),
            body: body.to_owned(),
        };
        let network = || Network::new(NetworkPolicy::new(false));
        let tab = Browser::from_crawl(
            network(),
            response(
                r#"<title>Report</title><main>Pending</main>
                <script>setTimeout(() => {
                    const result = document.querySelector("main");
                    result.textContent = "Published";
                    result.id = "ready";
                }, 5)</script>"#,
            ),
        )
        .await
        .unwrap();
        assert!(tab.snapshots.lock().unwrap().is_empty());
        let ready = tab
            .wait_for(
                Some("#ready"),
                Some("Published"),
                Some(Duration::from_millis(10)),
                Duration::from_secs(3),
            )
            .await
            .unwrap();
        assert_eq!(ready.text, "Published");
        let seen = tab.snapshots.lock().unwrap();
        assert_eq!(seen.len(), 1);
        assert_eq!(seen[0].revision, ready.revision);
    }

    #[tokio::test]
    async fn crawl_still_reports_a_failed_startup_before_waiting() {
        let response = ResponseBody {
            url: Url::parse("https://example.org/read").unwrap(),
            status: 200,
            content: Default::default(),
            redirects: Vec::new(),
            body: "<main>Partial</main><script>throw new Error('failed')</script>".into(),
        };
        let tab = Browser::from_crawl(Network::new(NetworkPolicy::new(false)), response).await;
        assert!(matches!(tab, Err(BrowserError::Script(_))));
    }

    #[tokio::test]
    async fn incremental_document_scripts_see_the_complete_tree_and_resolved_base() {
        let mut tab = Browser::new(NetworkPolicy::new(false));
        let response = ResponseBody {
            url: Url::parse("https://example.org/docs/").unwrap(),
            status: 200,
            content: Default::default(),
            redirects: vec![],
            body: format!(
                "<base href='../manual/'><script>/*{}*/\
                 document.getElementById('result').textContent = document.querySelector('a').textContent + '!';\
                 </script><p id=result>Pending</p><a href=next>Ready</a>",
                "x".repeat(65_536)
            ),
        };
        let page = tab
            .install_document(tab.network.clone(), true, response, Load::Follow)
            .await
            .unwrap();
        assert_eq!(page.text, "Ready! Ready");
        assert_eq!(
            page.elements[0].href.as_deref(),
            Some("https://example.org/manual/next")
        );
    }

    #[test]
    fn clear_discards_the_page_and_invalidates_its_references() {
        let mut browser = Browser::new(NetworkPolicy::new(false));
        browser.page = Some(Page {
            redirects: Vec::new(),
            state: State::new(
                Dom::new(
                    Url::parse("https://example.com/").unwrap(),
                    200,
                    "<a href='/next'>next</a>",
                    1,
                )
                .unwrap(),
            ),
            script: None,
        });
        assert!(browser.snapshot().is_ok());
        browser.clear();
        assert!(matches!(
            browser.snapshot(),
            Err(BrowserError::NoCurrentPage)
        ));
    }

    #[test]
    fn selector_validation_is_explicit_without_a_page() {
        let browser = Browser::new(NetworkPolicy::new(false));
        assert!(matches!(
            browser.extract("h1", 10),
            Err(BrowserError::NoCurrentPage)
        ));
        assert!(matches!(
            browser.extract_texts("[", 10),
            Err(BrowserError::NoCurrentPage)
        ));
    }

    #[test]
    fn cookie_jars_are_isolated_between_browser_instances() {
        use reqwest::cookie::CookieStore;

        let url = Url::parse("https://example.com/").expect("valid URL");
        let first = Browser::new(NetworkPolicy::new(false));
        let second = Browser::new(NetworkPolicy::new(false));
        first.network.cookie_jar.store(&url, "session=first", false);
        assert_eq!(
            first
                .network
                .cookie_jar
                .cookies(&url)
                .and_then(|value| value.to_str().ok().map(str::to_owned))
                .as_deref(),
            Some("session=first")
        );
        assert!(second.network.cookie_jar.cookies(&url).is_none());
    }

    async fn serve_pages(
        pages: &'static [(&str, &str, &str)],
    ) -> (String, tokio::task::JoinHandle<()>) {
        use tokio::{
            io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
            net::TcpListener,
        };

        let listener = TcpListener::bind("127.0.0.1:0")
            .await
            .expect("bind fixture");
        let address = listener.local_addr().expect("fixture address");
        let fixture = tokio::spawn(async move {
            for &(path, language, body) in pages {
                let (stream, _) = listener.accept().await.expect("accept request");
                let mut reader = BufReader::new(stream);
                let mut line = String::new();
                reader.read_line(&mut line).await.unwrap();
                assert_eq!(line.split_whitespace().nth(1), Some(path));
                let mut accepted = None;
                loop {
                    line.clear();
                    reader.read_line(&mut line).await.unwrap();
                    if line.trim().is_empty() {
                        break;
                    }
                    if let Some((key, value)) = line.split_once(':') {
                        if key.eq_ignore_ascii_case("accept-language") {
                            accepted = Some(value.trim().to_owned());
                        }
                    }
                }
                assert_eq!(accepted.as_deref(), Some(language));
                let response = format!(
                    "HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                    body.len(),
                    body
                );
                reader
                    .get_mut()
                    .write_all(response.as_bytes())
                    .await
                    .expect("write fixture response");
            }
        });
        (format!("http://{address}"), fixture)
    }

    #[tokio::test]
    async fn navigates_to_a_link_and_rejects_the_previous_page_reference() {
        let (origin, fixture) = serve_pages(&[
            ("/", "en", "<a href='/next'>Next page</a>"),
            ("/next", "en", "<h1>Arrived</h1>"),
            ("/", "en", "<a href='/next'>Next page</a>"),
            ("/next", "en", "<h1>Arrived</h1>"),
            ("/branch", "en", "<h1>New branch</h1>"),
        ])
        .await;
        let mut browser = Browser::new(NetworkPolicy::new(true));
        let first = browser
            .navigate(&format!("{origin}/"))
            .await
            .expect("navigate to fixture");
        let original = &first.elements[0].reference;

        let second = browser
            .click_link(original)
            .await
            .expect("follow current link");
        assert!(second.text.contains("Arrived"));
        let back = browser.go_back().await.expect("navigate back");
        assert!(back.text.contains("Next page"));
        let forward = browser.go_forward().await.expect("navigate forward");
        assert!(forward.text.contains("Arrived"));
        let branch = browser
            .navigate(&format!("{origin}/branch"))
            .await
            .expect("navigate to new branch");
        assert!(branch.text.contains("New branch"));
        assert!(matches!(
            browser.go_forward().await,
            Err(BrowserError::NoHistoryEntry)
        ));
        assert!(matches!(
            browser.click_link(original).await,
            Err(BrowserError::InvalidElementReference(_))
        ));
        fixture.await.expect("fixture task");
    }

    #[tokio::test]
    async fn language_and_script_settings_follow_the_tab_until_explicit_navigation() {
        const PAGE: &str = r#"<title>Static</title><a href="/next">Next</a>
            <form action="/answer"><input name="q"><button>Submit</button></form>
            <script>document.title = navigator.language;</script>
            <script src="/app.js"></script>"#;
        const SCRIPT: &str = "document.title += '/' + navigator.languages[0]";
        let (origin, fixture) = serve_pages(&[
            ("/first", "fr-CA", PAGE),
            ("/app.js", "fr-CA", SCRIPT),
            ("/second", "ja-JP", PAGE),
            ("/first", "ja-JP", PAGE),
            ("/second", "ja-JP", PAGE),
            ("/next", "ja-JP", PAGE),
            ("/answer?q=linux", "ja-JP", PAGE),
            ("/default", "en", PAGE),
            ("/app.js", "en", SCRIPT),
        ])
        .await;
        let mut browser = Browser::new(NetworkPolicy::new(true));
        let options = NavigationOptions {
            language: "fr-CA".into(),
            javascript: true,
        };
        let first = browser
            .navigate_with_options(&format!("{origin}/first"), options)
            .await
            .unwrap();
        assert_eq!(first.title, "fr-CA/fr-CA");
        let options = NavigationOptions {
            language: "ja-JP".into(),
            javascript: false,
        };
        let second = browser
            .navigate_with_options(&format!("{origin}/second"), options)
            .await
            .unwrap();
        assert_eq!(second.title, "Static");
        // A failed attempt to reset the settings must not re-enable scripts.
        assert!(browser.navigate("file:///unsupported").await.is_err());
        assert_eq!(browser.go_back().await.unwrap().title, "Static");
        let forward = browser.go_forward().await.unwrap();
        assert_eq!(forward.title, "Static");
        let next = browser
            .click_link(&forward.elements[0].reference)
            .await
            .unwrap();
        assert_eq!(next.title, "Static");
        let filled = browser
            .fill(&next.elements[1].reference, "linux")
            .await
            .unwrap();
        assert_eq!(filled.title, "Static");
        let answer = browser.click(&next.elements[2].reference).await.unwrap();
        assert_eq!(answer.title, "Static");
        let page = browser
            .navigate(&format!("{origin}/default"))
            .await
            .unwrap();
        assert_eq!(page.title, "en/en");
        fixture.await.unwrap();
    }

    #[tokio::test]
    async fn history_navigation_without_entries_returns_an_error() {
        let mut browser = Browser::new(NetworkPolicy::new(false));
        assert!(matches!(
            browser.go_back().await,
            Err(BrowserError::NoHistoryEntry)
        ));
        assert!(matches!(
            browser.go_forward().await,
            Err(BrowserError::NoHistoryEntry)
        ));
    }
}
