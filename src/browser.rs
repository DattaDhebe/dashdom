use std::{
    collections::HashMap,
    net::{IpAddr, SocketAddr},
    sync::Arc,
    time::Duration,
};

use reqwest::{cookie::Jar, redirect::Policy, Client, StatusCode};
use thiserror::Error;
use tokio::net::lookup_host;
use url::{Host, Url};

use crate::{
    document::{self, ExtractedElement, PageSnapshot},
    security::{NetworkPolicy, UrlPolicyError},
};

const MAX_REDIRECTS: usize = 10;
const MAX_RESPONSE_BYTES: usize = 8 * 1024 * 1024;
const MAX_CACHED_ORIGIN_CLIENTS: usize = 32;
const MAX_HISTORY_ENTRIES: usize = 50;
const REQUEST_TIMEOUT: Duration = Duration::from_secs(30);

#[derive(Debug, Error)]
pub enum BrowserError {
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
}

struct Page {
    url: Url,
    status: u16,
    html: String,
    generation: u64,
}

pub struct Browser {
    policy: NetworkPolicy,
    clients: HashMap<String, Client>,
    cookie_jar: Arc<Jar>,
    page: Option<Page>,
    generation: u64,
    history: Vec<Url>,
    history_index: usize,
}

impl Browser {
    pub fn new(policy: NetworkPolicy) -> Self {
        Self {
            policy,
            clients: HashMap::new(),
            cookie_jar: Arc::new(Jar::default()),
            page: None,
            generation: 0,
            history: Vec::new(),
            history_index: 0,
        }
    }

    pub async fn navigate(&mut self, address: &str) -> Result<PageSnapshot, BrowserError> {
        let (url, status, html) = self.fetch(address).await?;
        self.record_history(url.clone());
        Ok(self.install_page(url, status, html))
    }

    pub async fn go_back(&mut self) -> Result<PageSnapshot, BrowserError> {
        if self.history.is_empty() || self.history_index == 0 {
            return Err(BrowserError::NoHistoryEntry);
        }
        let target_index = self.history_index - 1;
        let target = self.history[target_index].to_string();
        let (url, status, html) = self.fetch(&target).await?;
        self.history_index = target_index;
        Ok(self.install_page(url, status, html))
    }

    pub async fn go_forward(&mut self) -> Result<PageSnapshot, BrowserError> {
        let target_index = self.history_index + 1;
        if target_index >= self.history.len() {
            return Err(BrowserError::NoHistoryEntry);
        }
        let target = self.history[target_index].to_string();
        let (url, status, html) = self.fetch(&target).await?;
        self.history_index = target_index;
        Ok(self.install_page(url, status, html))
    }

    fn record_history(&mut self, url: Url) {
        if !self.history.is_empty() {
            self.history.truncate(self.history_index + 1);
        }
        self.history.push(url);
        if self.history.len() > MAX_HISTORY_ENTRIES {
            self.history.remove(0);
        }
        self.history_index = self.history.len() - 1;
    }

    fn install_page(&mut self, url: Url, status: u16, html: String) -> PageSnapshot {
        self.generation = self.generation.wrapping_add(1);
        let page = Page {
            url,
            status,
            html,
            generation: self.generation,
        };
        let snapshot = document::snapshot(&page.url, page.status, &page.html, page.generation);
        self.page = Some(page);
        snapshot
    }

    async fn fetch(&mut self, address: &str) -> Result<(Url, u16, String), BrowserError> {
        let mut target = self.policy.parse_url(address)?;
        let mut redirects = 0;
        loop {
            let client = self.client_for(&target).await?;
            let response = client
                .get(target.clone())
                .header(
                    reqwest::header::ACCEPT,
                    "text/html,application/xhtml+xml,text/plain;q=0.8,*/*;q=0.1",
                )
                .send()
                .await
                .map_err(|error| BrowserError::Http(error.without_url().to_string()))?;

            if is_redirect(response.status()) {
                if redirects >= MAX_REDIRECTS {
                    return Err(BrowserError::TooManyRedirects);
                }
                let location = response
                    .headers()
                    .get(reqwest::header::LOCATION)
                    .ok_or(BrowserError::MissingRedirectLocation)?
                    .to_str()
                    .map_err(|_| BrowserError::InvalidRedirectLocation)?;
                target = target
                    .join(location)
                    .map_err(|_| BrowserError::InvalidRedirectLocation)?;
                target = self.policy.parse_url(target.as_str())?;
                redirects += 1;
                continue;
            }

            if !response.status().is_success() {
                return Err(BrowserError::Http(format!(
                    "server returned HTTP {}",
                    response.status().as_u16()
                )));
            }
            if response
                .content_length()
                .is_some_and(|length| length > MAX_RESPONSE_BYTES as u64)
            {
                return Err(BrowserError::ResponseTooLarge);
            }
            let status = response.status().as_u16();
            let final_url = target;
            let html = read_bounded_body(response).await?;
            return Ok((final_url, status, html));
        }
    }

    pub fn snapshot(&self) -> Result<PageSnapshot, BrowserError> {
        let page = self.page.as_ref().ok_or(BrowserError::NoCurrentPage)?;
        Ok(document::snapshot(
            &page.url,
            page.status,
            &page.html,
            page.generation,
        ))
    }

    pub fn extract(
        &self,
        selector: &str,
        limit: usize,
    ) -> Result<Vec<ExtractedElement>, BrowserError> {
        let page = self.page.as_ref().ok_or(BrowserError::NoCurrentPage)?;
        document::extract(&page.html, selector, limit).map_err(BrowserError::InvalidSelector)
    }

    pub async fn click_link(&mut self, reference: &str) -> Result<PageSnapshot, BrowserError> {
        let page = self.page.as_ref().ok_or(BrowserError::NoCurrentPage)?;
        let href = document::link_for_reference(&page.html, page.generation, reference)
            .map_err(BrowserError::InvalidElementReference)?;
        let target = page
            .url
            .join(&href)
            .map_err(|_| BrowserError::InvalidNavigationTarget)?;
        self.navigate(target.as_str()).await
    }

    pub fn clear(&mut self) {
        self.page = None;
        self.generation = self.generation.wrapping_add(1);
    }

    async fn client_for(&mut self, url: &Url) -> Result<Client, BrowserError> {
        let host = url.host().ok_or(BrowserError::InvalidNavigationTarget)?;
        let port = url
            .port_or_known_default()
            .ok_or(BrowserError::InvalidNavigationTarget)?;
        let key = format!("{}://{}:{port}", url.scheme(), host);
        if let Some(client) = self.clients.get(&key) {
            return Ok(client.clone());
        }
        if self.clients.len() >= MAX_CACHED_ORIGIN_CLIENTS {
            return Err(BrowserError::TooManyOrigins);
        }

        let mut resolved = match host {
            Host::Ipv4(address) => vec![SocketAddr::new(IpAddr::V4(address), port)],
            Host::Ipv6(address) => vec![SocketAddr::new(IpAddr::V6(address), port)],
            Host::Domain(domain) => lookup_host((domain, port))
                .await
                .map_err(|error| BrowserError::Dns(error.to_string()))?
                .collect::<Vec<_>>(),
        };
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
            .cookie_provider(self.cookie_jar.clone())
            .user_agent(concat!(
                env!("CARGO_PKG_NAME"),
                "/",
                env!("CARGO_PKG_VERSION")
            ));
        if let Host::Domain(domain) = host {
            builder = builder.resolve_to_addrs(domain, &resolved);
        }
        let client = builder
            .build()
            .map_err(|error| BrowserError::Http(error.to_string()))?;
        self.clients.insert(key, client.clone());
        Ok(client)
    }
}

async fn read_bounded_body(mut response: reqwest::Response) -> Result<String, BrowserError> {
    let mut body = Vec::new();
    while let Some(chunk) = response
        .chunk()
        .await
        .map_err(|error| BrowserError::Http(error.without_url().to_string()))?
    {
        if body.len().saturating_add(chunk.len()) > MAX_RESPONSE_BYTES {
            return Err(BrowserError::ResponseTooLarge);
        }
        body.extend_from_slice(&chunk);
    }
    Ok(String::from_utf8_lossy(&body).into_owned())
}

fn is_redirect(status: StatusCode) -> bool {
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

    #[test]
    fn redirect_statuses_are_explicitly_recognized() {
        assert!(is_redirect(StatusCode::FOUND));
        assert!(is_redirect(StatusCode::TEMPORARY_REDIRECT));
        assert!(!is_redirect(StatusCode::OK));
        assert!(!is_redirect(StatusCode::BAD_REQUEST));
    }

    #[test]
    fn clear_discards_the_page_and_invalidates_its_references() {
        let mut browser = Browser::new(NetworkPolicy::new(false));
        browser.page = Some(Page {
            url: Url::parse("https://example.com/").expect("valid URL"),
            status: 200,
            html: "<a href='/next'>next</a>".to_owned(),
            generation: 1,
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
    }

    #[test]
    fn cookie_jars_are_isolated_between_browser_instances() {
        use reqwest::cookie::CookieStore;

        let url = Url::parse("https://example.com/").expect("valid URL");
        let first = Browser::new(NetworkPolicy::new(false));
        let second = Browser::new(NetworkPolicy::new(false));
        first.cookie_jar.add_cookie_str("session=first", &url);
        assert_eq!(
            first
                .cookie_jar
                .cookies(&url)
                .and_then(|value| value.to_str().ok().map(str::to_owned))
                .as_deref(),
            Some("session=first")
        );
        assert!(second.cookie_jar.cookies(&url).is_none());
    }

    #[tokio::test]
    async fn navigates_to_a_link_and_rejects_the_previous_page_reference() {
        use tokio::{
            io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
            net::TcpListener,
        };

        let listener = TcpListener::bind("127.0.0.1:0")
            .await
            .expect("bind fixture");
        let address = listener.local_addr().expect("fixture address");
        let fixture = tokio::spawn(async move {
            for body in [
                "<a href='/next'>Next page</a>",
                "<h1>Arrived</h1>",
                "<a href='/next'>Next page</a>",
                "<h1>Arrived</h1>",
                "<h1>New branch</h1>",
            ] {
                let (stream, _) = listener.accept().await.expect("accept request");
                let mut reader = BufReader::new(stream);
                loop {
                    let mut line = Vec::new();
                    reader
                        .read_until(b'\n', &mut line)
                        .await
                        .expect("read request");
                    if line == b"\r\n" || line.is_empty() {
                        break;
                    }
                }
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

        let mut browser = Browser::new(NetworkPolicy::new(true));
        let first = browser
            .navigate(&format!("http://{address}/"))
            .await
            .expect("navigate to fixture");
        assert_eq!(first.elements[0].reference, "g1-e0");

        let second = browser
            .click_link("g1-e0")
            .await
            .expect("follow current link");
        assert!(second.text.contains("Arrived"));
        let back = browser.go_back().await.expect("navigate back");
        assert!(back.text.contains("Next page"));
        let forward = browser.go_forward().await.expect("navigate forward");
        assert!(forward.text.contains("Arrived"));
        let branch = browser
            .navigate(&format!("http://{address}/branch"))
            .await
            .expect("navigate to new branch");
        assert!(branch.text.contains("New branch"));
        assert!(matches!(
            browser.go_forward().await,
            Err(BrowserError::NoHistoryEntry)
        ));
        assert!(matches!(
            browser.click_link("g1-e0").await,
            Err(BrowserError::InvalidElementReference(_))
        ));
        fixture.await.expect("fixture task");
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
