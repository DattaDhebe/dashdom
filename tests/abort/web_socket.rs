//! WebSocket admission, failed upgrades and cancellation through a live page.
use super::{accept, disconnected, page, page_with_head, reply, settled};
use std::io::ErrorKind;
use tokio::{io::AsyncWriteExt, net::TcpListener};

const TRACE: &str = r#"
    function watch(socket) {
        output.textContent += socket.readyState;
        socket.onopen = socket.onmessage = () => output.textContent += '|unexpected';
        socket.onerror = e => {
            output.textContent += '|' + (e.target === socket && e.type) + ':' + socket.readyState;
        };
        socket.addEventListener('close', e => {
            output.textContent += '|' + [e.target === socket && e.type, socket.readyState,
                e.code, e.wasClean, e.reason === ''].join(':');
        });
        return socket;
    }
    const socket = watch(new WebSocket('/socket'));
"#;
const FAILED: &str = "0|error:3|close:3:1006:false:true";

// Check the accept queue only after both the DOM and network have settled.
fn no_get(listener: TcpListener) {
    let error = listener.into_std().unwrap().accept().unwrap_err();
    assert_eq!(error.kind(), ErrorKind::WouldBlock);
}

#[tokio::test]
async fn connect_src_none_rejects_before_the_upgrade_get() {
    let (tab, listener) = page_with_head(
        r#"<meta http-equiv="Content-Security-Policy" content="connect-src 'none'">"#,
        TRACE,
    )
    .await;
    settled(&tab, FAILED).await;
    no_get(listener);
}

#[tokio::test]
async fn different_port_fails_without_contacting_either_listener() {
    let other = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let target = format!("ws://{}/socket", other.local_addr().unwrap());
    let (tab, listener) = page(&TRACE.replace("/socket", &target)).await;
    settled(&tab, FAILED).await;
    no_get(other);
    no_get(listener);
}

#[tokio::test]
async fn ordinary_http_and_same_origin_redirects_are_terminal() {
    let (tab, listener) = page(TRACE).await;
    reply(accept(&listener, "/socket").await, "not an upgrade").await;
    settled(&tab, FAILED).await;
    no_get(listener);

    let (tab, listener) = page(TRACE).await;
    let mut peer = accept(&listener, "/socket").await;
    peer.write_all(
        b"HTTP/1.1 302 Found\r\nLocation: /forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
    )
    .await
    .unwrap();
    drop(peer);
    settled(&tab, FAILED).await;
    no_get(listener);
}

#[tokio::test]
async fn close_during_held_upgrade_drops_transport_and_releases_the_slot() {
    let script = [
        TRACE,
        r#"
        socket.addEventListener('close', () => {
            output.textContent += '/';
            watch(new WebSocket('/replacement'));
        });
        document.querySelector('button').onclick = () => {
            socket.close();
            output.textContent += '|closing:' + socket.readyState;
        };
    "#,
    ]
    .concat();
    let (mut tab, listener) = page(&script).await;
    let pending = accept(&listener, "/socket").await;
    let button = tab.snapshot().unwrap().elements[0].reference.clone();
    tab.click(&button).await.unwrap();
    disconnected(pending).await;
    reply(accept(&listener, "/replacement").await, "not an upgrade").await;
    settled(
        &tab,
        &format!("0|closing:2|error:3|close:3:1006:false:true/{FAILED}"),
    )
    .await;
    no_get(listener);
}

#[tokio::test]
async fn invalid_scheme_and_fragment_throw_before_a_get() {
    let (tab, listener) = page(
        r#"
        const log = [];
        for (const url of ['data:text/plain,no', '/socket#fragment']) {
            try { new WebSocket(url); log.push('accepted'); }
            catch (e) { log.push(e.name); }
        }
        output.textContent = log.join('|');
        "#,
    )
    .await;
    settled(&tab, "SyntaxError|SyntaxError").await;
    no_get(listener);
}

#[tokio::test]
async fn invalid_operations_preserve_connecting_and_immediate_close_queues_one_failure() {
    let script = [
        TRACE,
        r#"
        function attempt(fn) {
            try { fn(); output.textContent += '|accepted'; }
            catch (e) { output.textContent += '|' + e.name; }
        }
        attempt(() => new WebSocket('/duplicate'));
        attempt(() => socket.send('early'));
        attempt(() => socket.close(1001));
        attempt(() => socket.close(5000));
        // 62 code units, 124 UTF-8 bytes. The reason limit is 123 bytes.
        attempt(() => socket.close(1000, '\u00e9'.repeat(62)));
        output.textContent += '|' + socket.readyState;
        socket.close();
        socket.close();
        output.textContent += '|closing:' + socket.readyState;
    "#,
    ]
    .concat();
    let (tab, listener) = page(&script).await;
    settled(
        &tab,
        concat!(
            "0|QuotaExceededError|InvalidStateError|InvalidAccessError|InvalidAccessError|",
            "SyntaxError|0|closing:2|error:3|close:3:1006:false:true"
        ),
    )
    .await;
    no_get(listener);
}

mod wire {
    use super::super::DEADLINE;
    use super::{no_get, page, settled, FAILED, TRACE};
    use base64::{engine::general_purpose::STANDARD, Engine};
    use ring::digest::{digest, SHA1_FOR_LEGACY_USE_ONLY};
    use std::collections::HashMap;
    use tokio::{
        io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
        net::{TcpListener, TcpStream},
        time::timeout,
    };

    async fn upgrade(listener: &TcpListener, valid: bool) -> TcpStream {
        timeout(DEADLINE, async {
            let (mut peer, _) = listener.accept().await.unwrap();
            let mut lines = BufReader::new(&mut peer).lines();
            let request = lines.next_line().await.unwrap().unwrap();
            assert_eq!(request, "GET /socket HTTP/1.1");
            let mut headers = HashMap::new();
            loop {
                let line = lines.next_line().await.unwrap().unwrap();
                if line.is_empty() {
                    break;
                }
                let (key, value) = line.split_once(':').unwrap();
                headers.insert(key.to_ascii_lowercase(), value.trim().to_owned());
            }
            assert_eq!(headers["sec-websocket-version"], "13");
            assert!(headers["upgrade"].eq_ignore_ascii_case("websocket"));
            let key = &headers["sec-websocket-key"];
            assert_eq!(STANDARD.decode(key).unwrap().len(), 16);
            // RFC 6455 uses the header's original Base64 text in the challenge.
            let challenge = format!("{key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11");
            let accept = if valid {
                STANDARD.encode(digest(&SHA1_FOR_LEGACY_USE_ONLY, challenge.as_bytes()))
            } else {
                STANDARD.encode([0u8; 20])
            };
            let response = format!(
                "HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n\
                 Connection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n"
            );
            peer.write_all(response.as_bytes()).await.unwrap();
            peer
        })
        .await
        .expect("expected WebSocket upgrade")
    }

    // Each exchange below expects one final, masked client frame under 126 bytes.
    async fn masked(peer: &mut TcpStream, opcode: u8, expected: &[u8]) {
        timeout(DEADLINE, async {
            let mut header = [0; 6];
            peer.read_exact(&mut header).await.unwrap();
            assert_eq!(header[0], 0x80 | opcode);
            assert_eq!(header[1], 0x80 | expected.len() as u8);
            let mut payload = vec![0; expected.len()];
            peer.read_exact(&mut payload).await.unwrap();
            for (i, byte) in payload.iter_mut().enumerate() {
                *byte ^= header[2 + i % 4];
            }
            assert_eq!(payload, expected);
        })
        .await
        .expect("expected client frame");
    }

    #[tokio::test]
    async fn text_ping_pong_and_client_initiated_close() {
        let (tab, listener) = page(
            r#"
            const socket = new WebSocket('/socket');
            socket.onopen = () => {
                output.textContent += 'open:' + socket.readyState;
                socket.send('schedule');
            };
            socket.onmessage = e => {
                output.textContent += '|' + e.data;
                socket.close(3001, 'done');
                output.textContent += '|closing:' + socket.readyState;
            };
            socket.onerror = () => output.textContent += '|unexpected';
            socket.onclose = e => output.textContent += '|' +
                [e.type, socket.readyState, e.code, e.reason, e.wasClean].join(':');
            "#,
        )
        .await;
        let mut peer = upgrade(&listener, true).await;
        masked(&mut peer, 1, b"schedule").await;
        peer.write_all(b"\x89\x02ok").await.unwrap();
        masked(&mut peer, 10, b"ok").await;
        peer.write_all(b"\x81\x0512:30").await.unwrap();
        masked(&mut peer, 8, b"\x0b\xb9done").await;
        peer.write_all(b"\x88\x06\x0b\xb9done").await.unwrap();
        drop(peer);
        settled(&tab, "open:1|12:30|closing:2|close:3:3001:done:true").await;
        no_get(listener);
    }

    #[tokio::test]
    async fn wrong_accept_fails_before_open() {
        let (tab, listener) = page(TRACE).await;
        let peer = upgrade(&listener, false).await;
        settled(&tab, FAILED).await;
        drop(peer);
        no_get(listener);
    }

    #[tokio::test]
    async fn binary_frame_fails_after_open_without_a_message() {
        let script = [
            TRACE,
            "socket.onopen = () => output.textContent += '|open:' + socket.readyState;",
        ]
        .concat();
        let (tab, listener) = page(&script).await;
        let mut peer = upgrade(&listener, true).await;
        peer.write_all(b"\x82\x01X").await.unwrap();
        // Keep the TCP connection open so EOF cannot produce the expected failure.
        settled(&tab, "0|open:1|error:3|close:3:1006:false:true").await;
        drop(peer);
        no_get(listener);
    }
}
