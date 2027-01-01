//! Dedicated workers through the page API and a single-use loopback server.
use super::{accept, disconnected, page, page_with_head, settled, DEADLINE};
use std::io::ErrorKind;
use tokio::{io::AsyncWriteExt, net::TcpListener};

const SCRIPT: &str = "text/javascript; charset=utf-8";
const EXPECT_ERROR: &str = r#"
    const job = new Worker('/worker.js');
    job.onmessage = () => output.textContent += 'unexpected';
    job.onerror = event => {
        const fields = [event.message, event.filename, event.error, event.detail];
        const leaked = fields.some(value => String(value).includes('private-marker'));
        output.textContent += leaked || event.target !== job ? 'invalid' : event.type;
    };
    job.postMessage('start');
"#;

// Call after the page is idle. Any extra GET would already be queued.
fn no_get(listener: TcpListener) {
    let error = listener.into_std().unwrap().accept().unwrap_err();
    assert_eq!(error.kind(), ErrorKind::WouldBlock);
}

async fn serve(listener: &TcpListener, mime: &str, script: &str) {
    let mut socket = accept(listener, "/worker.js").await;
    let response = format!(
        "HTTP/1.1 200 OK\r\nContent-Type: {mime}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{script}",
        script.len()
    );
    socket.write_all(response.as_bytes()).await.unwrap();
}

#[tokio::test]
async fn named_worker_copies_messages_and_has_an_independent_global() {
    let (tab, listener) = page_with_head(
        r#"<meta http-equiv="Content-Security-Policy"
            content="worker-src 'self'; child-src 'none'; script-src 'unsafe-inline'">"#,
        r#"
        globalThis.onlyInPage = true;
        const job = new Worker('/worker.js', {name:'schedule'});
        const request = {times:[8, 12]};
        job.addEventListener('message', e => {
            const result = e.data;
            output.textContent += [e instanceof MessageEvent && e.target === job,
                result.context, result.path, result.name, result.times.join(','),
                request.times.join(','), typeof globalThis.onlyInWorker].join('|');
        });
        job.postMessage(request);
        request.times[0] = 9;
        "#,
    )
    .await;
    serve(
        &listener,
        SCRIPT,
        r#"
        self.onlyInWorker = true;
        const removed = () => postMessage('removed');
        self.addEventListener('message', removed);
        self.removeEventListener('message', removed);
        self.addEventListener('message', event => {
            const context = self === globalThis && [typeof onlyInPage, typeof window,
                typeof document, typeof localStorage, typeof sessionStorage, typeof indexedDB,
                typeof fetch, typeof Worker, typeof importScripts, typeof setTimeout]
                .every(value => value === 'undefined');
            const times = event.data.times;
            times.push(16);
            self.postMessage({context, name:self.name, path:self.location.pathname, times});
            times[0] = 0;
            self.close();
        });
        "#,
    )
    .await;
    settled(&tab, "true|true|/worker.js|schedule|8,12,16|9,12|undefined").await;
    no_get(listener);
}

#[tokio::test]
async fn blob_worker_keeps_its_source_after_revocation_and_has_its_own_location() {
    let (tab, listener) = page_with_head(
        r#"<meta http-equiv="Content-Security-Policy"
            content="connect-src 'none'; worker-src blob:; script-src 'unsafe-inline'">"#,
        r#"
        const code = `
            self.onmessage = e => {
                postMessage([self.name, location.protocol, location.href === e.data.url,
                    location.origin === e.data.origin, typeof fetch, e.data.value * 2]);
                close();
            };`;
        const blob = new Blob([code], {type:'Application/JavaScript; charset=utf-8'});
        const url = URL.createObjectURL(blob);
        const job = new Worker(url, {type:'classic', name:'local'});
        URL.revokeObjectURL(url);
        job.onerror = () => output.textContent += 'error';
        job.onmessage = e => output.textContent += e.data.join('|');
        job.postMessage({url, origin:location.origin, value:21});
        "#,
    )
    .await;
    settled(&tab, "local|blob:|true|true|undefined|42").await;
    no_get(listener);
}

#[tokio::test]
async fn blob_workers_share_the_live_slot_and_release_it_on_termination() {
    let (tab, listener) = page(
        r#"
        function source(value) {
            return URL.createObjectURL(new Blob(["postMessage('" + value + "'); close();"],
                {type:'text/javascript'}));
        }
        const first = new Worker(source('late'));
        first.onmessage = first.onerror = () => output.textContent += 'late';
        first.terminate();
        const job = new Worker(source('ready'));
        job.onmessage = e => output.textContent += e.data;
        job.onerror = () => output.textContent += 'error';
        for (const url of [source('duplicate'), '/worker.js']) {
            try { new Worker(url); output.textContent += 'accepted'; }
            catch (e) { output.textContent += e.name + '|'; }
        }
        "#,
    )
    .await;
    settled(&tab, "QuotaExceededError|QuotaExceededError|ready").await;
    no_get(listener);
}

#[tokio::test]
async fn blocked_blob_errors_are_cancellable_and_leave_the_live_worker_alone() {
    let (tab, listener) = page_with_head(
        r#"<meta http-equiv="Content-Security-Policy"
            content="connect-src blob:; worker-src 'self'; script-src 'unsafe-inline' blob:">"#,
        r#"
        const url = URL.createObjectURL(new Blob(["postMessage('unexpected'); close();"],
            {type:'text/javascript'}));
        const errors = new Set();
        function blocked() {
            const job = new Worker(url);
            job.onmessage = () => output.textContent += 'unexpected';
            job.onerror = e => {
                if (e.target !== job || errors.has(job)) output.textContent += 'invalid';
                errors.add(job);
                if (errors.size === 2) live.postMessage('ready');
                if (errors.size > 2) output.textContent += 'late';
            };
            job.postMessage(1);
            return job;
        }
        const cancelled = blocked();
        cancelled.onerror = () => output.textContent += 'cancelled';
        cancelled.terminate();
        blocked();
        const live = new Worker('/worker.js');
        live.onmessage = e => output.textContent += e.data;
        live.onerror = () => output.textContent += 'error';
        blocked();
        "#,
    )
    .await;
    serve(
        &listener,
        SCRIPT,
        "self.onmessage = e => { postMessage(e.data); close(); };",
    )
    .await;
    settled(&tab, "ready").await;
    no_get(listener);
}

#[tokio::test]
async fn blob_worker_rejects_missing_revoked_invalid_and_oversized_sources() {
    for source in [
        "const url = 'blob:' + location.origin + '/private-marker';",
        "const url = 'blob:https://example.org/private-marker';",
        "const url = create(code); URL.revokeObjectURL(url);",
        "const url = create(code, 'text/plain');",
        "const url = create(code, '');",
        "const url = create(code + ' '.repeat(256 * 1024));",
        "const url = create(\"throw new Error('private-marker')\");",
    ] {
        let script = format!(
            r#"
            const code = "postMessage('unexpected'); close();";
            const create = (text, type = 'text/javascript') =>
                URL.createObjectURL(new Blob([text], {{type}}));
            {source}
            {}
            "#,
            EXPECT_ERROR.replace("'/worker.js'", "url")
        );
        let (tab, listener) = page(&script).await;
        settled(&tab, "error").await;
        no_get(listener);
    }
}

#[tokio::test]
async fn live_worker_preserves_state_until_graceful_close() {
    let (mut tab, listener) = page(
        r#"
        const job = new Worker('/worker.js');
        job.onmessage = event => output.textContent += event.data;
        job.onerror = () => output.textContent += 'error';
        document.querySelector('button').onclick = () => job.postMessage(3);
        job.postMessage(2);
        "#,
    )
    .await;
    serve(
        &listener,
        SCRIPT,
        r#"
        let total = 0;
        self.onmessage = e => {
            total += e.data;
            postMessage(String(total));
            if (total === 5) close();
        };
        "#,
    )
    .await;
    // The worker is still alive. Wait for its reply without requiring idle.
    tab.wait_for(Some("#status"), Some("2"), None, DEADLINE)
        .await
        .unwrap();
    let button = tab.snapshot().unwrap().elements[0].reference.clone();
    tab.click(&button).await.unwrap();
    settled(&tab, "25").await;
    no_get(listener);
}

#[tokio::test]
async fn unsupported_messages_and_immediate_termination_do_not_issue_a_get() {
    let (tab, listener) = page(
        r#"
        const log = [], cycle = {};
        cycle.self = cycle;
        function attempt(fn) {
            try { fn(); log.push('accepted'); } catch (e) { log.push(e.name); }
        }
        attempt(() => new Worker('/module.js', {type:'module'}));
        const job = new Worker('/worker.js');
        attempt(() => new Worker('/duplicate.js'));
        attempt(() => job.postMessage(cycle));
        attempt(() => job.postMessage({callback:() => 1}));
        attempt(() => job.postMessage('transfer', [new ArrayBuffer(8)]));
        job.onmessage = job.onerror = () => output.textContent += '|late';
        job.terminate();
        job.terminate();
        output.textContent = log.join('|');
        "#,
    )
    .await;
    settled(
        &tab,
        "NotSupportedError|QuotaExceededError|DataCloneError|DataCloneError|NotSupportedError",
    )
    .await;
    no_get(listener);
}

#[tokio::test]
async fn terminate_drops_pending_get_and_releases_the_worker_slot() {
    let (mut tab, listener) = page(
        r#"
        const pending = new Worker('/pending.js');
        pending.onmessage = pending.onerror = () => output.textContent += 'late';
        document.querySelector('button').onclick = () => {
            pending.terminate();
            const next = new Worker('/worker.js');
            next.onmessage = e => output.textContent += e.data;
        };
        "#,
    )
    .await;
    let pending = accept(&listener, "/pending.js").await;
    let button = tab.snapshot().unwrap().elements[0].reference.clone();
    tab.click(&button).await.unwrap();
    serve(&listener, SCRIPT, "postMessage('ready'); close();").await;
    settled(&tab, "ready").await;
    disconnected(pending).await;
    no_get(listener);
}

#[tokio::test]
async fn terminate_in_first_callback_suppresses_queued_messages() {
    let (tab, listener) = page(
        r#"
        const job = new Worker('/worker.js');
        job.onmessage = event => { output.textContent += event.data; job.terminate(); };
        job.onerror = () => output.textContent += 'error';
        "#,
    )
    .await;
    serve(
        &listener,
        SCRIPT,
        "postMessage('first'); postMessage('late');",
    )
    .await;
    settled(&tab, "first").await;
    no_get(listener);
}

#[tokio::test]
async fn csp_and_its_fallbacks_deny_the_script_before_get() {
    for policy in [
        "worker-src 'none'",
        "child-src 'none'",
        "script-src 'unsafe-inline'",
        "default-src 'unsafe-inline'",
    ] {
        let head = format!(r#"<meta http-equiv="Content-Security-Policy" content="{policy}">"#);
        let (tab, listener) = page_with_head(&head, EXPECT_ERROR).await;
        settled(&tab, "error").await;
        no_get(listener);
    }
}

#[tokio::test]
async fn cross_origin_is_denied_directly_and_on_redirect() {
    let other = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/private-marker", other.local_addr().unwrap());
    let (tab, listener) = page(&EXPECT_ERROR.replace("/worker.js", &url)).await;
    settled(&tab, "error").await;
    no_get(listener);

    let (tab, listener) = page(EXPECT_ERROR).await;
    let mut socket = accept(&listener, "/worker.js").await;
    let response = format!(
        "HTTP/1.1 302 Found\r\nLocation: {url}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
    );
    socket.write_all(response.as_bytes()).await.unwrap();
    drop(socket);
    settled(&tab, "error").await;
    no_get(listener);
    no_get(other);
}

#[tokio::test]
async fn mime_syntax_deadline_and_handler_failures_deliver_one_sanitized_error() {
    for (mime, script) in [
        ("text/plain", "postMessage('not JavaScript');"),
        (SCRIPT, "const broken = ;"),
        (SCRIPT, "throw new Error('private-marker');"),
        // Even a finite job cannot keep the page waiting past its turn budget.
        (SCRIPT, "const until = Date.now()+400; while (Date.now()<until) {} postMessage('late'); close();"),
        (
            SCRIPT,
            "self.onmessage = () => { throw new Error('private-marker'); };",
        ),
    ] {
        let (tab, listener) = page(EXPECT_ERROR).await;
        serve(&listener, mime, script).await;
        settled(&tab, "error").await;
        no_get(listener);
    }
}

#[tokio::test]
async fn oversized_script_is_rejected_before_reading_the_body() {
    let (tab, listener) = page(EXPECT_ERROR).await;
    let mut socket = accept(&listener, "/worker.js").await;
    let headers = format!(
        "HTTP/1.1 200 OK\r\nContent-Type: {SCRIPT}\r\nContent-Length: {}\r\n\r\n",
        256 * 1024 + 1
    );
    // Hold the response open. The size check must reject the declared
    // length without waiting for a body, EOF or a transport timeout.
    socket.write_all(headers.as_bytes()).await.unwrap();
    settled(&tab, "error").await;
    disconnected(socket).await;
    no_get(listener);
}
