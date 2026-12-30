//! Static HTTPS reads for Rust applications.
//!
//! A [`StaticReader`] holds only an origin policy. Each read gets a fresh tab,
//! follows permitted redirects, and discards the tab before returning owned data.
//! Run reads inside Tokio with I/O and time enabled.
//!
//! ```no_run
//! use dashdom::reader::{ReadError, StaticReader, TextWindow};
//!
//! async fn introduction() -> Result<TextWindow, ReadError> {
//!     let reader = StaticReader::new("https://example.org")?;
//!     reader.read_window("https://example.org/guide", 0, 500).await
//! }
//! ```

use crate::{
    browser::{Browser, BrowserError, NavigationOptions},
    document::{PageSnapshot, TextPage},
    security::NetworkPolicy,
};
use serde::Serialize;
use thiserror::Error;
use url::Url;

/// Immutable host configuration for independent, script-free reads.
#[derive(Clone)]
pub struct StaticReader {
    policy: NetworkPolicy,
}

/// One normalized text window. Page strings are untrusted content.
/// Offsets and lengths count Unicode scalar values.
#[derive(Clone, Debug, Eq, PartialEq, Serialize)]
#[non_exhaustive]
pub struct TextWindow {
    /// Final successful HTTP status.
    pub status: u16,
    /// Document title, capped at 512 characters including any truncation mark.
    pub title: String,
    /// Up to the requested number of body characters.
    pub text: String,
    /// Starting position in the normalized body.
    pub offset: usize,
    /// Length of the normalized body at the time of this read.
    pub total: usize,
    /// First position after this window, or None at the end.
    pub next_offset: Option<usize>,
}

impl TextWindow {
    fn project(page: PageSnapshot, body: TextPage) -> Self {
        let mut title = page.title;
        // The engine can append an ellipsis after its 512-character prefix.
        if title.len() > 512 && title.chars().count() > 512 {
            title = title.chars().take(511).chain(['…']).collect();
        }
        Self {
            status: page.status,
            title,
            text: body.text,
            offset: body.offset,
            total: body.total,
            next_offset: body.next_offset,
        }
    }
}

/// Stable categories without server responses, addresses or caller input.
#[derive(Clone, Copy, Debug, Eq, Error, PartialEq)]
#[non_exhaustive]
pub enum ReadError {
    #[error("expected one permitted HTTPS origin")]
    InvalidOrigin,
    #[error("invalid or disallowed destination")]
    Destination,
    #[error("invalid text offset or limit")]
    InvalidWindow,
    #[error("navigation timed out")]
    Timeout,
    #[error("document request failed")]
    Request,
    #[error("resource limit exceeded")]
    Limit,
    #[error("document could not be read")]
    Document,
}

impl ReadError {
    /// Machine-readable classification. Match this or the enum, never display text.
    pub fn code(self) -> &'static str {
        match self {
            Self::InvalidOrigin => "invalid_origin",
            Self::Destination => "destination",
            Self::InvalidWindow => "invalid_window",
            Self::Timeout => "timeout",
            Self::Request => "request",
            Self::Limit => "limit",
            Self::Document => "document",
        }
    }

    fn navigation(error: BrowserError) -> Self {
        match error {
            BrowserError::UrlPolicy(_)
            | BrowserError::ContentPolicy
            | BrowserError::CrossOrigin
            | BrowserError::InvalidNavigationTarget => Self::Destination,
            BrowserError::Timeout => Self::Timeout,
            BrowserError::Dns(_)
            | BrowserError::Http(_)
            | BrowserError::MissingRedirectLocation
            | BrowserError::InvalidRedirectLocation => Self::Request,
            BrowserError::TooManyRedirects
            | BrowserError::TooManyOrigins
            | BrowserError::ResponseTooLarge => Self::Limit,
            _ => Self::Document,
        }
    }
}

impl StaticReader {
    /// Configure one exact HTTPS origin, including its effective port.
    /// Construction is local. DNS and redirect checks run during navigation.
    pub fn new(origin: &str) -> Result<Self, ReadError> {
        let policy = NetworkPolicy::new(false)
            .with_https_only(true)
            .with_allowed_origins([origin])
            .map_err(|_| ReadError::InvalidOrigin)?;
        // The URL parser permits port zero, which cannot identify a server.
        let port = policy
            .parse_url(origin)
            .map_err(|_| ReadError::InvalidOrigin)?
            .port();
        if port == Some(0) {
            return Err(ReadError::InvalidOrigin);
        }
        Ok(Self { policy })
    }

    fn target(&self, address: &str) -> Result<Url, ReadError> {
        let valid = address.len() <= 8192
            && !address.contains(['?', '#', '\\'])
            && !address.chars().any(|c| c.is_control() || c.is_whitespace())
            && address.split_once("://").is_some_and(|(scheme, rest)| {
                let authority = rest.split('/').next().unwrap_or_default();
                scheme.eq_ignore_ascii_case("https")
                    && !authority.is_empty()
                    && !authority.contains('@')
                    && !authority.ends_with(':')
            });
        if !valid {
            return Err(ReadError::Destination);
        }
        self.policy
            .parse_url(address)
            .map_err(|_| ReadError::Destination)
    }

    /// Fetch up to the first 4,000 normalized body characters.
    pub async fn read(&self, address: &str) -> Result<TextWindow, ReadError> {
        self.read_window(address, 0, 4000).await
    }

    /// Fetch an absolute HTTPS URL without user information, query or fragment.
    /// Each call reloads the page. A continuation can see a different document.
    /// The limit is 1–4,000 characters. An offset past the end fails after loading.
    pub async fn read_window(
        &self,
        address: &str,
        offset: usize,
        limit: usize,
    ) -> Result<TextWindow, ReadError> {
        if !(1..=4000).contains(&limit) {
            return Err(ReadError::InvalidWindow);
        }
        let target = self.target(address)?;
        let mut browser = Browser::new(self.policy.clone());
        let options = NavigationOptions {
            javascript: false,
            ..NavigationOptions::default()
        };
        let page = browser
            .navigate_with_options(target.as_str(), options)
            .await
            .map_err(ReadError::navigation)?;
        let body = browser
            .read_text(None, offset, limit, Some(page.revision))
            .map_err(|error| match error {
                BrowserError::Document(_) => ReadError::InvalidWindow,
                _ => ReadError::Document,
            })?;
        Ok(TextWindow::project(page, body))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::document::Dom;

    #[test]
    fn owned_results_and_shared_reader_are_send_and_sync() {
        fn portable<T: Send + Sync + 'static>() {}
        fn send_read(_: impl std::future::Future<Output = Result<TextWindow, ReadError>> + Send) {}
        portable::<StaticReader>();
        portable::<TextWindow>();
        portable::<ReadError>();
        let reader = StaticReader::new("https://EXAMPLE.org:443/").unwrap();
        // Type-check both futures without polling them or contacting a host.
        send_read(reader.read("https://example.org/"));
        send_read(reader.read_window("https://example.org/guide", 0, 5));
        assert!(reader.target("https://example.org/日本").is_ok());
        assert!(reader
            .clone()
            .policy
            .parse_url("http://example.org")
            .is_err());
        assert!(reader
            .policy
            .parse_url("https://other.example.org/")
            .is_err());
        assert!(reader.policy.public_addresses_only());
    }

    #[tokio::test]
    async fn invalid_settings_and_destinations_fail_before_fetching() {
        for origin in [
            "http://example.org",
            "https://example.org/guide",
            "https://example.org?",
            "https://user@example.org",
            "https://127.0.0.1",
            "https://[::1]",
            "https://example.org:0",
            "https://example.org:000/",
        ] {
            assert!(
                matches!(StaticReader::new(origin), Err(ReadError::InvalidOrigin)),
                "accepted {origin}"
            );
        }
        let reader = StaticReader::new("https://example.org:8443").unwrap();
        for address in [
            "https://example.org/",
            "https://sub.example.org:8443/",
            "https://example.org:8443/path?",
            "https://example.org:8443/#section",
            "https://@example.org:8443/",
            "https:///example.org:8443/",
            "https://example.org:8443/a b",
        ] {
            assert_eq!(reader.target(address), Err(ReadError::Destination));
        }
        assert_eq!(
            reader.read("http://127.0.0.1/").await,
            Err(ReadError::Destination)
        );
        let overlong = format!("https://example.org:8443/{}", "a".repeat(8192));
        assert_eq!(reader.target(&overlong), Err(ReadError::Destination));
        for limit in [0, 4001] {
            assert_eq!(
                reader.read_window("about:blank", 0, limit).await,
                Err(ReadError::InvalidWindow)
            );
        }
    }

    #[test]
    fn projected_fields_exclude_url_references_and_hidden_text() {
        let dom = Dom::new(
            Url::parse("https://example.org/private").unwrap(),
            200,
            "<title>Guide</title><p>東京 🦀</p><script>never()</script><button hidden>secret</button>",
            1,
        )
        .unwrap();
        let window = TextWindow::project(dom.snapshot(), dom.text_page(None, 1, 2).unwrap());
        assert_eq!(
            serde_json::to_value(&window).unwrap(),
            serde_json::json!({"status":200,"title":"Guide","text":"京 ","offset":1,"total":4,"next_offset":3})
        );
        let last = TextWindow::project(dom.snapshot(), dom.text_page(None, 3, 1).unwrap());
        assert_eq!(last.text, "🦀");
        assert_eq!(last.next_offset, None);
    }

    #[test]
    fn title_limit_counts_the_native_truncation_marker() {
        for length in [512, 513] {
            let title = "🦀".repeat(length);
            let dom = Dom::new(
                Url::parse("https://example.org/").unwrap(),
                200,
                format!("<title>{title}</title>"),
                1,
            )
            .unwrap();
            let window = TextWindow::project(dom.snapshot(), dom.text_page(None, 0, 1).unwrap());
            assert_eq!(window.title.chars().count(), 512);
            assert_eq!(window.title.ends_with('…'), length > 512);
        }
    }

    #[test]
    fn errors_are_fixed_categories_without_request_data() {
        for (error, code) in [
            (BrowserError::Dns("private".into()), "request"),
            (BrowserError::Http("private".into()), "request"),
            (BrowserError::Timeout, "timeout"),
            (BrowserError::ResponseTooLarge, "limit"),
            (BrowserError::ContentPolicy, "destination"),
            (BrowserError::Document("private".into()), "document"),
        ] {
            let result = ReadError::navigation(error);
            assert_eq!(result.code(), code);
            assert!(!format!("{result:?} {result}").contains("private"));
        }
    }
}
