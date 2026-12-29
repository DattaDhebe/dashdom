//! One explicitly public static document per tab. No freshness or stale reuse.
use super::{
    header, read_bounded_body, BrowserError, HeaderValue, Network, Request, StatusCode, Url,
};
use reqwest::{header::HeaderMap, Response};

const MAX_BODY: usize = 128 * 1024;

pub(crate) struct StoredDocument {
    url: String,
    language: String,
    pub(super) headers: HeaderMap,
    body: String,
}

impl Network {
    pub(super) fn permits_validation(&self, request: &Request, target: &Url) -> bool {
        let public = self.policy.public_addresses_only();
        #[cfg(test)]
        let public = public
            || (self.revalidation_fixture
                && target.host() == Some(url::Host::Ipv4(std::net::Ipv4Addr::LOCALHOST)));
        public
            && self.frame_origin.is_none()
            && self.crawl.is_none()
            && !request.post
            && !request.form
            && request.body.is_empty()
            && request.content_type.is_empty()
            && target.as_str().len() <= 2048
            && target.query().is_none()
            && target.fragment().is_none()
            && !request.url.contains('@')
            && self.cookie_jar.0.lock().unwrap().writes == 0
    }
}

fn public_control(value: &str) -> bool {
    let (mut public, mut age) = (false, false);
    for part in value.split(',').map(str::trim) {
        if !public && part.eq_ignore_ascii_case("public") {
            public = true;
        } else if !age
            && part.split_once('=').is_some_and(|(name, seconds)| {
                name.eq_ignore_ascii_case("max-age")
                    && !seconds.is_empty()
                    && seconds.bytes().all(|byte| byte.is_ascii_digit())
            })
        {
            age = true;
        } else {
            return false;
        }
    }
    public
}

// RFC 9111 sections 3 and 3.1. Only accept a small, unambiguous header set.
// Preserve every accepted end-to-end field. Unknown metadata, Vary, cookies,
// Last-Modified, content codings and policy fields disqualify the response.
fn metadata(input: &HeaderMap) -> Option<HeaderMap> {
    if input.len() > 9 || input.keys().count() != input.len() {
        return None;
    }
    let mut out = HeaderMap::new();
    for (name, value) in input {
        if value.as_bytes().len() > 512 {
            return None;
        }
        let text = value.to_str().ok()?;
        match name.as_str() {
            "connection"
                if matches!(text.to_ascii_lowercase().as_str(), "close" | "keep-alive") =>
            {
                continue
            }
            "keep-alive" => continue,
            "date" | "age" | "server" => {}
            "cache-control" if public_control(text) => {}
            "content-type"
                if matches!(
                    text.to_ascii_lowercase().as_str(),
                    "text/html" | "text/html; charset=utf-8" | "text/html;charset=utf-8"
                ) => {}
            "content-length"
                if text.bytes().all(|b| b.is_ascii_digit())
                    && text.parse::<usize>().ok()? <= MAX_BODY => {}
            "etag"
                if (3..=128).contains(&text.len())
                    && text.starts_with('"')
                    && text.ends_with('"')
                    && text[1..text.len() - 1]
                        .bytes()
                        .all(|b| b.is_ascii_graphic() && b != b'"') => {}
            _ => return None,
        }
        out.insert(
            name.clone(),
            HeaderValue::from_bytes(value.as_bytes()).ok()?,
        );
    }
    out.contains_key(header::ETAG).then_some(out)
}

impl StoredDocument {
    pub(super) fn matches(&self, url: &Url, language: &str) -> bool {
        self.url == url.as_str() && self.language == language
    }

    pub(super) fn tag(&self) -> HeaderValue {
        self.headers[header::ETAG].clone()
    }

    // RFC 9111 sections 3.2 and 4.3.4. A matching strong validator is required.
    // Decline changes to the metadata used when decoding the stored body.
    pub(super) fn refresh(mut self: Box<Self>, input: &HeaderMap) -> Option<Box<Self>> {
        let fields = metadata(input)?;
        if fields[header::ETAG] != self.headers[header::ETAG] {
            return None;
        }
        for (name, value) in &fields {
            if matches!(name.as_str(), "content-length" | "content-type")
                && self.headers.get(name) != Some(value)
            {
                return None;
            }
            if name.as_str() != "content-length" {
                self.headers.insert(name.clone(), value.clone());
            }
        }
        Some(self)
    }

    pub(super) async fn read(
        response: Response,
        refreshed: Option<Box<Self>>,
        url: &Url,
        language: &str,
        slot: &mut Option<Box<Self>>,
    ) -> Result<String, BrowserError> {
        if let Some(entry) = refreshed {
            let body = entry.body.clone();
            *slot = Some(entry);
            return Ok(body);
        }
        let fields = (response.status() == StatusCode::OK)
            .then(|| metadata(response.headers()))
            .flatten()
            .filter(|h| {
                h.contains_key(header::CACHE_CONTROL)
                    && h.contains_key(header::CONTENT_LENGTH)
                    && h.contains_key(header::CONTENT_TYPE)
            });
        let body = read_bounded_body(response, true).await?;
        if let Some(headers) = fields.filter(|_| body.len() <= MAX_BODY) {
            *slot = Some(Box::new(Self {
                url: url.to_string(),
                language: language.to_owned(),
                headers,
                body: body.clone(),
            }));
        }
        Ok(body)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn revalidation_rejects_ambiguous_or_unsupported_metadata() {
        let mut headers = HeaderMap::new();
        headers.insert(header::ETAG, HeaderValue::from_static("\"one\""));
        headers.insert(header::CACHE_CONTROL, HeaderValue::from_static("public"));
        headers.insert(header::CONTENT_TYPE, HeaderValue::from_static("text/html"));
        headers.insert(header::CONTENT_LENGTH, HeaderValue::from_static("4"));
        assert!(metadata(&headers).is_some());
        for (key, value) in [
            ("cache-control", "public, private"),
            ("cache-control", "public, no-store"),
            ("cache-control", "public, max-age=8, max-age=9"),
            ("cache-control", "max-age=10"),
            ("etag", "W/\"one\""),
            ("etag", "\"one\", \"two\""),
            ("last-modified", "Wed, 18 Feb 2026 12:00:00 GMT"),
            ("content-type", "application/json"),
            ("content-length", "131073"),
            ("set-cookie", "visitor=yes"),
            ("vary", "Accept-Language"),
            ("content-security-policy", "default-src 'none'"),
            ("content-encoding", "gzip"),
            ("connection", "etag"),
        ] {
            let mut other = headers.clone();
            other.insert(key, HeaderValue::from_static(value));
            assert!(metadata(&other).is_none(), "{key}");
        }
        headers.append(header::ETAG, HeaderValue::from_static("\"one\""));
        assert!(metadata(&headers).is_none());
    }

    #[test]
    fn revalidation_applies_only_compatible_304_fields() {
        let make = || {
            let mut headers = HeaderMap::new();
            headers.insert(header::ETAG, HeaderValue::from_static("\"tag\""));
            headers.insert(header::CACHE_CONTROL, HeaderValue::from_static("public"));
            headers.insert(header::CONTENT_TYPE, HeaderValue::from_static("text/html"));
            headers.insert(header::CONTENT_LENGTH, HeaderValue::from_static("4"));
            Box::new(StoredDocument {
                url: "https://example.org/".into(),
                language: "en".into(),
                headers,
                body: "page".into(),
            })
        };
        let mut update = HeaderMap::new();
        assert!(make().refresh(&update).is_none());
        update.insert(header::ETAG, HeaderValue::from_static("\"tag\""));
        update.insert(
            header::CACHE_CONTROL,
            HeaderValue::from_static("public, max-age=8"),
        );
        let active = make().refresh(&update).unwrap();
        assert_eq!(active.headers[header::CACHE_CONTROL], "public, max-age=8");
        assert_eq!(active.headers[header::CONTENT_LENGTH], "4");
        update.insert(header::CONTENT_LENGTH, HeaderValue::from_static("5"));
        assert!(make().refresh(&update).is_none());
        update.remove(header::CONTENT_LENGTH);
        update.insert(
            header::CONTENT_TYPE,
            HeaderValue::from_static("text/html; charset=utf-8"),
        );
        assert!(make().refresh(&update).is_none());
    }
}
