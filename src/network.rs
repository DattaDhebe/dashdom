//! All page loads and script requests go through the same checked transport.
mod event_source;
mod events;
mod response_headers;
mod revalidation;
mod web_socket;
mod worker;
pub(crate) use event_source::EventStream;
use response_headers::FetchInfo;
pub(crate) use revalidation::StoredDocument;
pub(crate) use web_socket::{SocketCommand, WebSocket};
#[cfg(test)]
mod resource_tests;
use encoding_rs::{CoderResult, Encoding, UTF_16BE, UTF_16LE, UTF_8, WINDOWS_1252, X_USER_DEFINED};
use events::RequestLog;
use reqwest::{
    cookie::CookieStore,
    header::{self, HeaderValue},
    redirect::Policy,
    Client, StatusCode,
};
use std::{
    collections::HashMap,
    net::{IpAddr, SocketAddr},
    sync::{Arc, Mutex as StdMutex},
    time::Duration,
};
use tokio::{net::lookup_host, sync::Mutex};
use url::{Host, Url};

use crate::{
    browser::BrowserError,
    content_policy::{Destination, Policy as ContentPolicy},
    security::NetworkPolicy,
};

const MAX_REDIRECTS: usize = 10;
pub(crate) const MAX_RESPONSE_BYTES: usize = 8 * 1024 * 1024;
const MAX_CACHED_ORIGIN_CLIENTS: usize = 32;
const REQUEST_TIMEOUT: Duration = Duration::from_secs(30);

#[derive(Default)]
struct CookieState {
    jar: cookie_store::CookieStore,
    writes: usize,
}

#[derive(Default)]
pub(crate) struct Cookies(StdMutex<CookieState>);

impl Cookies {
    pub fn store(&self, url: &Url, text: &str, from_script: bool) {
        if text.len() > 4096 || !text.is_ascii() || text.bytes().any(|c| c.is_ascii_control()) {
            return;
        }
        let Ok(mut cookie) = cookie_store::Cookie::parse(text, url) else {
            return;
        };
        let tls = url.scheme() == "https";
        let name = cookie.name().to_ascii_lowercase();
        let host = name.starts_with("__host-");
        let http = name.starts_with("__http-") || name.starts_with("__host-http-");
        let secure = cookie.secure().unwrap_or(false);
        // Attribute presence matters for __Host-. The default path/domain
        // computed by the jar alone cannot demonstrate an explicit Path=/.
        let mut root_path = false;
        for attribute in text.split(';').skip(1) {
            let (key, value) = attribute.split_once('=').unwrap_or((attribute, ""));
            let key = key.trim();
            if host && key.eq_ignore_ascii_case("domain") {
                return;
            }
            if key.eq_ignore_ascii_case("path") {
                root_path = value.trim() == "/";
            }
            // There is no partitioned cookie store. Never downgrade to an
            // ordinary cookie, or accept SameSite=None without Secure.
            if key.eq_ignore_ascii_case("partitioned")
                || (!secure
                    && key.eq_ignore_ascii_case("samesite")
                    && value.trim().eq_ignore_ascii_case("none"))
            {
                return;
            }
        }
        if !cookie.domain.host_is_identical(url)
            || (from_script && cookie.http_only().unwrap_or(false))
            || (!tls && secure)
            || ((host || http || name.starts_with("__secure-")) && !secure)
            || (host && !root_path)
            || (http && !cookie.http_only().unwrap_or(false))
        {
            return;
        }
        // Keep cookies host-only even when a Domain attribute repeats the host.
        let Ok(domain) = cookie_store::CookieDomain::host_only(url) else {
            return;
        };
        cookie.domain = domain;
        let mut state = self.0.lock().unwrap();
        if state.writes >= 256 {
            return;
        }
        if let Some(old) = state.jar.get(
            url.host_str().unwrap_or_default(),
            &cookie.path,
            cookie.name(),
        ) {
            if (from_script && old.http_only().unwrap_or(false))
                || (!tls && old.secure().unwrap_or(false))
            {
                return;
            }
        }
        // Charge replacements too. The underlying store may retain expired records.
        state.writes += 1;
        let _ = state.jar.insert(cookie.into_owned(), url);
    }

    pub fn values(&self, url: &Url, from_script: bool) -> String {
        let state = self.0.lock().unwrap();
        let mut cookies = state.jar.matches(url);
        cookies.sort_by_key(|c| std::cmp::Reverse(c.path.len()));
        cookies
            .into_iter()
            .filter(|c| !from_script || !c.http_only().unwrap_or(false))
            .map(|c| format!("{}={}", c.name(), c.value()))
            .collect::<Vec<_>>()
            .join("; ")
    }
}

impl CookieStore for Cookies {
    fn set_cookies(&self, headers: &mut dyn Iterator<Item = &HeaderValue>, url: &Url) {
        for header in headers {
            if let Ok(text) = header.to_str() {
                self.store(url, text, false)
            }
        }
    }

    fn cookies(&self, url: &Url) -> Option<HeaderValue> {
        let text = self.values(url, false);
        if text.is_empty() {
            return None;
        }
        HeaderValue::from_str(&text).ok()
    }
}

struct DnsCheck {
    addresses: Box<[SocketAddr]>,
    expires: std::time::Instant,
}

struct PinnedClient {
    client: Client,
    check: Option<Box<DnsCheck>>,
}

// Each tab (or crawl) owns one set of pinned clients. Never hold the map
// lock across DNS, TLS client setup or any await.
#[derive(Default)]
struct OriginClients {
    ready: StdMutex<HashMap<String, PinnedClient>>,
    building: Mutex<()>,
}

impl OriginClients {
    fn lookup(&self, key: &str) -> Result<Option<Client>, BrowserError> {
        let ready = self.ready.lock().unwrap();
        match ready.get(key) {
            Some(pin)
                if pin
                    .check
                    .as_ref()
                    .is_some_and(|check| std::time::Instant::now() >= check.expires) =>
            {
                Ok(None)
            }
            Some(pin) => Ok(Some(pin.client.clone())),
            None if ready.len() >= MAX_CACHED_ORIGIN_CLIENTS => Err(BrowserError::TooManyOrigins),
            None => Ok(None),
        }
    }

    async fn get_or_build(
        &self,
        url: &Url,
        build: impl std::future::Future<Output = Result<PinnedClient, BrowserError>>,
    ) -> Result<Client, BrowserError> {
        // The callers already validated this HTTP(S) URL. Its canonical
        // authority includes nondefault ports and excludes the path/query.
        let key = &url[..url::Position::BeforePath];
        if let Some(client) = self.lookup(key)? {
            return Ok(client);
        }
        // Only misses queue here. Recheck both the pin and the slot limit
        // after waiting. A failed or cancelled build reserves no entry.
        let _guard = self.building.lock().await;
        if let Some(client) = self.lookup(key)? {
            return Ok(client);
        }
        let next = build.await?;
        let mut ready = self.ready.lock().unwrap();
        // Expired pins still own their slot. Only the same validated address
        // set can renew one. Never serve an expired entry on lookup failure.
        if let Some(pin) = ready.get(key) {
            match (&pin.check, &next.check) {
                (Some(old), Some(new)) if old.addresses == new.addresses => {}
                _ => {
                    return Err(BrowserError::Dns(
                        "address set changed, start a new session to resolve again".into(),
                    ))
                }
            }
        }
        let client = next.client.clone();
        ready.insert(key.to_owned(), next);
        Ok(client)
    }
}

#[derive(Clone)]
pub(crate) struct Network {
    #[cfg(test)]
    pub(crate) revalidation_fixture: bool,
    pub(crate) events: RequestLog,
    pub(crate) content: ContentPolicy,
    policy: NetworkPolicy,
    // A child session stays pinned through history, form submissions,
    // redirects and script requests, even after the first document load.
    frame_origin: Option<url::Origin>,
    crawl: Option<Arc<crate::crawl::Access>>,
    /// Per-page diagnostics enabled only for opt-in, read-only crawls.
    pub(crate) script_issues: Option<Arc<std::sync::Mutex<crate::crawl::ScriptIssues>>>,
    /// Unhandled rejections and isolated callback failures outside the recovery budget.
    pub(crate) comparison_exceptions: Option<Arc<std::sync::atomic::AtomicUsize>>,
    clients: Arc<OriginClients>,
    pub(crate) cookie_jar: Arc<Cookies>,
    pub language: String,
}

// Both XHR modes retain the XHR request label in network observations.
#[derive(Clone, Copy, Default, serde::Deserialize)]
#[serde(rename_all = "camelCase")]
pub(crate) enum ResponseClient {
    #[default]
    Fetch,
    Xhr,
    XhrBytes,
}

pub(crate) struct ResponseBody {
    pub url: Url,
    pub status: u16,
    pub body: String,
    pub content: ContentPolicy,
    pub redirects: Vec<RedirectHop>,
}

#[derive(serde::Serialize)]
pub(crate) struct RedirectHop {
    url: String,
    status: u16,
}

impl ResponseBody {
    fn parts(self) -> (Url, u16, String) {
        (self.url, self.status, self.body)
    }
}

#[derive(Clone, Debug, serde::Deserialize)]
pub(crate) struct Request {
    pub url: String,
    #[serde(default)]
    pub form: bool,
    #[serde(default)]
    pub post: bool,
    #[serde(default)]
    pub body: String,
    #[serde(default)]
    pub content_type: String,
}

impl Request {
    pub fn get(url: &str) -> Self {
        Self {
            url: url.to_owned(),
            form: false,
            post: false,
            body: String::new(),
            content_type: String::new(),
        }
    }
}

impl Network {
    pub fn new(policy: NetworkPolicy) -> Self {
        Self {
            #[cfg(test)]
            revalidation_fixture: false,
            events: RequestLog::default(),
            policy,
            frame_origin: None,
            content: ContentPolicy::default(),
            crawl: None,
            script_issues: None,
            comparison_exceptions: None,
            clients: Arc::default(),
            cookie_jar: Arc::default(),
            language: "en".to_owned(),
        }
    }

    pub(crate) fn restrict_frame_origin(&mut self, origin: &str) -> Result<(), BrowserError> {
        let url = self.policy.parse_url(origin)?;
        if url.path() != "/"
            || url.query().is_some()
            || url.fragment().is_some()
            || self
                .frame_origin
                .as_ref()
                .is_some_and(|old| *old != url.origin())
        {
            return Err(BrowserError::ContentPolicy);
        }
        self.frame_origin = Some(url.origin());
        Ok(())
    }

    // Share the pinned transport, never a crawler page's script-visible cookies.
    pub(crate) fn for_crawl(&self, access: Arc<crate::crawl::Access>) -> Self {
        Self {
            policy: self.policy.clone().with_cross_origin_modules(false),
            cookie_jar: Arc::default(),
            crawl: Some(access),
            ..self.clone()
        }
    }

    pub(crate) fn observing(&self) -> bool {
        self.crawl.as_ref().is_some_and(|access| access.observing())
    }

    pub(crate) fn comparison_diagnostics(&self) -> bool {
        self.script_issues.is_some() && self.crawl.as_ref().is_some_and(|a| a.compares_static())
    }

    pub(crate) fn script_limit(&self) -> usize {
        self.crawl
            .as_ref()
            .map_or(crate::script::DEFAULT_SCRIPT_LIMIT, |access| {
                access.script_limit
            })
    }

    // Some script requests fail or are cancelled before a transport future
    // is polled. Preserve that evidence even if the script handles the error.
    pub(crate) fn observation_rejected(&self) {
        if let Some(access) = &self.crawl {
            access.observation_rejected();
        }
    }

    pub fn for_language(&self, language: &str) -> Result<Self, BrowserError> {
        let mut parts = language.split('-');
        let primary = parts.next().unwrap_or_default();
        if language.len() > 63
            || !(1..=8).contains(&primary.len())
            || !primary.bytes().all(|c| c.is_ascii_alphabetic())
            || parts.any(|s| {
                !(1..=8).contains(&s.len()) || !s.bytes().all(|c| c.is_ascii_alphanumeric())
            })
        {
            return Err(BrowserError::Document(
                "expected a language tag such as en or ja-JP".into(),
            ));
        }
        Ok(Self {
            language: language.to_owned(),
            ..self.clone()
        })
    }

    // A single deadline covers DNS, all redirect hops and streaming the body.
    pub async fn fetch(
        &self,
        request: Request,
        source: &Url,
        client: ResponseClient,
    ) -> Result<(ResponseBody, FetchInfo), BrowserError> {
        let mut event = self.events.start(
            &request,
            Some(source),
            !matches!(client, ResponseClient::Fetch),
        );
        let mut info = FetchInfo::default();
        let response = tokio::time::timeout(
            REQUEST_TIMEOUT,
            self.follow(
                request,
                Some(source),
                Destination::Connect,
                None,
                None,
                Some((&mut info, client)),
            ),
        )
        .await
        .unwrap_or(Err(BrowserError::Timeout));
        if let Some(event) = &mut event {
            event.finish(response.as_ref().ok().map(|reply| reply.status));
        }
        // A comparison must not treat a caught fetch/XHR failure as proof
        // that the result is static or absent. This is only diagnostic for
        // opt-in comparisons with script recovery, never a retry.
        if self.comparison_diagnostics() {
            use crate::script::SourceIssue;
            match &response {
                Err(error) => {
                    SourceIssue::classify(error)
                        .unwrap_or(SourceIssue::Failed)
                        .record(self);
                }
                Ok(reply) if reply.status >= 400 => {
                    SourceIssue::Failed.record(self);
                }
                _ => {}
            }
        }
        response.map(|reply| (reply, info))
    }

    pub async fn fetch_for(
        &self,
        request: Request,
        source: Option<&Url>,
        kind: Destination,
    ) -> Result<ResponseBody, BrowserError> {
        tokio::time::timeout(
            REQUEST_TIMEOUT,
            self.follow(request, source, kind, None, None, None),
        )
        .await
        .map_err(|_| BrowserError::Timeout)?
    }

    pub(crate) async fn revalidate_document(
        &self,
        request: Request,
        slot: &mut Option<Box<StoredDocument>>,
    ) -> Result<ResponseBody, BrowserError> {
        tokio::time::timeout(
            REQUEST_TIMEOUT,
            self.follow(request, None, Destination::Document, Some(slot), None, None),
        )
        .await
        .map_err(|_| BrowserError::Timeout)?
    }

    // Anonymous, single-hop transport. The crawler schedules each redirect
    // separately so it has to pass robots, rate and page limits again.
    pub(crate) async fn crawl_get(
        &self,
        origin: &url::Origin,
        target: &Url,
    ) -> Result<reqwest::Response, BrowserError> {
        // Only the outer scheduler may use the single-hop primitive. A
        // scripted observation must always go through the request guard.
        if self.observing() {
            self.observation_rejected();
            return Err(BrowserError::InvalidNavigationTarget);
        }
        let target = self.policy.parse_url(target.as_str())?;
        if target.origin() != *origin {
            return Err(BrowserError::CrossOrigin);
        }
        let client = tokio::time::timeout(REQUEST_TIMEOUT, self.client_for(&target))
            .await
            .map_err(|_| BrowserError::Timeout)??;
        client
            .get(target)
            .header(header::ACCEPT_LANGUAGE, &self.language)
            .send()
            .await
            .map_err(|error| {
                if error.is_timeout() {
                    BrowserError::Timeout
                } else {
                    BrowserError::Http(error.without_url().to_string())
                }
            })
    }

    // Apply the same admission rules before module-cache lookup and at each HTTP hop.
    pub fn check_module_url(&self, target: &Url, source: &Url) -> Result<(), BrowserError> {
        let result = self.validate_module_url(target, source);
        if result.is_err() {
            self.observation_rejected();
        }
        result
    }

    fn validate_module_url(&self, target: &Url, source: &Url) -> Result<(), BrowserError> {
        if target.as_str().len() > 16384 {
            return Err(BrowserError::InvalidNavigationTarget);
        }
        self.policy.parse_url(target.as_str())?;
        if !matches!(source.scheme(), "http" | "https")
            || (source.scheme() == "https" && target.scheme() != "https")
            || (!self.policy.allow_cross_origin_modules && source.origin() != target.origin())
        {
            return Err(BrowserError::CrossOrigin);
        }
        Ok(())
    }

    pub async fn fetch_module(
        &self,
        request: Request,
        source: &Url,
    ) -> Result<(Url, u16, String), BrowserError> {
        if request.post
            || request.form
            || !request.body.is_empty()
            || !request.content_type.is_empty()
        {
            self.observation_rejected();
            return Err(BrowserError::InvalidNavigationTarget);
        }
        self.fetch_for(request, Some(source), Destination::Module)
            .await
            .map(ResponseBody::parts)
    }

    async fn follow(
        &self,
        mut request: Request,
        source: Option<&Url>,
        kind: Destination,
        mut validation: Option<&mut Option<Box<StoredDocument>>>,
        stream: Option<&EventStream>,
        metadata: Option<(&mut FetchInfo, ResponseClient)>,
    ) -> Result<ResponseBody, BrowserError> {
        let module = matches!(kind, Destination::Module);
        let worker = matches!(kind, Destination::Worker);
        if worker
            && (source.is_none()
                || request.post
                || request.form
                || !request.body.is_empty()
                || !request.content_type.is_empty())
        {
            self.observation_rejected();
            return Err(BrowserError::InvalidNavigationTarget);
        }
        let mut observation = match &self.crawl {
            Some(access) => access.observe_script_request(
                source,
                matches!(
                    kind,
                    Destination::Connect | Destination::Script | Destination::Module
                ) && !request.post
                    && !request.form
                    && request.body.is_empty()
                    && validation.is_none(),
            )?,
            None => None,
        };
        if self.crawl.is_some() && (request.post || request.form || !request.body.is_empty()) {
            return Err(BrowserError::InvalidNavigationTarget);
        }
        if request.url.len() > 16384 || request.body.len() > 256 * 1024 {
            return Err(BrowserError::InvalidNavigationTarget);
        }
        let mut target = if let Some(base) = source {
            base.join(&request.url)
                .map_err(|_| BrowserError::InvalidNavigationTarget)?
        } else {
            self.policy.parse_url(&request.url)?
        };
        let mut prior = validation.as_mut().and_then(|slot| slot.take());
        if validation.is_some()
            && (!matches!(kind, Destination::Document)
                || source.is_some()
                || !self.permits_validation(&request, &target))
        {
            validation = None;
        }
        let mut hops = Vec::new();
        for redirects in 0..=MAX_REDIRECTS {
            if self
                .frame_origin
                .as_ref()
                .is_some_and(|origin| *origin != target.origin())
            {
                return Err(BrowserError::CrossOrigin);
            }
            if source.is_some_and(|base| !self.content.request(kind, base, &target)) {
                return Err(BrowserError::ContentPolicy);
            }
            let cors_origin = if let (true, Some(base)) = (module, source) {
                self.check_module_url(&target, base)?;
                (base.origin() != target.origin()).then(|| base.origin().ascii_serialization())
            } else {
                target = self.policy.parse_url(target.as_str())?;
                if source.is_some_and(|base| base.origin() != target.origin()) {
                    return Err(BrowserError::CrossOrigin);
                }
                None
            };
            // The guard covers the response body and is reacquired on every redirect.
            let _permit = match &self.crawl {
                Some(access) => Some(access.subrequest(&target).await?),
                None => None,
            };
            let client = self.client_for(&target).await?;
            let mut builder = if request.post {
                let content_type = match request.content_type.as_str() {
                    "application/json" => "application/json",
                    "application/x-www-form-urlencoded" => "application/x-www-form-urlencoded",
                    _ => "text/plain;charset=UTF-8",
                };
                client
                    .post(target.clone())
                    .header(reqwest::header::CONTENT_TYPE, content_type)
                    .body(request.body.clone())
            } else {
                client.get(target.clone())
            };
            if stream.is_some() {
                builder = builder
                    .header(header::ACCEPT, "text/event-stream")
                    .header(header::CACHE_CONTROL, "no-cache")
                    .header(header::ACCEPT_ENCODING, "identity");
            }
            // Credentials belong to the request, not the cached origin client.
            // Reuse the pinned DNS answers even when a tab visits a prior module host.
            if let Some(origin) = &cors_origin {
                builder = builder.header(header::ORIGIN, origin);
            } else if self.crawl.is_none() {
                if let Some(mut cookies) = self.cookie_jar.cookies(&target) {
                    validation = None;
                    cookies.set_sensitive(true);
                    builder = builder.header(header::COOKIE, cookies);
                }
            }
            let candidate = prior
                .take()
                .filter(|entry| validation.is_some() && entry.matches(&target, &self.language));
            if let Some(entry) = &candidate {
                builder = builder
                    .header(header::IF_NONE_MATCH, entry.tag())
                    .header(header::CACHE_CONTROL, "no-cache");
            }
            // Pacing, slot acquisition and DNS can all suspend this future
            // after admission. Check again before issuing each anonymous GET.
            if let Some(attempt) = &observation {
                attempt.before_send()?;
            }
            let response = builder
                .header(reqwest::header::ACCEPT_LANGUAGE, &self.language)
                .send()
                .await
                .map_err(|error| BrowserError::Http(error.without_url().to_string()))?;
            if let Some(attempt) = &mut observation {
                attempt.response();
            }
            if let Some(access) = &self.crawl {
                access.observe(&response).await;
            }
            if let Some(origin) = &cors_origin {
                let mut values = response
                    .headers()
                    .get_all(header::ACCESS_CONTROL_ALLOW_ORIGIN)
                    .iter();
                let allowed = values.next().is_some_and(|value| {
                    value.as_bytes() == b"*" || value.as_bytes() == origin.as_bytes()
                });
                if !allowed || values.next().is_some() {
                    return Err(BrowserError::Script(
                        "cross-origin module CORS check failed".into(),
                    ));
                }
            } else if self.crawl.is_none() {
                self.cookie_jar.set_cookies(
                    &mut response.headers().get_all(header::SET_COOKIE).iter(),
                    &target,
                );
            }
            if is_redirect(response.status()) {
                // Do not carry validators across any hop, including same-origin hops.
                validation = None;
                if redirects == MAX_REDIRECTS {
                    return Err(BrowserError::TooManyRedirects);
                }
                if !matches!(
                    response.status(),
                    StatusCode::TEMPORARY_REDIRECT | StatusCode::PERMANENT_REDIRECT
                ) {
                    request.post = false;
                }
                let location = response
                    .headers()
                    .get(reqwest::header::LOCATION)
                    .ok_or(BrowserError::MissingRedirectLocation)?
                    .to_str()
                    .map_err(|_| BrowserError::InvalidRedirectLocation)?;
                let next = target
                    .join(location)
                    .map_err(|_| BrowserError::InvalidRedirectLocation)?;
                // Do not follow an anonymous response to another origin, including
                // back to the document where a new request could regain cookies.
                if cors_origin.is_some() && next.origin() != target.origin() {
                    return Err(BrowserError::CrossOrigin);
                }
                if matches!(kind, Destination::Document) {
                    // Never retain Location, search parameters or fragments in
                    // intermediate requests. This trace is for observation only.
                    let mut public = target.clone();
                    public.set_query(None);
                    public.set_fragment(None);
                    hops.push(RedirectHop {
                        url: crate::security::redact_url(&public),
                        status: response.status().as_u16(),
                    });
                }
                target = next;
                continue;
            }
            // An unsolicited or unsuitable 304 follows the ordinary HTTP error path.
            let refreshed = candidate
                .filter(|_| response.status() == StatusCode::NOT_MODIFIED)
                .and_then(|entry| entry.refresh(response.headers()));
            if source.is_none() && !response.status().is_success() && refreshed.is_none() {
                return Err(BrowserError::Http(format!(
                    "server returned HTTP {}",
                    response.status().as_u16()
                )));
            }
            let limit = if worker {
                worker::MAX_BYTES
            } else {
                MAX_RESPONSE_BYTES
            };
            if response
                .content_length()
                .is_some_and(|length| length > limit as u64)
            {
                return Err(BrowserError::ResponseTooLarge);
            }
            let status = if refreshed.is_some() {
                200
            } else {
                response.status().as_u16()
            };
            if response.status().is_success() {
                let headers = response.headers();
                if module && !javascript_mime(headers) {
                    return Err(BrowserError::Script(
                        "module requires a JavaScript MIME type".into(),
                    ));
                }
                if worker && !javascript_mime(headers) {
                    return Err(BrowserError::Script(
                        "worker requires a JavaScript MIME type".into(),
                    ));
                }
                // Initial and dynamically inserted classic scripts share
                // this check on the final response, before reading its body.
                if matches!(kind, Destination::Script)
                    && nosniff(headers)
                    && !javascript_mime(headers)
                {
                    return Err(BrowserError::ContentPolicy);
                }
            }
            let document = matches!(kind, Destination::Document | Destination::Form);
            let content = if document {
                let headers = refreshed
                    .as_ref()
                    .map_or_else(|| response.headers(), |entry| &entry.headers);
                ContentPolicy::from_headers(headers)
            } else {
                ContentPolicy::default()
            };
            if document && self.frame_origin.is_some() {
                // All ancestors of a supported frame have this exact origin.
                let blocked = response
                    .headers()
                    .get_all("x-frame-options")
                    .iter()
                    .any(|value| !value.as_bytes().eq_ignore_ascii_case(b"sameorigin"));
                if blocked || !content.request(Destination::Ancestor, &target, &target) {
                    return Err(BrowserError::ContentPolicy);
                }
            }
            // Only page fetch and XHR request metadata. Do not forward any
            // intermediate redirect headers, documents or script sources.
            let body = if let Some((info, client)) = metadata {
                *info = FetchInfo::read(&response, redirects > 0)?;
                if matches!(client, ResponseClient::Xhr) {
                    read_bounded_body(response, false).await?
                } else {
                    let mut response = response;
                    info.fetch_body(read_bounded_bytes(&mut response).await?)
                }
            } else if let Some(stream) = stream {
                stream.consume(response, &target).await?;
                String::new()
            } else if worker {
                worker::read(response).await?
            } else if let Some(slot) = validation {
                StoredDocument::read(response, refreshed, &target, &self.language, slot).await?
            } else {
                read_bounded_body(response, document).await?
            };
            if let Some(attempt) = observation {
                attempt.complete(status);
            }
            return Ok(ResponseBody {
                url: target,
                status,
                body,
                content,
                redirects: hops,
            });
        }
        Err(BrowserError::TooManyRedirects)
    }
    async fn client_for(&self, url: &Url) -> Result<Client, BrowserError> {
        let host = url.host().ok_or(BrowserError::InvalidNavigationTarget)?;
        let port = url
            .port_or_known_default()
            .ok_or(BrowserError::InvalidNavigationTarget)?;
        self.clients
            .get_or_build(url, self.build_client(host, port))
            .await
    }

    async fn build_client(
        &self,
        host: Host<&str>,
        port: u16,
    ) -> Result<PinnedClient, BrowserError> {
        let resolved = match host {
            Host::Ipv4(address) => vec![SocketAddr::new(IpAddr::V4(address), port)],
            Host::Ipv6(address) => vec![SocketAddr::new(IpAddr::V6(address), port)],
            Host::Domain(domain) => lookup_host((domain, port))
                .await
                .map_err(|error| BrowserError::Dns(error.to_string()))?
                .collect::<Vec<_>>(),
        };
        self.pin_client(host, resolved)
    }

    fn pin_client(
        &self,
        host: Host<&str>,
        mut resolved: Vec<SocketAddr>,
    ) -> Result<PinnedClient, BrowserError> {
        resolved.sort();
        resolved.dedup();
        if resolved.is_empty() {
            return Err(BrowserError::Dns(
                "hostname resolved to no addresses".to_owned(),
            ));
        }
        self.policy.check_resolved_addresses(&resolved)?;

        let mut builder = Client::builder()
            .no_proxy()
            .redirect(Policy::none())
            .timeout(REQUEST_TIMEOUT)
            .connect_timeout(Duration::from_secs(10))
            .pool_max_idle_per_host(2)
            .user_agent(concat!(
                env!("CARGO_PKG_NAME"),
                "/",
                env!("CARGO_PKG_VERSION")
            ));
        let mut check = None;
        if let Host::Domain(domain) = host {
            builder = builder.resolve_to_addrs(domain, &resolved);
            if let Some(interval) = self.policy.dns_recheck {
                check = Some(Box::new(DnsCheck {
                    addresses: resolved.into_boxed_slice(),
                    expires: std::time::Instant::now() + interval,
                }));
            }
        }
        let client = builder
            .build()
            .map_err(|error| BrowserError::Http(error.to_string()))?;
        Ok(PinnedClient { client, check })
    }
}

fn nosniff(headers: &header::HeaderMap) -> bool {
    headers
        .get_all("x-content-type-options")
        .iter()
        .any(|value| {
            value
                .as_bytes()
                .split(|byte| *byte == b',')
                .any(|token| token.trim_ascii().eq_ignore_ascii_case(b"nosniff"))
        })
}

fn javascript_mime(headers: &header::HeaderMap) -> bool {
    let values = headers.get_all(header::CONTENT_TYPE);
    let mut types = values.iter();
    let Some(mime) = types.next().and_then(|value| value.to_str().ok()) else {
        return false;
    };
    types.next().is_none() && javascript_type(mime)
}

fn javascript_type(mime: &str) -> bool {
    let mime = mime.split(';').next().unwrap_or_default();
    matches!(
        mime.trim().to_ascii_lowercase().as_str(),
        "application/ecmascript"
            | "application/javascript"
            | "application/x-ecmascript"
            | "application/x-javascript"
            | "text/ecmascript"
            | "text/javascript"
            | "text/javascript1.0"
            | "text/javascript1.1"
            | "text/javascript1.2"
            | "text/javascript1.3"
            | "text/javascript1.4"
            | "text/javascript1.5"
            | "text/jscript"
            | "text/livescript"
            | "text/x-ecmascript"
            | "text/x-javascript"
    )
}

pub(crate) async fn read_bounded_body(
    mut response: reqwest::Response,
    document: bool,
) -> Result<String, BrowserError> {
    let body = read_bounded_bytes(&mut response).await?;
    let content_type = response
        .headers()
        .get(reqwest::header::CONTENT_TYPE)
        .map(|value| value.to_str().unwrap_or_default())
        .unwrap_or("text/html");
    decode_body(body, content_type, document)
}

pub(crate) async fn read_bounded_bytes(
    response: &mut reqwest::Response,
) -> Result<Vec<u8>, BrowserError> {
    read_bytes_with_limit(response, MAX_RESPONSE_BYTES).await
}

async fn read_bytes_with_limit(
    response: &mut reqwest::Response,
    limit: usize,
) -> Result<Vec<u8>, BrowserError> {
    let mut body = Vec::new();
    while let Some(chunk) = response
        .chunk()
        .await
        .map_err(|error| BrowserError::Http(error.without_url().to_string()))?
    {
        if body.len().saturating_add(chunk.len()) > limit {
            return Err(BrowserError::ResponseTooLarge);
        }
        body.extend_from_slice(&chunk);
    }
    Ok(body)
}

fn decode_body(
    mut body: Vec<u8>,
    content_type: &str,
    document: bool,
) -> Result<String, BrowserError> {
    // Script sources and text XHR receive UTF-8 strings.
    if !document {
        return decode_bounded(body, UTF_8, MAX_RESPONSE_BYTES);
    }
    let media = content_type.split(';').next().unwrap_or_default().trim();
    let html = media.eq_ignore_ascii_case("text/html")
        || media.eq_ignore_ascii_case("application/xhtml+xml");
    let encoding = if let Some((encoding, skip)) = Encoding::for_bom(&body) {
        body.drain(..skip);
        encoding
    } else {
        charset_parameter(content_type)
            .or_else(|| if html { meta_charset(&body) } else { None })
            .unwrap_or(UTF_8)
    };
    let decoded = decode_bounded(body, encoding, MAX_RESPONSE_BYTES)?;
    if html {
        Ok(decoded)
    } else {
        text_document(&decoded)
    }
}

fn charset_parameter(value: &str) -> Option<&'static Encoding> {
    // A semicolon inside a quoted parameter does not start a new parameter.
    let mut quote = None;
    let mut escaped = false;
    let parameters = value.split(|c| {
        if escaped {
            escaped = false;
        } else if let Some(end) = quote {
            if c == end {
                quote = None;
            } else {
                escaped = c == '\\';
            }
        } else if matches!(c, '"' | '\'') {
            quote = Some(c);
        } else {
            return c == ';';
        }
        false
    });
    for parameter in parameters {
        let Some((name, value)) = parameter.split_once('=') else {
            continue;
        };
        if name.trim().eq_ignore_ascii_case("charset") {
            let value = value.trim().trim_matches(['"', '\'']);
            return Encoding::for_label(value.as_bytes());
        }
    }
    None
}

fn meta_charset(body: &[u8]) -> Option<&'static Encoding> {
    // Parse only the prefix, and only when it might contain a declaration.
    // html5ever keeps raw scripts, comments and body content out of this scan.
    let prefix = &body[..body.len().min(1024)];
    if !prefix.windows(5).any(|w| w.eq_ignore_ascii_case(b"<meta")) {
        return None;
    }
    let parsed = scraper::Html::parse_document(&String::from_utf8_lossy(prefix));
    let head = parsed
        .root_element()
        .child_elements()
        .find(|el| el.value().name() == "head")?;
    for meta in head
        .child_elements()
        .filter(|el| el.value().name() == "meta")
    {
        let label = if let Some(charset) = meta.attr("charset") {
            Encoding::for_label(charset.as_bytes())
        } else if meta
            .attr("http-equiv")
            .is_some_and(|s| s.trim().eq_ignore_ascii_case("content-type"))
        {
            meta.attr("content").and_then(charset_parameter)
        } else {
            None
        };
        if let Some(encoding) = label {
            return Some(if encoding == UTF_16BE || encoding == UTF_16LE {
                UTF_8
            } else if encoding == X_USER_DEFINED {
                WINDOWS_1252
            } else {
                encoding
            });
        }
    }
    None
}

fn decode_bounded(
    mut bytes: Vec<u8>,
    encoding: &'static Encoding,
    limit: usize,
) -> Result<String, BrowserError> {
    if bytes.len() > limit {
        return Err(BrowserError::ResponseTooLarge);
    }
    if encoding == UTF_8 {
        match String::from_utf8(bytes) {
            Ok(text) => return Ok(text),
            Err(error) => bytes = error.into_bytes(),
        }
    }
    transcode_bounded(&bytes, encoding, limit)
}

/// Decode a complete in-memory body, without copying its backing buffer.
/// Fetch and Blob consume one leading UTF-8 BOM, including on a subview.
pub(crate) fn decode_body_view(bytes: &[u8]) -> Result<String, BrowserError> {
    if bytes.len() > MAX_RESPONSE_BYTES {
        return Err(BrowserError::ResponseTooLarge);
    }
    let bytes = bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(bytes);
    match std::str::from_utf8(bytes) {
        Ok(text) => Ok(text.to_owned()),
        Err(_) => transcode_bounded(bytes, UTF_8, MAX_RESPONSE_BYTES),
    }
}

fn transcode_bounded(
    bytes: &[u8],
    encoding: &'static Encoding,
    limit: usize,
) -> Result<String, BrowserError> {
    // decode_to_string cannot reallocate. Leave room for a final code point
    // and enforce the byte limit even when decoding expands the input.
    let mut decoder = encoding.new_decoder_without_bom_handling();
    let capacity = decoder
        .max_utf8_buffer_length(bytes.len())
        .ok_or(BrowserError::ResponseTooLarge)?
        .clamp(4, limit + 4);
    let mut decoded = String::with_capacity(capacity);
    let (status, _, _) = decoder.decode_to_string(bytes, &mut decoded, true);
    if matches!(status, CoderResult::OutputFull) || decoded.len() > limit {
        return Err(BrowserError::ResponseTooLarge);
    }
    Ok(decoded)
}

fn text_document(text: &str) -> Result<String, BrowserError> {
    let mut size = "<pre>\n</pre>".len() + text.len();
    for byte in text.bytes() {
        size += match byte {
            b'&' => 4,
            b'<' | b'>' => 3,
            _ => 0,
        };
    }
    if size > MAX_RESPONSE_BYTES {
        return Err(BrowserError::ResponseTooLarge);
    }
    let mut html = String::with_capacity(size);
    html.push_str("<pre>\n");
    for ch in text.chars() {
        match ch {
            '&' => html.push_str("&amp;"),
            '<' => html.push_str("&lt;"),
            '>' => html.push_str("&gt;"),
            _ => html.push(ch),
        }
    }
    html.push_str("</pre>");
    Ok(html)
}

pub(crate) fn is_redirect(status: StatusCode) -> bool {
    matches!(
        status,
        StatusCode::MOVED_PERMANENTLY
            | StatusCode::FOUND
            | StatusCode::SEE_OTHER
            | StatusCode::TEMPORARY_REDIRECT
            | StatusCode::PERMANENT_REDIRECT
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        future::{pending, ready, Future},
        pin::Pin,
        task::{Context, Poll, Waker},
    };

    // Drive a single step without relying on DNS, scheduler timing or sleeps.
    fn step<F: Future>(future: Pin<&mut F>) -> Poll<F::Output> {
        future.poll(&mut Context::from_waker(Waker::noop()))
    }

    fn permanent_pin(client: &Client) -> PinnedClient {
        PinnedClient {
            client: client.clone(),
            check: None,
        }
    }

    fn expire(cache: &OriginClients, url: &Url) {
        let mut ready = cache.ready.lock().unwrap();
        let key = &url[..url::Position::BeforePath];
        ready.get_mut(key).unwrap().check.as_mut().unwrap().expires = std::time::Instant::now();
    }

    #[tokio::test]
    async fn expired_dns_pins_require_identical_validated_answers() {
        let policy = NetworkPolicy::new(false).with_dns_recheck(30).unwrap();
        let url = policy.parse_url("https://example.org/start").unwrap();
        let host = url.host().unwrap();
        let network = Network::new(policy);
        let cache = &network.clients;
        let a = "1.1.1.1:443".parse().unwrap();
        let b = "8.8.8.8:443".parse().unwrap();
        let local = "127.0.0.1:443".parse().unwrap();
        let pin = |answers| network.pin_client(host.clone(), answers);
        cache
            .get_or_build(&url, ready(pin(vec![b, a])))
            .await
            .unwrap();
        let mut hit = std::pin::pin!(cache.get_or_build(&url, pending()));
        assert!(matches!(step(hit.as_mut()), Poll::Ready(Ok(_))));
        expire(cache, &url);
        for failure in [
            pin(vec![]),
            pin(vec![a, b, local]),
            pin(vec![a]),
            pin(vec![b]),
            Err(BrowserError::Dns("offline".into())),
        ] {
            assert!(cache.get_or_build(&url, ready(failure)).await.is_err());
            assert!(cache.lookup("https://example.org").unwrap().is_none());
            assert_eq!(cache.ready.lock().unwrap().len(), 1);
        }
        cache
            .get_or_build(&url, ready(pin(vec![a, b, a])))
            .await
            .unwrap();
        assert!(cache.lookup("https://example.org").unwrap().is_some());
    }

    #[tokio::test]
    async fn cancelled_dns_recheck_cannot_extend_an_expired_pin() {
        let policy = NetworkPolicy::new(false).with_dns_recheck(60).unwrap();
        let url = policy.parse_url("https://example.org/").unwrap();
        let network = Network::new(policy);
        let cache = &network.clients;
        let pin = || network.pin_client(url.host().unwrap(), vec!["1.1.1.1:443".parse().unwrap()]);
        cache.get_or_build(&url, ready(pin())).await.unwrap();
        expire(cache, &url);
        {
            let mut refresh = std::pin::pin!(cache.get_or_build(&url, pending()));
            assert!(step(refresh.as_mut()).is_pending());
        }
        let (release, gate) = tokio::sync::oneshot::channel();
        let mut retry = std::pin::pin!(cache.get_or_build(&url, async { gate.await.unwrap() }));
        let mut duplicate = std::pin::pin!(cache.get_or_build(&url, pending()));
        assert!(step(retry.as_mut()).is_pending());
        assert!(step(duplicate.as_mut()).is_pending());
        assert!(release.send(pin()).is_ok());
        assert!(matches!(step(retry.as_mut()), Poll::Ready(Ok(_))));
        assert!(matches!(step(duplicate.as_mut()), Poll::Ready(Ok(_))));
    }

    #[test]
    fn dns_checks_only_apply_to_opted_in_domain_names() {
        let default = NetworkPolicy::new(false);
        for invalid in [0, 29, 86401] {
            assert!(default.clone().with_dns_recheck(invalid).is_err());
        }
        let addr = "1.1.1.1:443".parse().unwrap();
        let network = Network::new(default.clone());
        assert!(network
            .pin_client(Host::Domain("example.org"), vec![addr])
            .unwrap()
            .check
            .is_none());
        let network = Network::new(default.with_dns_recheck(86400).unwrap());
        assert!(network
            .pin_client(Host::Ipv4("1.1.1.1".parse().unwrap()), vec![addr])
            .unwrap()
            .check
            .is_none());
    }

    #[tokio::test]
    async fn origin_keys_reuse_only_the_same_normalized_authority() {
        let network = Network::new(NetworkPolicy::new(true));
        let other_language = network.for_language("fr").unwrap();
        // IP literals exercise the real builder without a DNS lookup or GET.
        for (input, expected) in [
            ("http://127.0.0.1:80/first", 1),
            ("http://127.0.0.1/next?q=1#view", 1),
            ("http://127.0.0.1:8080/", 2),
            ("https://127.0.0.1:8080/", 3),
            ("https://[::1]:443/", 4),
            ("https://[0:0:0:0:0:0:0:1]/", 4),
        ] {
            let url = network.policy.parse_url(input).unwrap();
            other_language.client_for(&url).await.unwrap();
            assert_eq!(network.clients.ready.lock().unwrap().len(), expected);
        }
    }

    #[tokio::test]
    async fn cached_hit_progresses_during_a_miss_and_cancelled_lookups_leave_no_pin() {
        let cache = OriginClients::default();
        let policy = NetworkPolicy::new(false);
        let warm = policy.parse_url("https://EXAMPLE.org:443/first").unwrap();
        let same = policy.parse_url("https://example.org/next").unwrap();
        let cold = policy.parse_url("https://other.example.org/").unwrap();
        let client = Client::builder().no_proxy().build().unwrap();
        cache
            .get_or_build(&warm, ready(Ok(permanent_pin(&client))))
            .await
            .unwrap();

        {
            let mut miss = std::pin::pin!(cache.get_or_build(&cold, pending()));
            assert!(step(miss.as_mut()).is_pending());
            let mut hit = std::pin::pin!(cache.get_or_build(&same, pending()));
            assert!(matches!(step(hit.as_mut()), Poll::Ready(Ok(_))));
        } // Dropping the uncompleted miss releases the builder permit.
        assert_eq!(cache.ready.lock().unwrap().len(), 1);
        let mut retry =
            std::pin::pin!(cache.get_or_build(&cold, ready(Ok(permanent_pin(&client)))));
        assert!(matches!(step(retry.as_mut()), Poll::Ready(Ok(_))));
    }

    #[tokio::test]
    async fn queued_misses_recheck_the_last_slot_and_share_the_winning_pin() {
        let cache = OriginClients::default();
        let policy = NetworkPolicy::new(false);
        let client = Client::builder().no_proxy().build().unwrap();
        let last = policy.parse_url("https://last.example.org/").unwrap();
        let extra = policy.parse_url("https://extra.example.org/").unwrap();
        let denied = ready(Err(BrowserError::Dns("failed resolution".into())));
        assert!(cache.get_or_build(&extra, denied).await.is_err());
        for port in 8000..8031 {
            let url = policy
                .parse_url(&format!("https://example.org:{port}/"))
                .unwrap();
            cache
                .get_or_build(&url, ready(Ok(permanent_pin(&client))))
                .await
                .unwrap();
        }

        let (release, gate) = tokio::sync::oneshot::channel();
        let mut first =
            std::pin::pin!(cache.get_or_build(&last, async { Ok(gate.await.unwrap()) }));
        let mut duplicate = std::pin::pin!(cache.get_or_build(&last, pending()));
        let mut overflow = std::pin::pin!(cache.get_or_build(&extra, pending()));
        for pending in [
            step(first.as_mut()),
            step(duplicate.as_mut()),
            step(overflow.as_mut()),
        ] {
            assert!(pending.is_pending());
        }
        assert!(release.send(permanent_pin(&client)).is_ok());
        assert!(matches!(step(first.as_mut()), Poll::Ready(Ok(_))));
        assert!(matches!(step(duplicate.as_mut()), Poll::Ready(Ok(_))));
        assert!(matches!(
            step(overflow.as_mut()),
            Poll::Ready(Err(BrowserError::TooManyOrigins))
        ));
        assert_eq!(cache.ready.lock().unwrap().len(), 32);
    }

    #[tokio::test]
    async fn frame_origin_never_relaxes_the_transport_policy_or_changes_origin() {
        let mut network = Network::new(NetworkPolicy::new(false));
        for invalid in [
            "https://example.org/path",
            "https://example.org/?q=1",
            "https://example.org/#x",
            "https://127.0.0.1",
        ] {
            assert!(network.restrict_frame_origin(invalid).is_err());
        }
        network
            .restrict_frame_origin("https://example.org")
            .unwrap();
        network
            .restrict_frame_origin("https://example.org:443")
            .unwrap();
        for other in [
            "https://other.example.org",
            "http://example.org",
            "https://example.org:444",
        ] {
            assert!(network.restrict_frame_origin(other).is_err());
        }
    }

    #[tokio::test]
    async fn module_opt_in_preserves_url_policy_and_limits_requests_to_get() {
        let source = Url::parse("https://app.example.org/index").unwrap();
        let target = Url::parse("https://cdn.example.org/source.js").unwrap();
        let policy = NetworkPolicy::new(false).with_cross_origin_modules(true);
        let network = Network::new(policy.clone());
        network.check_module_url(&target, &source).unwrap();
        for blocked in [
            "http://cdn.example.org/source.js",
            "https://127.0.0.1/source.js",
            "https://user@cdn.example.org/source.js",
            "data:text/javascript,export%20default%201",
        ] {
            assert!(network
                .check_module_url(&Url::parse(blocked).unwrap(), &source)
                .is_err());
        }
        assert!(Network::new(policy.with_cross_origin_modules(false))
            .check_module_url(&target, &source)
            .is_err());
        // A blocked local target also ensures a failed assertion cannot trigger external I/O.
        let request = || Request::get("https://127.0.0.1/unused");
        for invalid in [
            Request {
                post: true,
                ..request()
            },
            Request {
                form: true,
                ..request()
            },
            Request {
                body: "data".into(),
                ..request()
            },
            Request {
                content_type: "text/plain".into(),
                ..request()
            },
        ] {
            assert!(matches!(
                network.fetch_module(invalid, &source).await,
                Err(BrowserError::InvalidNavigationTarget)
            ));
        }
    }

    #[test]
    fn cookie_prefixes_require_explicit_attributes_and_partitioning_is_not_downgraded() {
        let jar = Cookies::default();
        let url = Url::parse("https://example.org/").unwrap();
        for input in [
            "__Secure-a=1",
            "__host-b=2; Secure",
            "__Host-b=3; Path=/; Secure; Domain=example.org",
            "__Host-c=4; Secure; Path=/a",
            "__Http-d=5; Secure",
            "__Host-Http-e=6; Secure; Path=/",
            "a=1; SameSite=None",
            "b=2; Secure; Partitioned",
        ] {
            jar.store(&url, input, false);
        }
        assert_eq!(jar.values(&url.join("/a").unwrap(), false), "");
        jar.store(&url, "__Host-theme=dark; Secure; Path=/", false);
        jar.store(&url, "__Http-view=full; Secure; HttpOnly", false);
        assert_eq!(jar.values(&url, true), "__Host-theme=dark");
        assert!(jar.values(&url, false).contains("__Http-view=full"));
    }

    #[test]
    fn scripts_cannot_inspect_or_overwrite_http_only_cookies() {
        let jar = Cookies::default();
        let url = Url::parse("https://app.example.org/home").unwrap();
        jar.store(&url, "sid=member; Path=/; Secure; HttpOnly", false);
        jar.store(&url, "sid=replaced; Path=/", true);
        jar.store(&url, "color=green; Path=/", true);
        jar.store(&url, "other=bad; Domain=example.org", true);
        assert_eq!(jar.values(&url, true), "color=green");
        assert!(jar
            .values(&url, false)
            .split("; ")
            .any(|pair| pair == "sid=member"));
        assert!(jar
            .values(&Url::parse("https://sub.app.example.org/").unwrap(), false)
            .is_empty());
    }

    #[test]
    fn body_decoding_limits_both_raw_and_expanded_bytes() {
        let mut bytes = vec![b'a'; MAX_RESPONSE_BYTES + 1];
        bytes[..3].copy_from_slice(b"\xef\xbb\xbf");
        assert!(decode_body_view(&bytes).is_err());
        assert_eq!(
            decode_body_view(&bytes[..MAX_RESPONSE_BYTES])
                .unwrap()
                .len(),
            MAX_RESPONSE_BYTES - 3
        );
        let invalid = vec![0xff; MAX_RESPONSE_BYTES / 3 + 1];
        assert!(decode_body_view(&invalid).is_err());
        assert_eq!(
            decode_body_view(&invalid[1..]).unwrap().len(),
            MAX_RESPONSE_BYTES / 3 * 3
        );
    }

    fn document(bytes: &[u8], content_type: &str) -> String {
        decode_body(bytes.to_vec(), content_type, true).unwrap()
    }

    #[test]
    fn bom_precedes_http_and_http_precedes_html() {
        let text = "שלום मराठी 🌍";
        let mut utf16 = vec![0xfe, 0xff];
        utf16.extend(text.encode_utf16().flat_map(u16::to_be_bytes));
        assert_eq!(document(&utf16, "text/html; charset=windows-1251"), text);
        assert_eq!(
            document(b"\xef\xbb\xbfhello", "text/html; charset=latin1"),
            "hello"
        );
        assert_eq!(
            document(
                b"<meta charset=utf-8><p>\x93\xfa\x96\x7b\x8c\xea",
                r#"TEXT/HTML; title="x; charset=iso-8859-1"; CHARSET = "Shift_JIS""#
            ),
            "<meta charset=utf-8><p>日本語"
        );
    }

    #[test]
    fn html_head_declarations_support_legacy_encodings() {
        let bytes = b"<meta content='text/html; charset=\"windows-1251\"' HTTP-EQUIV='Content-Type'><p>\xcf\xf0\xe8\xe2\xe5\xf2";
        assert!(document(bytes, "text/html").ends_with("Привет"));
        let bytes = b"<META CHARSET='iso-8859-1'><p>caf\xe9 \x80";
        assert!(document(bytes, "text/html; charset=unknown").ends_with("café €"));
        let utf8 = "<meta charset=utf-16><p>العربية";
        assert_eq!(document(utf8.as_bytes(), "text/html"), utf8);
    }

    #[test]
    fn misplaced_or_quoted_declarations_do_not_override_utf8() {
        let html = r#"<!-- <meta charset=latin1> -->
            <script>const markup = "<meta charset=Shift_JIS>"</script>
            <meta content="text/html; charset=windows-1251">
            <body><meta charset=latin1><p>東京 Ελληνικά हिंदी"#;
        assert_eq!(document(html.as_bytes(), "text/html"), html);
        let late = format!("{}<meta charset=latin1><p>ไทย", " ".repeat(1024));
        assert_eq!(document(late.as_bytes(), "text/html"), late);
        assert_eq!(document(b"bad\xff", "text/html"), "bad\u{fffd}");
    }

    #[test]
    fn non_html_documents_are_literal_text() {
        let text = r#"{"data":"</pre><script>bad()</script><a href='/'>猫 &amp;</a>"}"#;
        for mime in [
            "text/plain",
            "Application/JSON; charset=utf-8",
            "application/ld+json",
        ] {
            let html = document(text.as_bytes(), mime);
            let parsed = scraper::Html::parse_document(&html);
            let elements = scraper::Selector::parse("a,script").unwrap();
            assert!(parsed.select(&elements).next().is_none());
            assert_eq!(parsed.root_element().text().collect::<String>(), text);
            assert_eq!(
                decode_body(text.as_bytes().to_vec(), mime, false).unwrap(),
                text
            );
        }
    }

    #[tokio::test]
    async fn form_responses_are_documents_even_with_a_source_origin() {
        use tokio::{
            io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
            net::TcpListener,
        };
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let url = Url::parse(&format!("http://{}/", listener.local_addr().unwrap())).unwrap();
        let text = "<script>bad()</script>";
        let server = tokio::spawn(async move {
            for _ in 0..2 {
                let (stream, _) = listener.accept().await.unwrap();
                let (read, mut write) = stream.into_split();
                let mut lines = BufReader::new(read).lines();
                while lines
                    .next_line()
                    .await
                    .unwrap()
                    .is_some_and(|s| !s.is_empty())
                {}
                let reply = format!(
                    "HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{text}",
                    text.len()
                );
                write.write_all(reply.as_bytes()).await.unwrap();
            }
        });
        let network = Network::new(NetworkPolicy::new(true));
        for form in [true, false] {
            let request = Request {
                form,
                ..Request::get("/")
            };
            let kind = if form {
                Destination::Form
            } else {
                Destination::Connect
            };
            let response = network
                .fetch_for(request, Some(&url), kind)
                .await
                .unwrap()
                .body;
            if form {
                assert_eq!(response, "<pre>\n&lt;script&gt;bad()&lt;/script&gt;</pre>");
            } else {
                assert_eq!(response, text);
            }
        }
        server.await.unwrap();
    }

    #[test]
    fn expansion_cannot_bypass_the_response_limit() {
        assert!(matches!(
            decode_body(
                vec![0xe9; MAX_RESPONSE_BYTES / 2 + 1],
                "text/html; charset=latin1",
                true
            ),
            Err(BrowserError::ResponseTooLarge)
        ));
        assert!(matches!(
            text_document(&"&".repeat(MAX_RESPONSE_BYTES / 5)),
            Err(BrowserError::ResponseTooLarge)
        ));
    }
}
