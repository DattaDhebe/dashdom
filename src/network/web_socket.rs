//! Bounded same-origin text sockets. HTTP upgrade uses the page's pinned
//! client, then Tungstenite owns framing, masking and fragmented messages.
use super::{header, CookieStore, EventStream, Network, Request, StatusCode, Url};
use base64::{engine::general_purpose::STANDARD, Engine};
use futures_util::{SinkExt, StreamExt};
use ring::{
    digest,
    rand::{SecureRandom, SystemRandom},
};
use serde::Deserialize;
use serde_json::{json, Value};
use std::time::Duration;
use tokio::{
    io::{self, AsyncRead, AsyncReadExt, AsyncWrite},
    sync::mpsc,
};
use tokio_tungstenite::{
    tungstenite::{
        protocol::{CloseFrame, Role, WebSocketConfig},
        Message,
    },
    WebSocketStream,
};

const LIMIT: Duration = Duration::from_secs(5);
const MESSAGES: usize = 32;
const MAX_MESSAGE: usize = 16 * 1024;
const MAX_TOTAL: usize = 64 * 1024;
const MAX_WIRE: u64 = 128 * 1024;

#[derive(Deserialize)]
#[serde(untagged, deny_unknown_fields)]
pub(crate) enum SocketCommand {
    Text { text: String },
    Close { code: u16, reason: String },
}

pub(crate) struct WebSocket {
    stream: EventStream,
    commands: mpsc::Receiver<SocketCommand>,
}

#[derive(Default)]
struct Budget {
    messages: usize,
    bytes: usize,
}

impl Budget {
    fn count(&mut self, bytes: usize) -> Result<(), ()> {
        if self.messages >= MESSAGES || bytes > MAX_MESSAGE || self.bytes + bytes > MAX_TOTAL {
            return Err(());
        }
        self.messages += 1;
        self.bytes += bytes;
        Ok(())
    }
}

fn endpoint(network: &Network, origin: &Url, address: &str) -> Result<Url, ()> {
    // Automatic crawls only admit read-only GETs. An upgraded connection
    // could submit data even when every HTTP method in the journal is GET.
    if network.crawl.is_some() {
        network.observation_rejected();
        return Err(());
    }
    if address.len() > 16384 {
        return Err(());
    }
    let mut target = Url::parse(address).map_err(|_| ())?;
    if !network.content.web_socket(origin, &target) {
        return Err(());
    }
    let scheme = match target.scheme() {
        "ws" => "http",
        "wss" => "https",
        _ => return Err(()),
    };
    target.set_scheme(scheme)?;
    let target = network.policy.parse_url(target.as_str()).map_err(|_| ())?;
    if target.origin() != origin.origin()
        || target.fragment().is_some()
        || network
            .frame_origin
            .as_ref()
            .is_some_and(|allowed| *allowed != target.origin())
    {
        return Err(());
    }
    Ok(target)
}

// The digest here is the RFC 6455 upgrade check, not authentication.
// TLS and certificate verification remain with the HTTPS client.
fn expected_accept(key: &str) -> String {
    let mut check = digest::Context::new(&digest::SHA1_FOR_LEGACY_USE_ONLY);
    check.update(key.as_bytes());
    check.update(b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11");
    STANDARD.encode(check.finish().as_ref())
}

fn valid_upgrade(headers: &header::HeaderMap, key: &str) -> bool {
    let connection = headers.get_all(header::CONNECTION).iter().any(|value| {
        value
            .as_bytes()
            .split(|&b| b == b',')
            .any(|token| token.trim_ascii().eq_ignore_ascii_case(b"upgrade"))
    });
    let mut upgrade = headers.get_all(header::UPGRADE).iter();
    let mut accept = headers.get_all(header::SEC_WEBSOCKET_ACCEPT).iter();
    connection
        && upgrade
            .next()
            .is_some_and(|v| v.as_bytes().eq_ignore_ascii_case(b"websocket"))
        && upgrade.next().is_none()
        && accept
            .next()
            .is_some_and(|v| v.as_bytes() == expected_accept(key).as_bytes())
        && accept.next().is_none()
        && !headers.contains_key(header::SEC_WEBSOCKET_EXTENSIONS)
        && !headers.contains_key(header::SEC_WEBSOCKET_PROTOCOL)
}

impl WebSocket {
    pub(crate) fn new(stream: EventStream) -> (Self, mpsc::Sender<SocketCommand>) {
        let (sender, commands) = mpsc::channel(MESSAGES + 1);
        (Self { stream, commands }, sender)
    }

    pub(crate) async fn run(
        self,
        network: &Network,
        origin: &Url,
        address: &str,
    ) -> Result<(u16, String), ()> {
        tokio::time::timeout(LIMIT, self.connect(network, origin, address))
            .await
            .map_err(|_| ())?
    }

    async fn connect(
        self,
        network: &Network,
        origin: &Url,
        address: &str,
    ) -> Result<(u16, String), ()> {
        let target = endpoint(network, origin, address)?;
        let mut entry = network
            .events
            .web_socket(&Request::get(target.as_str()), origin);
        let mut nonce = [0u8; 16];
        SystemRandom::new().fill(&mut nonce).map_err(|_| ())?;
        let key = STANDARD.encode(nonce);
        let mut request = network
            .client_for(&target)
            .await
            .map_err(|_| ())?
            .get(target.clone())
            .version(reqwest::Version::HTTP_11)
            .header(header::CONNECTION, "Upgrade")
            .header(header::UPGRADE, "websocket")
            .header(header::SEC_WEBSOCKET_VERSION, "13")
            .header(header::SEC_WEBSOCKET_KEY, &key)
            .header(header::ORIGIN, origin.origin().ascii_serialization())
            .header(header::ACCEPT_LANGUAGE, &network.language)
            .header(header::CACHE_CONTROL, "no-store");
        if let Some(mut cookies) = network.cookie_jar.cookies(&target) {
            cookies.set_sensitive(true);
            request = request.header(header::COOKIE, cookies);
        }
        let response = request.send().await;
        if let Some(event) = &mut entry {
            event.finish(response.as_ref().ok().map(|r| r.status().as_u16()));
        }
        drop(entry);
        let response = response.map_err(|_| ())?;
        if response.status() != StatusCode::SWITCHING_PROTOCOLS
            || response.version() != reqwest::Version::HTTP_11
            || !valid_upgrade(response.headers(), &key)
        {
            return Err(());
        }
        network.cookie_jar.set_cookies(
            &mut response.headers().get_all(header::SET_COOKIE).iter(),
            &target,
        );
        let upgraded = response.upgrade().await.map_err(|_| ())?;
        // Bound the raw stream as well as reassembled messages. Empty
        // continuation frames and control traffic also consume this budget.
        let (reader, writer) = io::split(upgraded);
        let transport = io::join(reader.take(MAX_WIRE), writer);
        let config = WebSocketConfig::default()
            .read_buffer_size(4096)
            .write_buffer_size(0)
            .max_write_buffer_size(2 * MAX_MESSAGE)
            .max_message_size(Some(MAX_MESSAGE))
            .max_frame_size(Some(MAX_MESSAGE));
        let socket = WebSocketStream::from_raw_socket(transport, Role::Client, Some(config)).await;
        self.exchange(socket).await
    }

    async fn deliver(&self, mut event: Value) -> Result<(), ()> {
        event["type"] = "webSocket".into();
        event["id"] = self.stream.id.into();
        self.stream.deliver(event).await.map_err(|_| ())
    }

    async fn exchange(
        mut self,
        mut socket: WebSocketStream<impl AsyncRead + AsyncWrite + Unpin>,
    ) -> Result<(u16, String), ()> {
        let mut sent = Budget::default();
        let mut received = Budget::default();
        let mut control = 0;
        let mut closing = false;
        self.deliver(json!({"open":true})).await?;
        loop {
            // Flush sends queued by the last page turn before reading on.
            // Tungstenite keeps any partial frame across cancelled reads.
            let message = tokio::select! {
                biased;
                action = self.commands.recv(), if !closing => {
                    match action.ok_or(())? {
                        SocketCommand::Text{text} => {
                            let bytes = text.len();
                            sent.count(bytes)?;
                            socket.send(Message::Text(text.into())).await.map_err(|_| ())?;
                            self.deliver(json!({"drained":bytes})).await?;
                        }
                        SocketCommand::Close{code, reason} => {
                            if (code != 1000 && !(3000..=4999).contains(&code)) || reason.len() > 123 {
                                return Err(());
                            }
                            let frame = CloseFrame{code:code.into(),reason:reason.into()};
                            socket.send(Message::Close(Some(frame))).await.map_err(|_| ())?;
                            closing = true;
                        }
                    }
                    continue;
                }
                incoming = socket.next() => incoming.ok_or(())?.map_err(|_| ())?,
            };
            match message {
                Message::Text(text) if !closing => {
                    received.count(text.len())?;
                    self.deliver(json!({"data":text.as_str()})).await?;
                }
                Message::Ping(_) | Message::Pong(_) => {
                    control += 1;
                    if control > MESSAGES {
                        return Err(());
                    }
                    // The protocol queues the corresponding pong on read.
                    socket.flush().await.map_err(|_| ())?;
                }
                Message::Close(frame) => {
                    // Flush the automatic acknowledgement of a peer close.
                    if !closing {
                        socket.flush().await.map_err(|_| ())?;
                    }
                    return Ok(frame.map_or((1005, String::new()), |frame| {
                        (frame.code.into(), frame.reason.to_string())
                    }));
                }
                _ => return Err(()),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::security::NetworkPolicy;

    #[test]
    fn socket_upgrade_requires_a_matching_challenge_and_no_extensions() {
        let key = "dGhlIHNhbXBsZSBub25jZQ==";
        let accept = "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=";
        let mut headers = header::HeaderMap::new();
        headers.insert(header::CONNECTION, "keep-alive, UpGrade".parse().unwrap());
        headers.insert(header::UPGRADE, "WebSocket".parse().unwrap());
        headers.insert(header::SEC_WEBSOCKET_ACCEPT, accept.parse().unwrap());
        assert!(valid_upgrade(&headers, key));
        assert!(!valid_upgrade(&headers, "different"));
        for (name, value) in [
            (header::SEC_WEBSOCKET_ACCEPT, accept),
            (header::SEC_WEBSOCKET_EXTENSIONS, "permessage-deflate"),
            (header::SEC_WEBSOCKET_PROTOCOL, "chat"),
            (header::UPGRADE, "websocket"),
        ] {
            let mut invalid = headers.clone();
            invalid.append(name, value.parse().unwrap());
            assert!(!valid_upgrade(&invalid, key));
        }
        headers.insert(header::CONNECTION, "no-upgrade".parse().unwrap());
        assert!(!valid_upgrade(&headers, key));
    }

    #[test]
    fn socket_limits_apply_to_empty_messages_and_multibyte_text() {
        let mut budget = Budget::default();
        for _ in 0..MESSAGES {
            budget.count(0).unwrap();
        }
        assert!(budget.count(0).is_err());
        let mut budget = Budget::default();
        assert!(budget.count("é".repeat(MAX_MESSAGE / 2 + 1).len()).is_err());
        for _ in 0..4 {
            budget.count(MAX_MESSAGE).unwrap();
        }
        assert!(budget.count(1).is_err());
    }

    #[test]
    fn socket_preserves_the_http_policy_frame_origin_and_redacted_journal() {
        let mut network = Network::new(NetworkPolicy::new(false));
        let origin = Url::parse("https://example.org/board").unwrap();
        let socket = "wss://example.org/room?topic=private";
        let target = endpoint(&network, &origin, socket).unwrap();
        assert_eq!(target.as_str(), "https://example.org/room?topic=private");
        let request = Request::get(target.as_str());
        network
            .events
            .web_socket(&request, &origin)
            .unwrap()
            .finish(Some(101));
        assert_eq!(
            network.events.read(0, false).unwrap()["events"],
            json!([{
                "id":1, "url":"https://example.org/room", "method":"GET",
                "status":101, "cancelled":false, "kind":"WebSocket"
            }])
        );
        let local = Url::parse("http://127.0.0.1/board").unwrap();
        assert!(endpoint(&network, &local, "ws://127.0.0.1/room").is_err());
        assert!(endpoint(&network, &origin, "ws://example.org/room").is_err());
        network
            .restrict_frame_origin("https://another.example/")
            .unwrap();
        assert!(endpoint(&network, &origin, socket).is_err());
    }
}
