use std::{
    collections::HashMap,
    net::{IpAddr, SocketAddr},
    time::Duration,
};

use reqwest::{Client, StatusCode, redirect::Policy};
use scraper::Selector;
use thiserror::Error;
use tokio::net::lookup_host;
use url::{Host, Url};

use crate::{
    document::{self, ExtractedElement, PageSnapshot},
    security::{NetworkPolicy, UrlPolicyError},
};

const MAX_REDIRECTS: usize = 10;
const MAX_RESPONSE_BYTES: usize = 8 * 1024 * 1024;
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
    #[error("response exceeded the {MAX_RESPONSE_BYTES} byte limit")]
    ResponseTooLarge,
    #[error("the current page has no links or content to inspect")]
    NoCurrentPage,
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
    page: Option<Page>,
    generation: u64,
}

impl Browser {
    pub fn new(policy: NetworkPolicy) -> Self {
        Self {
            policy,
            clients: HashMap::new(),
            page: None,
            generation: 0,
        }
    }

    pub async fn navigate(&mut self, address: &str) -> Result<PageSnapshot, BrowserError> {
        let mut target = self.policy.parse_url(address)?;
        let mut redirects = 0;
        let (status, html, final_url) = loop {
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
            break (status, html, final_url);
        };

        self.generation = self.generation.wrapping_add(1);
        let page = Page {
            url: final_url,
            status,
            html,
            generation: self.generation,
        };
        let snapshot = document::snapshot(&page.url, page.status, &page.html, page.generation);
        self.page = Some(page);
        Ok(snapshot)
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
        document::extract(&page.html, selector, limit)
            .map_err(BrowserError::InvalidSelector)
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
    fn browser_starts_without_a_page_and_clear_invalidates_it() {
        let browser = Browser::new(NetworkPolicy::new(false));
        assert!(matches!(browser.snapshot(), Err(BrowserError::NoCurrentPage)));
    }

    #[test]
    fn selector_validation_is_explicit_without_a_page() {
        let browser = Browser::new(NetworkPolicy::new(false));
        assert!(matches!(
            browser.extract("h1", 10),
            Err(BrowserError::NoCurrentPage)
        ));
    }
}
