//! Exercise cancellation in a live QuickJS page, including the HTTP transport.
#[path = "abort/event_source.rs"]
mod event_source;
#[path = "abort/web_socket.rs"]
mod web_socket;
#[path = "abort/worker.rs"]
mod worker;

use dashdom::{browser::Browser, security::NetworkPolicy};
use std::time::Duration;
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::{TcpListener, TcpStream},
    time::timeout,
};

const DEADLINE: Duration = Duration::from_secs(4);

async fn accept(listener: &TcpListener, path: &str) -> TcpStream {
    timeout(DEADLINE, async {
        let (mut socket, _) = listener.accept().await.unwrap();
        let mut lines = BufReader::new(&mut socket).lines();
        let line = lines.next_line().await.unwrap().unwrap();
        assert_eq!(line, format!("GET {path} HTTP/1.1"));
        while !lines.next_line().await.unwrap().unwrap().is_empty() {}
        socket
    })
    .await
    .expect("expected HTTP request")
}

async fn reply(socket: TcpStream, body: &str) {
    reply_status(socket, "200 OK", body).await;
}

async fn reply_status(mut socket: TcpStream, status: &str, body: &str) {
    let response = format!(
        "HTTP/1.1 {status}\r\nContent-Type: text/html\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    socket.write_all(response.as_bytes()).await.unwrap();
}

async fn page(script: &str) -> (Browser, TcpListener) {
    page_with_head("", script).await
}

async fn page_with_head(head: &str, script: &str) -> (Browser, TcpListener) {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/", listener.local_addr().unwrap());
    let body = format!(
        r#"<!doctype html>{head}<p id="status"></p><button>Search</button>
        <script>const output = document.querySelector('#status'); {script}</script>"#
    );
    let mut tab = Browser::new(NetworkPolicy::new(true));
    let (result, ()) = tokio::join!(tab.navigate(&url), async {
        reply(accept(&listener, "/").await, &body).await;
    });
    result.unwrap();
    (tab, listener)
}

async fn settled(tab: &Browser, expected: &str) {
    let snapshot = tab
        .wait_for(
            Some("#status"),
            Some(expected),
            Some(Duration::from_millis(10)),
            DEADLINE,
        )
        .await
        .unwrap();
    assert_eq!(snapshot.text, format!("{expected} Search"));
}

async fn disconnected(mut socket: TcpStream) {
    let closed = timeout(DEADLINE, socket.read(&mut [0]))
        .await
        .expect("aborted HTTP request still connected");
    assert!(matches!(closed, Ok(0) | Err(_)));
}

#[tokio::test]
async fn abort_reason_events_composition_and_listener_lifetime() {
    let (tab, _) = page(
        r#"
        const controller = new AbortController(), {signal} = controller;
        const other = new AbortController(), reason = {tag:'superseded'};
        const both = AbortSignal.any([signal, other.signal, signal]);
        const nested = AbortSignal.any([both]);
        const target = new EventTarget(), fire = () => target.dispatchEvent(new Event('test'));
        let calls = 0;
        target.addEventListener('test', () => ++calls, {signal});
        target.addEventListener('test', () => ++calls, {signal:AbortSignal.abort()});
        const removed = () => ++calls;
        target.addEventListener('test', removed, {signal});
        target.removeEventListener('test', removed);
        fire();
        const log = [];
        signal.onabort = event => log.push(event.target === signal && both.aborted && nested.aborted);
        both.addEventListener('abort', () => log.push(both.reason === reason));
        controller.abort(reason);
        controller.abort('ignored');
        other.abort();
        fire();
        try { nested.throwIfAborted(); } catch (e) { log.push(e === reason); }
        const fallback = other.signal.reason;
        log.push(fallback instanceof DOMException && fallback.name === 'AbortError'
                 && fallback.code === DOMException.ABORT_ERR);
        log.push(AbortSignal.any([signal,other.signal]).reason === reason);
        log.push(AbortSignal.abort(null).reason === null && !AbortSignal.any([]).aborted);
        output.textContent = calls + ':' + log.join(',');
        "#,
    )
    .await;
    settled(&tab, "1:true,true,true,true,true,true").await;
}

#[tokio::test]
async fn pre_aborted_and_same_turn_posts_never_reach_the_server() {
    let (tab, listener) = page(
        r#"
        const ctrl = new AbortController();
        ctrl.signal.addEventListener('abort', e => e.stopImmediatePropagation());
        const post = signal => fetch('/save', {method:'POST', body:'never', signal})
            .then(() => 'unexpected', e => e === signal.reason ? 'cancelled' : e.name);
        Promise.all([post(AbortSignal.abort(null)), post(ctrl.signal),
                     post({aborted:true}), post(ctrl.signal)])
            .then(results => output.textContent = results.join(','));
        ctrl.abort('cancelled');
        "#,
    )
    .await;
    settled(&tab, "cancelled,cancelled,TypeError,cancelled").await;
    assert!(timeout(Duration::from_millis(50), listener.accept())
        .await
        .is_err());
}

#[tokio::test]
async fn cleared_timers_release_pending_slots_without_cancelling_fetches() {
    let (tab, listener) = page(
        r#"
        const response = fetch('/data');
        clearTimeout(1); // The internal fetch id is not a user timer.
        for (let i = 0; i < 40; ++i) {
            const timer = setTimeout(() => output.textContent = 'stale', 60000);
            clearTimeout(timer);
        }
        const delayed = setTimeout(() => output.textContent = 'stale', 60000);
        response.then(async result => {
            clearTimeout(delayed);
            output.textContent = await result.text();
        });
        "#,
    )
    .await;
    reply(accept(&listener, "/data").await, "current").await;
    settled(&tab, "current").await;
}

#[tokio::test]
async fn superseded_search_drops_transport_and_releases_idle_wait() {
    let (mut tab, listener) = page(
        r#"
        const ctrl = new AbortController();
        const first = fetch('/slow', {signal:AbortSignal.any([ctrl.signal])})
            .then(() => 'stale result', e => e.name);
        document.querySelector('button').onclick = async () => {
            ctrl.abort();
            const latest = await fetch('/new');
            output.textContent = (await first) + ':' + (await latest.text());
        };
        "#,
    )
    .await;
    let slow = accept(&listener, "/slow").await;
    let button = tab.snapshot().unwrap().elements[0].reference.clone();
    tab.click(&button).await.unwrap();
    reply(accept(&listener, "/new").await, "latest").await;
    // The old endpoint never sends a response. A JS-only Promise.race would
    // keep the page busy until the transport deadline and leave the socket open.
    settled(&tab, "AbortError:latest").await;
    disconnected(slow).await;
}

#[tokio::test]
async fn xhr_abort_fires_once_and_another_send_can_complete_on_the_same_object() {
    let (mut tab, listener) = page(
        r#"
        const xhr = new XMLHttpRequest(), log = [];
        xhr.onreadystatechange = () => {
            if (xhr.readyState === XMLHttpRequest.DONE) log.push('done:' + xhr.status);
        };
        xhr.onabort = () => log.push('abort');
        xhr.onerror = () => log.push('error');
        xhr.onload = () => log.push(xhr.response.answer);
        xhr.onloadend = () => { log.push('end'); output.textContent = log.join(','); };
        xhr.open('GET', '/slow');
        xhr.send();
        document.querySelector('button').onclick = () => {
            xhr.abort();
            xhr.abort();
            log.push(xhr.readyState + ':' + xhr.status);
            xhr.open('GET', '/superseded');
            xhr.send();
            xhr.open('GET', '/new');
            xhr.responseType = 'json';
            xhr.send();
        };
        "#,
    )
    .await;
    let slow = accept(&listener, "/slow").await;
    let button = tab.snapshot().unwrap().elements[0].reference.clone();
    tab.click(&button).await.unwrap();
    reply(accept(&listener, "/new").await, r#"{"answer":"latest"}"#).await;
    settled(&tab, "done:0,abort,end,0:0,done:200,latest,end").await;
    disconnected(slow).await;
}

#[tokio::test]
async fn timeout_and_abort_before_reading_a_buffered_response() {
    let (tab, listener) = page(
        r#"
        const ctrl = new AbortController(), timeout = AbortSignal.timeout(0);
        const expired = new Promise(resolve => timeout.addEventListener('abort',
            () => resolve(timeout.reason.name + ':' + timeout.reason.code)));
        fetch('/body', {signal:ctrl.signal}).then(async response => {
            ctrl.abort('no longer needed');
            const result = await response.json().catch(e => e);
            output.textContent = result + ':' + (await expired);
        });
        "#,
    )
    .await;
    reply(accept(&listener, "/body").await, "42").await;
    settled(&tab, "no longer needed:TimeoutError:23").await;
}

#[tokio::test]
async fn fetch_clones_share_one_network_result_and_consume_independently() {
    let (tab, listener) = page(
        r#"
        fetch('/records#view').then(async response => {
            const copy = response.clone(), first = response.json();
            const log = [response instanceof Response, Object.prototype.toString.call(copy),
                copy.status, copy.ok, copy.url === response.url && copy.url.endsWith('/records'),
                response.bodyUsed, copy.bodyUsed];
            try { response.clone(); } catch (e) { log.push(e.name); }
            log.push(await response.text().catch(e => e.name), (await first).value,
                await copy.text(), copy.bodyUsed);
            output.textContent = log.join('|');
        });
        "#,
    )
    .await;
    reply_status(
        accept(&listener, "/records").await,
        "404 Not Found",
        "\u{feff}{\"value\":\"north\"}",
    )
    .await;
    settled(
        &tab,
        r#"true|[object Response]|404|false|true|true|false|TypeError|TypeError|north|{"value":"north"}|true"#,
    )
    .await;
    assert!(timeout(Duration::from_millis(50), listener.accept())
        .await
        .is_err());
}

#[tokio::test]
async fn null_body_is_reusable_but_an_empty_document_is_consumed() {
    let (tab, listener) = page(
        r#"
        (async () => {
            const none = await fetch('/none');
            const log = [none.status, none.ok, await none.text() === '',
                await none.json().catch(e => e.name), none.bodyUsed, none.clone().bodyUsed];
            const empty = await fetch('/empty');
            log.push(await empty.text() === '', empty.bodyUsed, await empty.text().catch(e => e.name));
            output.textContent = log.join('|');
        })();
        "#,
    )
    .await;
    reply_status(accept(&listener, "/none").await, "204 No Content", "").await;
    reply(accept(&listener, "/empty").await, "").await;
    settled(
        &tab,
        "204|true|true|SyntaxError|false|false|true|true|TypeError",
    )
    .await;
}

#[tokio::test]
async fn local_response_construction_and_failed_json_preserve_consumption_rules() {
    let (tab, _) = page(
        r#"
        (async () => {
            const local = Response.json({count:7}, {status:201});
            const broken = new Response('invalid json'), copy = broken.clone();
            const params = new URLSearchParams([['key','north gate'], ['key','2']]);
            const encoded = new Response(params);
            params.delete('key');
            const log = [local.status, local.ok, local.url === '', (await local.json()).count,
                await broken.json().catch(e => e.name), broken.bodyUsed,
                await broken.text().catch(e => e.name), await copy.text(), await encoded.text(),
                await new Response('\uD800').text() === '\uFFFD'];
            for (const bad of [() => new Response(null, {status:600}),
                               () => new Response('', {status:204}),
                               () => Response.json(undefined)]) {
                try { bad(); } catch (e) { log.push(e.name); }
            }
            output.textContent = log.join('|');
        })();
        "#,
    )
    .await;
    settled(
        &tab,
        "201|true|true|7|SyntaxError|true|TypeError|invalid json|key=north+gate&key=2|true|RangeError|TypeError|TypeError",
    )
    .await;
}

#[tokio::test]
async fn abort_before_reading_propagates_to_each_buffered_clone() {
    let (tab, listener) = page(
        r#"
        const ctrl = new AbortController(), reason = {superseded:true};
        fetch('/data', {signal:ctrl.signal}).then(async response => {
            const copy = response.clone();
            ctrl.abort(reason);
            const fromSignal = error => error === reason;
            const log = [await response.text().catch(fromSignal), await copy.json().catch(fromSignal),
                response.bodyUsed, copy.bodyUsed];
            output.textContent = log.join('|');
        });
        "#,
    )
    .await;
    reply(accept(&listener, "/data").await, "42").await;
    settled(&tab, "true|true|true|true").await;
}

#[tokio::test]
async fn response_reader_locks_without_disturbing_until_first_read() {
    let (tab, _) = page(
        r#"
        (async () => {
            const response = Response.json({answer:42}), stream = response.body;
            const reader = stream.getReader(), closed = reader.closed.catch(e => e.name);
            const log = [stream instanceof ReadableStream, reader instanceof ReadableStreamDefaultReader,
                response.body === stream, stream.locked, response.bodyUsed];
            for (const action of [() => stream.getReader(), () => response.clone()]) {
                try { action(); } catch (e) { log.push(e.name); }
            }
            log.push(await response.text().catch(e => e.name), await stream.cancel().catch(e => e.name));
            reader.releaseLock();
            reader.releaseLock();
            log.push(await closed, stream.locked, response.bodyUsed, await reader.read().catch(e => e.name),
                await reader.cancel().catch(e => e.name));
            try { stream.getReader({mode:'byob'}); } catch (e) { log.push(e.name); }
            log.push((await response.json()).answer, response.bodyUsed, stream.locked);
            output.textContent = log.join('|');
        })();
        "#,
    )
    .await;
    settled(
        &tab,
        "true|true|true|true|false|TypeError|TypeError|TypeError|TypeError|TypeError|false|false|TypeError|TypeError|TypeError|42|true|true",
    )
    .await;
}

#[tokio::test]
async fn response_reader_resumes_on_unicode_boundaries_without_affecting_a_clone() {
    let (tab, _) = page(
        r#"
        (async () => {
            const text = 'A'.repeat(4095) + '\u{1f4a7}\u00e9';
            const response = new Response(text), original = response.body, copy = response.clone();
            const reader = response.body.getReader(), pending = reader.read();
            const log = [original.locked, original !== response.body, response.bodyUsed, copy.bodyUsed];
            const first = await pending;
            log.push(first.done, first.value instanceof Uint8Array, first.value.length);
            first.value[0] = 0;
            reader.releaseLock();
            log.push(await response.json().catch(e => e.name));
            try { response.clone(); } catch (e) { log.push(e.name); }
            const next = new ReadableStreamDefaultReader(response.body);
            const [last, end] = await Promise.all([next.read(), next.read()]);
            log.push(last.done, last.value.join(','), end.done, end.value === undefined,
                await next.closed === undefined, await copy.text() === text);
            next.releaseLock();
            log.push((await response.body.getReader().read()).done);
            const large = new Response('\u96ea'.repeat(70000)).body.getReader();
            log.push((await large.read()).value.byteLength);
            await large.cancel();
            output.textContent = log.join('|');
        })();
        "#,
    )
    .await;
    settled(
        &tab,
        "true|true|true|false|false|true|4095|TypeError|TypeError|false|240,159,146,167,195,169|true|true|true|true|true|12288",
    )
    .await;
}

#[tokio::test]
async fn empty_cancelled_and_released_response_readers_keep_distinct_states() {
    let (tab, _) = page(
        r#"
        (async () => {
            const empty = new Response(''), emptyReader = empty.body.getReader();
            const log = [new Response().body === null, new Response(null,{status:204}).body === null,
                (await emptyReader.read()).done, empty.bodyUsed, await emptyReader.closed === undefined];
            const response = new Response('A'), copy = response.clone(), cancelled = response.clone();
            const reader = response.body.getReader(), first = reader.read().catch(e => e.name);
            reader.releaseLock();
            log.push(await first, response.bodyUsed, (await response.body.getReader().read()).value[0]);
            const owner = copy.body.getReader(), pending = owner.read();
            await owner.cancel();
            log.push((await pending).done, await owner.closed === undefined, copy.body.locked, copy.bodyUsed);
            owner.releaseLock();
            await cancelled.body.cancel();
            log.push(cancelled.body.locked, cancelled.bodyUsed, await cancelled.text().catch(e => e.name),
                (await cancelled.body.getReader().read()).done);
            output.textContent = log.join('|');
        })();
        "#,
    )
    .await;
    settled(
        &tab,
        "true|true|true|true|true|TypeError|true|65|true|true|true|true|false|true|TypeError|true",
    )
    .await;
}

#[tokio::test]
async fn buffered_fetch_reader_aborts_with_original_reason_without_reissuing_requests() {
    let (tab, listener) = page(
        r#"
        const ctrl = new AbortController(), reason = {stop:true};
        fetch('/stream', {signal:ctrl.signal}).then(async response => {
            const other = response.clone(), finished = response.clone().body.getReader();
            const chunk = await finished.read();
            const reader = response.body.getReader(), same = error => error === reason;
            const closed = reader.closed.catch(same), pending = reader.read().catch(same);
            ctrl.abort(reason);
            const log = [chunk.value.join(','), (await finished.read()).done, await closed,
                await pending, await reader.read().catch(same), await other.text().catch(same),
                response.bodyUsed, other.bodyUsed];
            output.textContent = log.join('|');
        });
        "#,
    )
    .await;
    reply(accept(&listener, "/stream").await, "\u{feff}ok").await;
    settled(
        &tab,
        "239,187,191,111,107|true|true|true|true|true|true|true",
    )
    .await;
    assert!(timeout(Duration::from_millis(50), listener.accept())
        .await
        .is_err());
}
