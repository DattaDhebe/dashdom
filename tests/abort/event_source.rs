//! Exercise the real HTTP stream, QuickJS delivery queue and idle accounting.
use super::{accept, disconnected, page, page_with_head, settled, DEADLINE};
use dashdom::browser::BrowserError;
use std::time::Duration;
use tokio::{io::AsyncWriteExt, net::TcpListener, time::timeout};

const TRACE: &str = r#"
    const stream = new EventSource('/events');
    output.textContent = String(stream.readyState);
    stream.onopen = () => output.textContent += '|open:' + stream.readyState;
    function received(e) {
        const valid = e instanceof MessageEvent && e.target === stream &&
            e.origin === location.origin && e.source === null && e.ports.length === 0;
        output.textContent += '|' + [valid && e.type, stream.readyState,
            e.lastEventId, e.data.replace(/\n/g, '/')].join(':');
    }
    stream.addEventListener('tick', received);
    stream.onmessage = received;
    stream.onerror = () => output.textContent += '|error:' + stream.readyState;
"#;

async fn no_request(listener: &TcpListener) {
    assert!(
        timeout(Duration::from_millis(50), listener.accept())
            .await
            .is_err(),
        "unexpected stream request"
    );
}

async fn send_stream(listener: &TcpListener, mime: &str, body: &str) {
    let mut socket = accept(listener, "/events").await;
    let response = format!(
        "HTTP/1.1 200 OK\r\nContent-Type: {mime}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    socket.write_all(response.as_bytes()).await.unwrap();
}

#[tokio::test]
async fn connect_src_none_denies_before_get() {
    let (tab, listener) = page_with_head(
        r#"<meta http-equiv="Content-Security-Policy" content="connect-src 'none'">"#,
        TRACE,
    )
    .await;
    settled(&tab, "0|error:2").await;
    no_request(&listener).await;
}

#[tokio::test]
async fn another_origin_is_denied_directly_and_after_redirect() {
    let other = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/blocked", other.local_addr().unwrap());
    let (tab, listener) = page(&TRACE.replace("/events", &url)).await;
    settled(&tab, "0|error:2").await;
    no_request(&listener).await;

    let (tab, listener) = page(TRACE).await;
    let mut socket = accept(&listener, "/events").await;
    let redirect = format!(
        "HTTP/1.1 302 Found\r\nLocation: {url}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
    );
    socket.write_all(redirect.as_bytes()).await.unwrap();
    drop(socket);
    settled(&tab, "0|error:2").await;
    no_request(&other).await;
    no_request(&listener).await;
}

#[tokio::test]
async fn wrong_mime_never_opens_and_eof_never_retries() {
    let (tab, listener) = page(TRACE).await;
    send_stream(&listener, "text/plain", "data: unexpected\n\n").await;
    settled(&tab, "0|error:2").await;
    no_request(&listener).await;

    let (tab, listener) = page(TRACE).await;
    send_stream(
        &listener,
        "Text/Event-Stream; charset=utf-8",
        "retry: 1\r\nid: 7\r\nevent: tick\r\ndata: one\r\ndata: two\r\n\r\ndata: 三\n\ndata: unfinished\n",
    )
    .await;
    settled(&tab, "0|open:1|tick:1:7:one/two|message:1:7:三|error:2").await;
    no_request(&listener).await;
}

#[tokio::test]
async fn immediate_close_releases_the_single_slot_without_a_get() {
    let (tab, listener) = page(
        r#"
        const log = [];
        function attempt(fn) {
            try { fn(); log.push('accepted'); } catch (e) { log.push(e.name); }
        }
        attempt(() => new EventSource('/private', {withCredentials:true}));
        const first = new EventSource('/first');
        log.push(first.readyState === EventSource.CONNECTING, first.withCredentials,
            first.url === location.origin + '/first');
        attempt(() => new EventSource('/duplicate'));
        first.onopen = first.onerror = () => output.textContent += '|unexpected';
        first.close();
        first.close();
        const second = new EventSource('/second');
        log.push(first.readyState === first.CLOSED, second.readyState);
        second.close();
        output.textContent = log.join('|');
        "#,
    )
    .await;
    settled(
        &tab,
        "NotSupportedError|true|false|true|QuotaExceededError|true|0",
    )
    .await;
    no_request(&listener).await;
}

#[tokio::test]
async fn microtask_close_suppresses_buffered_and_later_chunks_and_releases_idle() {
    let (tab, listener) = page(
        r#"
        const stream = new EventSource('/events');
        stream.onopen = () => output.textContent = 'open:' + stream.readyState;
        stream.onmessage = e => {
            output.textContent += '|' + e.data;
            Promise.resolve().then(() => {
                stream.close();
                output.textContent += '|closed:' + stream.readyState;
            });
        };
        stream.onerror = () => output.textContent += '|unexpected';
        "#,
    )
    .await;
    let mut socket = accept(&listener, "/events").await;
    socket.write_all(
        b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nTransfer-Encoding: chunked\r\n\r\n"
    ).await.unwrap();
    // Headers alone open the connection. A text wait can resolve while
    // a network-idle wait must still time out.
    tab.wait_for(Some("#status"), Some("open:1"), None, DEADLINE)
        .await
        .unwrap();
    assert!(matches!(
        tab.wait_for(
            None,
            None,
            Some(Duration::from_millis(5)),
            Duration::from_millis(80)
        )
        .await,
        Err(BrowserError::Timeout)
    ));
    // Queue two messages in the same HTTP chunk and another in a later
    // chunk. Omit the zero chunk so only cancellation can release idle.
    let first = "data: first\n\ndata: buffered\n\n";
    let later = "data: later\n\n";
    let chunks = format!(
        "{:x}\r\n{first}\r\n{:x}\r\n{later}\r\n",
        first.len(),
        later.len()
    );
    socket.write_all(chunks.as_bytes()).await.unwrap();
    settled(&tab, "open:1|first|closed:2").await;
    disconnected(socket).await;
    no_request(&listener).await;
}

#[tokio::test]
async fn thirty_third_record_ends_delivery_after_the_first_thirty_two() {
    let (tab, listener) = page(
        r#"
        const stream = new EventSource('/events');
        let count = 0;
        stream.onmessage = () => ++count;
        stream.onerror = () => output.textContent = count + ':' + stream.readyState;
        "#,
    )
    .await;
    let body = "data: ok\n\n".repeat(33);
    send_stream(&listener, "text/event-stream", &body).await;
    settled(&tab, "32:2").await;
    no_request(&listener).await;
}
