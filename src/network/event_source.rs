//! A single bounded connection. The page acknowledges every delivery before
//! the transport reads on, so close() can cancel even a buffered response.
mod parser;

use super::{header, BrowserError, Destination, Network, Request, StatusCode, Url};
use parser::Parser;
use serde_json::{json, Value};
use std::time::Duration;
use tokio::sync::{mpsc, oneshot};

const DEADLINE: Duration = Duration::from_secs(5);
type Delivery = (Value, oneshot::Sender<()>);

pub(crate) struct EventStream {
    pub(super) id: u32,
    sender: mpsc::Sender<Delivery>,
}

impl Network {
    pub(crate) async fn event_source(
        &self,
        request: Request,
        origin: &Url,
        stream: &EventStream,
    ) -> Result<(), BrowserError> {
        // Public button observations allow only the reviewed script, Fetch
        // and XHR traffic. No stream is admitted on either side of the click.
        if self.observing() {
            self.observation_rejected();
            return Err(BrowserError::ContentPolicy);
        }
        if request.form
            || request.post
            || !request.body.is_empty()
            || !request.content_type.is_empty()
        {
            return Err(BrowserError::InvalidNavigationTarget);
        }

        let mut entry = self.events.event_source(&request, origin);
        // One budget covers admission, DNS, all redirect hops, headers,
        // bytes and acknowledgements. Never schedule a reconnect.
        let result = tokio::time::timeout(
            DEADLINE,
            self.follow(
                request,
                Some(origin),
                Destination::Connect,
                None,
                Some(stream),
                None,
            ),
        )
        .await
        .unwrap_or(Err(BrowserError::Timeout));
        if let Some(event) = &mut entry {
            event.finish(result.as_ref().ok().map(|response| response.status));
        }
        result.map(|_| ())
    }
}

fn supported(status: StatusCode, headers: &header::HeaderMap) -> bool {
    let mut types = headers.get_all(header::CONTENT_TYPE).iter();
    status == StatusCode::OK
        && types
            .next()
            .and_then(|value| value.to_str().ok())
            .and_then(|value| value.split(';').next())
            .is_some_and(|mime| mime.trim().eq_ignore_ascii_case("text/event-stream"))
        && types.next().is_none()
        && headers
            .get_all(header::CONTENT_ENCODING)
            .iter()
            .all(|value| {
                value
                    .as_bytes()
                    .trim_ascii()
                    .eq_ignore_ascii_case(b"identity")
            })
}

fn limit() -> BrowserError {
    BrowserError::Script("EventSource response limit exceeded".into())
}

impl EventStream {
    pub(crate) fn new(id: u32, sender: mpsc::Sender<Delivery>) -> Self {
        Self { id, sender }
    }

    pub(super) async fn deliver(&self, event: Value) -> Result<(), BrowserError> {
        let closed = || BrowserError::Script("stream delivery cancelled".into());
        let (ack, wait) = oneshot::channel();
        self.sender.send((event, ack)).await.map_err(|_| closed())?;
        wait.await.map_err(|_| closed())
    }

    async fn open(&self, origin: &str) -> Result<(), BrowserError> {
        self.deliver(json!({
            "type":"eventSource", "id":self.id, "open":true, "origin":origin
        }))
        .await
    }

    async fn push(
        &self,
        parser: &mut Parser,
        bytes: &[u8],
        origin: &str,
    ) -> Result<(), BrowserError> {
        // A chunk may contain many events. Deliver completed records before
        // the next line, independent of HTTP framing or a later limit error.
        for line in bytes.split_inclusive(|b| matches!(*b, b'\r' | b'\n')) {
            for message in parser.push(line).map_err(|_| limit())? {
                self.deliver(json!({
                    "type":"eventSource", "id":self.id, "kind":message.kind,
                    "data":message.data, "lastEventId":message.last_event_id.as_ref(),
                    "origin":origin
                }))
                .await?;
            }
        }
        Ok(())
    }

    pub(super) async fn consume(
        &self,
        mut response: reqwest::Response,
        target: &Url,
    ) -> Result<(), BrowserError> {
        if !supported(response.status(), response.headers()) {
            return Err(BrowserError::Http(
                "expected HTTP 200 text/event-stream".into(),
            ));
        }
        if response
            .content_length()
            .is_some_and(|len| len > parser::MAX_BYTES as u64)
        {
            return Err(limit());
        }

        let origin = target.origin().ascii_serialization();
        self.open(&origin).await?;
        let mut parser = Parser::default();
        while let Some(chunk) = response
            .chunk()
            .await
            .map_err(|error| BrowserError::Http(error.without_url().to_string()))?
        {
            self.push(&mut parser, &chunk, &origin).await?;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stream_requires_one_event_mime_and_200() {
        let mut headers = header::HeaderMap::new();
        assert!(!supported(StatusCode::OK, &headers));
        headers.insert(
            header::CONTENT_TYPE,
            "Text/Event-Stream; charset=utf-8".parse().unwrap(),
        );
        assert!(supported(StatusCode::OK, &headers));
        for code in [204, 206, 304, 404, 500] {
            assert!(!supported(StatusCode::from_u16(code).unwrap(), &headers));
        }
        headers.insert(header::CONTENT_ENCODING, "gzip".parse().unwrap());
        assert!(!supported(StatusCode::OK, &headers));
        headers.remove(header::CONTENT_ENCODING);
        headers.append(header::CONTENT_TYPE, "text/event-stream".parse().unwrap());
        assert!(!supported(StatusCode::OK, &headers));
        headers.insert(
            header::CONTENT_TYPE,
            "text/event-stream-extra".parse().unwrap(),
        );
        assert!(!supported(StatusCode::OK, &headers));
    }

    #[tokio::test]
    async fn every_event_waits_for_ack_and_a_dropped_ack_stops_the_chunk() {
        let (sender, mut receiver) = mpsc::channel(4);
        let stream = EventStream::new(17, sender);
        let origin = "https://example.test:8443";
        let worker = tokio::spawn(async move {
            stream.open(origin).await?;
            let mut parser = Parser::default();
            stream
                .push(
                    &mut parser,
                    b"id: 4\nevent: tick\ndata: one\ndata: two\n\ndata: later\n\n",
                    origin,
                )
                .await
        });
        let (open, ack) = receiver.recv().await.unwrap();
        assert_eq!(
            open,
            json!({"type":"eventSource","id":17,"open":true,"origin":origin})
        );
        assert!(receiver.try_recv().is_err());
        ack.send(()).unwrap();
        let (first, ack) = receiver.recv().await.unwrap();
        assert_eq!(
            first,
            json!({"type":"eventSource","id":17,"kind":"tick",
            "data":"one\ntwo","lastEventId":"4","origin":origin})
        );
        assert!(receiver.try_recv().is_err());
        drop(ack);
        assert!(worker.await.unwrap().is_err());
        assert!(receiver.recv().await.is_none());
    }
}
