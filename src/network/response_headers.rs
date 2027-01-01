//! Bounded metadata for same-origin page fetch and XMLHttpRequest only.
use super::BrowserError;
use reqwest::{header::HeaderMap, Response, Version};

const EXPOSED: [&str; 7] = [
    "cache-control",
    "content-language",
    "content-length",
    "content-type",
    "expires",
    "last-modified",
    "pragma",
];

#[derive(Default, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct FetchInfo {
    headers: Vec<(&'static str, String)>,
    status_text: &'static str,
    redirected: bool,
    // Non-text Fetch bodies travel separately from the JSON event. Never
    // serialize a payload as an array of numbers or expose it as a header.
    #[serde(skip)]
    pub(crate) bytes: Option<Vec<u8>>,
}

impl FetchInfo {
    pub(super) fn read(response: &Response, redirected: bool) -> Result<Self, BrowserError> {
        // HTTP/2 does not carry a reason phrase. For HTTP/1 the transport
        // provides a status code, so use its conventional phrase.
        let status_text = match response.version() {
            Version::HTTP_10 | Version::HTTP_11 => {
                response.status().canonical_reason().unwrap_or("")
            }
            _ => "",
        };
        Ok(Self {
            headers: exposed(response.headers())?,
            status_text,
            redirected,
            bytes: None,
        })
    }

    pub(super) fn fetch_body(&mut self, bytes: Vec<u8>) -> String {
        // A NUL or invalid UTF-8 must survive the trip to response.bytes().
        // Ordinary UTF-8 needs no second buffer or QuickJS allocation here.
        self.bytes = match String::from_utf8(bytes) {
            Ok(text) if !text.as_bytes().contains(&0) => {
                self.bytes = None;
                return text;
            }
            Ok(text) => Some(text.into_bytes()),
            Err(error) => Some(error.into_bytes()),
        };
        String::new()
    }
}

// Filter before serializing to the page. In particular, cookie fields and
// custom response metadata never enter the JS task or its observable data.
fn exposed(headers: &HeaderMap) -> Result<Vec<(&'static str, String)>, BrowserError> {
    let mut result = Vec::new();
    let mut remaining = 16 * 1024usize;
    for name in EXPOSED {
        for field in headers.get_all(name) {
            if result.len() >= 128 {
                return Err(BrowserError::ResponseTooLarge);
            }
            let bytes = field.as_bytes();
            remaining = remaining
                .checked_sub(name.len() + bytes.len())
                .ok_or(BrowserError::ResponseTooLarge)?;
            // Header values are byte strings, independent of the body's encoding.
            result.push((name, bytes.iter().copied().map(char::from).collect()));
        }
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use reqwest::header::HeaderValue;

    #[test]
    fn fetch_keeps_lossless_text_and_binary_bodies_separate() {
        for text in ["", "hello", "\u{feff}café 🚆"] {
            let mut info = FetchInfo::default();
            assert_eq!(info.fetch_body(text.as_bytes().to_vec()), text);
            assert!(info.bytes.is_none());
        }
        for bytes in [vec![0xff, 0x80], b"a\0b".to_vec(), vec![0xf0, 0x9f]] {
            let mut info = FetchInfo::default();
            assert!(info.fetch_body(bytes.clone()).is_empty());
            assert_eq!(info.bytes.as_ref(), Some(&bytes));
            assert_eq!(
                serde_json::to_value(info).unwrap(),
                serde_json::json!({"headers": [], "statusText": "", "redirected": false})
            );
        }
    }

    #[test]
    fn filter_before_counting_and_preserve_repeated_field_bytes() {
        let mut headers = HeaderMap::new();
        headers.append("cache-control", HeaderValue::from_static("private"));
        headers.append("cache-control", HeaderValue::from_static("no-store"));
        headers.append(
            "content-language",
            HeaderValue::from_bytes(b"\xff").unwrap(),
        );
        headers.append(
            "access-control-expose-headers",
            HeaderValue::from_static("*"),
        );
        for _ in 0..130 {
            headers.append("set-cookie", HeaderValue::from_static("secret=1"));
            headers.append("x-private", HeaderValue::from_static("sensitive"));
        }
        assert_eq!(
            exposed(&headers).unwrap(),
            [
                ("cache-control", "private".to_owned()),
                ("cache-control", "no-store".to_owned()),
                ("content-language", "ÿ".to_owned()),
            ]
        );
    }

    #[test]
    fn reject_oversized_metadata_as_a_unit() {
        let mut headers = HeaderMap::new();
        for _ in 0..128 {
            headers.append("pragma", HeaderValue::from_static("no-cache"));
        }
        assert_eq!(exposed(&headers).unwrap().len(), 128);
        headers.append("pragma", HeaderValue::from_static("no-cache"));
        assert!(matches!(
            exposed(&headers),
            Err(BrowserError::ResponseTooLarge)
        ));
        headers.clear();
        let exact = vec![b'a'; 16 * 1024 - "pragma".len()];
        headers.append("pragma", HeaderValue::from_bytes(&exact).unwrap());
        assert!(exposed(&headers).is_ok());
        headers.append("pragma", HeaderValue::from_static(""));
        assert!(matches!(
            exposed(&headers),
            Err(BrowserError::ResponseTooLarge)
        ));
    }
}
