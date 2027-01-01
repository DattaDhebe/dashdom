//! Only the owning page loads a dedicated worker's initial script. Keep the
//! checked transport in the page and hand the worker just its URL and source.
use super::{
    decode_bounded, read_bytes_with_limit, BrowserError, Destination, Network, Request, Url, UTF_8,
};

pub(super) const MAX_BYTES: usize = 256 * 1024;

impl Network {
    // A document-local object URL never enters the HTTP loader or journal.
    // Apply the same JavaScript type and source limits as a worker GET.
    pub(crate) fn worker_blob(
        &self,
        origin: &Url,
        target: &str,
        mime: &str,
        bytes: Option<&[u8]>,
    ) -> Result<String, BrowserError> {
        if self.observing() {
            self.observation_rejected();
            return Err(BrowserError::ContentPolicy);
        }
        if !self.content.blob_worker()
            || !target.starts_with("blob:")
            || !Url::parse(target).is_ok_and(|url| url.origin() == origin.origin())
        {
            return Err(BrowserError::ContentPolicy);
        }
        let bytes = bytes.ok_or(BrowserError::InvalidNavigationTarget)?;
        if !super::javascript_type(mime) {
            return Err(BrowserError::Script(
                "worker requires a JavaScript MIME type".into(),
            ));
        }
        if bytes.len() > MAX_BYTES {
            return Err(BrowserError::ResponseTooLarge);
        }
        let bytes = bytes.strip_prefix(b"\xef\xbb\xbf").unwrap_or(bytes);
        decode_bounded(bytes.to_vec(), UTF_8, MAX_BYTES)
    }

    pub(crate) async fn worker_script(
        &self,
        target: &str,
        origin: &Url,
    ) -> Result<(String, String), BrowserError> {
        if self.observing() {
            self.observation_rejected();
            return Err(BrowserError::ContentPolicy);
        }
        if target.len() > 16384 || target.trim().is_empty() {
            return Err(BrowserError::InvalidNavigationTarget);
        }
        let request = Request::get(target);
        let mut event = self.events.worker(&request, origin);
        let result = self
            .fetch_for(request, Some(origin), Destination::Worker)
            .await;
        if let Some(entry) = &mut event {
            entry.finish(result.as_ref().ok().map(|response| response.status));
        }
        let response = result.map_err(|error| match error {
            BrowserError::ResponseTooLarge => {
                BrowserError::Script("worker source exceeds 256 KiB".into())
            }
            other => other,
        })?;
        if !(200..300).contains(&response.status) {
            return Err(BrowserError::Http(format!(
                "worker returned HTTP {}",
                response.status
            )));
        }
        Ok((response.url.into(), response.body))
    }
}

pub(super) async fn read(mut response: reqwest::Response) -> Result<String, BrowserError> {
    if !response.status().is_success() {
        // Keep the terminal HTTP status for the journal, never the error page.
        return Ok(String::new());
    }
    let bytes = read_bytes_with_limit(&mut response, MAX_BYTES).await?;
    decode_bounded(bytes, UTF_8, MAX_BYTES)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::security::NetworkPolicy;
    use tokio::{
        io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
        net::TcpListener,
    };

    #[test]
    fn worker_checks_wire_size_and_utf8_replacement_expansion() {
        let exact = decode_bounded(vec![b'a'; MAX_BYTES], UTF_8, MAX_BYTES).unwrap();
        assert_eq!(exact.len(), MAX_BYTES);
        for bytes in [vec![b'a'; MAX_BYTES + 1], vec![0xff; MAX_BYTES / 3 + 1]] {
            assert!(matches!(
                decode_bounded(bytes, UTF_8, MAX_BYTES),
                Err(BrowserError::ResponseTooLarge)
            ));
        }
    }

    #[tokio::test]
    async fn worker_follows_checked_redirects_and_requires_javascript_even_without_nosniff() {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let base = Url::parse(&format!("http://{}/", listener.local_addr().unwrap())).unwrap();
        let server = tokio::spawn(async move {
            for (expected, headers, body) in [
                (
                    "/assets/start?topic=private",
                    "302 Found\r\nLocation: worker.js",
                    "",
                ),
                (
                    "/assets/worker.js",
                    "200 OK\r\nContent-Type: text/javascript",
                    "postMessage(1)",
                ),
                (
                    "/assets/wrong",
                    "200 OK\r\nContent-Type: text/plain",
                    "postMessage(2)",
                ),
                (
                    "/assets/error",
                    "404 Not Found\r\nContent-Type: text/javascript",
                    "postMessage(3)",
                ),
                ("/assets/exit", "302 Found\r\nLocation: /outside.js", ""),
                (
                    "/assets/cross",
                    "302 Found\r\nLocation: http://127.0.0.1:1/other.js",
                    "",
                ),
            ] {
                let mut stream = BufReader::new(listener.accept().await.unwrap().0);
                let mut request = String::new();
                while !request.ends_with("\r\n\r\n") {
                    assert_ne!(stream.read_line(&mut request).await.unwrap(), 0);
                }
                assert_eq!(
                    request.lines().next().unwrap(),
                    format!("GET {expected} HTTP/1.1")
                );
                let reply = format!(
                    "HTTP/1.1 {headers}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
                    body.len()
                );
                stream
                    .into_inner()
                    .write_all(reply.as_bytes())
                    .await
                    .unwrap();
            }
        });
        let mut network = Network::new(NetworkPolicy::new(true).with_cross_origin_modules(true));
        network
            .content
            .add(&format!("script-src 'none'; worker-src {base}assets/"));
        let (url, code) = network
            .worker_script("assets/start?topic=private", &base)
            .await
            .unwrap();
        assert_eq!(url, base.join("/assets/worker.js").unwrap().as_str());
        assert_eq!(code, "postMessage(1)");
        let entries = network.events.read(0, false).unwrap();
        assert_eq!(
            entries["events"],
            serde_json::json!([{
                "id": 1, "kind": "Worker", "method": "GET", "url": format!("{base}assets/start"),
                "status": 200, "cancelled": false
            }])
        );
        assert!(matches!(
            network.worker_script("/assets/wrong", &base).await,
            Err(BrowserError::Script(_))
        ));
        assert!(matches!(
            network.worker_script("/assets/error", &base).await,
            Err(BrowserError::Http(_))
        ));
        assert!(matches!(
            network.worker_script("/assets/exit", &base).await,
            Err(BrowserError::ContentPolicy)
        ));
        network.content = Default::default();
        assert!(matches!(
            network.worker_script("/assets/cross", &base).await,
            Err(BrowserError::CrossOrigin)
        ));
        server.await.unwrap();
    }
}
