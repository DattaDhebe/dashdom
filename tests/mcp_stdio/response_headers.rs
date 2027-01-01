//! Inspect page-visible response metadata over the public MCP interface.
use super::Client;
use serde_json::{json, Value};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

const DATA: &str = concat!(
    "HTTP/1.1 201 Created\r\n",
    "Content-Type: text/plain\r\nContent-Language: en\r\n",
    "Cache-Control: no-cache\r\nCache-Control: max-age=0\r\n",
    "Last-Modified: Tue, 02 Jan 2024 00:00:00 GMT\r\n",
    "Expires: Wed, 03 Jan 2024 00:00:00 GMT\r\nPragma: no-cache\r\n",
    "Set-Cookie: sid=private; HttpOnly\r\nX-Internal: private\r\nETag: \"hidden\"\r\n",
    "Content-Length: 6\r\nConnection: close\r\n\r\nHello!"
);

async fn run(script: &str, requests: &'static [&'static str]) -> Value {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/", listener.local_addr().unwrap());
    let html = format!(
        r#"<!doctype html>
        <output></output><script>
        function done(value) {{
            const out = document.querySelector('output');
            out.textContent = JSON.stringify(value);
            out.id = 'done';
        }}
        function throwsTypeError(fn) {{
            try {{ fn(); }} catch (error) {{ return error instanceof TypeError; }}
            return false;
        }}
        (async () => {{ {script} }})().then(done, error => done({{error:error.name}}));
        </script>"#
    );
    let page =
        format!("HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n{html}");
    let server = tokio::spawn(async move {
        for path in std::iter::once("/").chain(requests.iter().copied()) {
            let mut reader = BufReader::new(listener.accept().await.unwrap().0);
            let mut headers = String::new();
            while !headers.ends_with("\r\n\r\n") {
                assert_ne!(reader.read_line(&mut headers).await.unwrap(), 0);
            }
            assert_eq!(headers.split_whitespace().nth(1), Some(path));
            let reply = match path {
                "/" => page.as_str(),
                "/start" => "HTTP/1.1 302 Found\r\nLocation: /data#part\r\nContent-Language: stale\r\nPragma: redirect\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
                "/data" => DATA,
                // Metadata from a response with an incomplete body must not survive.
                "/broken" => "HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 8\r\nConnection: close\r\n\r\ncut",
                _ => unreachable!(),
            };
            reader
                .into_inner()
                .write_all(reply.as_bytes())
                .await
                .unwrap();
        }
    });
    let mut client = Client::start(true);
    client.call("dashdom_navigate", json!({"url":url}));
    client.call(
        "dashdom_wait",
        json!({"selector":"#done","timeout_ms":3000}),
    );
    let output = client.call(
        "dashdom_extract",
        json!({"selector":"#done","text_only":true}),
    );
    client.finish();
    let actual: Value = serde_json::from_str(output["texts"][0].as_str().unwrap()).unwrap();
    assert!(actual.get("error").is_none(), "{actual}");
    tokio::time::timeout(super::DEADLINE, server)
        .await
        .unwrap()
        .unwrap();
    actual
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn headers_normalize_combine_iterate_and_validate() {
    let actual = run(
        r#"
        const original = new Headers([["Z", "last"], ["x-name", "  a\t"], ["X-Name", "b"]]);
        const h = new Headers(original), seen = [];
        h.append("X-NAME", "c");
        h.set("a", "value");
        h.forEach(function(value, key, owner) {
            if (owner === h) this.push([key, value]);
        }, seen);
        const entries = [...h.entries()], keys = [...h.keys()], values = [...h.values()];
        h.set("X-Name", "updated");
        h.delete("z");
        const invalid = [
            () => new Headers([["a"]]), () => new Headers([["a", "b", "c"]]),
            () => h.get("bad name"), () => h.has(""), () => h.delete("bad:name"),
            () => h.set("a", "one\r\ntwo"), () => h.append("a", "bad\0value"),
            () => h.set("a", "\u0100")
        ];
        return {entries, keys, values, seen, invalid:invalid.every(throwsTypeError),
            current:[...h], deleted:!h.has("Z") && h.get("Z") === null,
            original:original.get("X-NAME")};
        "#,
        &[],
    )
    .await;
    let pairs = json!([["a", "value"], ["x-name", "a, b, c"], ["z", "last"]]);
    assert_eq!(
        actual,
        json!({
            "entries":pairs, "seen":pairs, "keys":["a","x-name","z"],
            "values":["value","a, b, c","last"], "invalid":true,
            "current":[["a","value"],["x-name","updated"]], "deleted":true, "original":"a, b"
        })
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn constructed_responses_infer_types_and_keep_independent_guarded_headers() {
    let actual = run(
        r#"
        const type = response => response.headers.get("Content-Type");
        const source = new Headers({"X-Local":"start", "Set-Cookie":"ignored"});
        const response = Response.json({count:2}, {status:201, statusText:"Saved", headers:source});
        source.set("x-local", "source");
        const copy = response.clone();
        response.headers.set("X-Local", "original");
        copy.headers.append("x-local", "copy");
        response.headers.set("Set-Cookie", "ignored");
        copy.headers.append("set-cookie", "ignored");
        return {
            types:[type(new Response()), type(new Response("")), type(new Response(new URLSearchParams())),
                type(response), type(Response.json(2, {headers:{"content-type":"application/custom"}}))],
            original:[...response.headers], copy:[...copy.headers],
            status:[copy.status, copy.statusText, new Response().statusText],
            invalid:throwsTypeError(() => new Response(null, {statusText:"bad\nline"})),
            values:[(await response.json()).count, (await copy.json()).count]
        };
        "#,
        &[],
    )
    .await;
    assert_eq!(
        actual,
        json!({
            "types":[null, "text/plain;charset=UTF-8", "application/x-www-form-urlencoded;charset=UTF-8",
                     "application/json", "application/custom"],
            "original":[["content-type","application/json"],["x-local","original"]],
            "copy":[["content-type","application/json"],["x-local","start, copy"]],
            "status":[201,"Saved",""], "invalid":true, "values":[2,2]
        })
    );
}

const VISIBLE: &str = concat!(
    "cache-control: no-cache, max-age=0\r\n",
    "content-language: en\r\ncontent-length: 6\r\ncontent-type: text/plain\r\n",
    "expires: Wed, 03 Jan 2024 00:00:00 GMT\r\n",
    "last-modified: Tue, 02 Jan 2024 00:00:00 GMT\r\npragma: no-cache\r\n"
);

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn fetch_and_clone_expose_only_immutable_safelisted_headers() {
    let actual = run(
        r#"
        const response = await fetch("/data#section"), copy = response.clone();
        const metadata = r => {
            const h = r.headers;
            return [r.statusText, h instanceof Headers && h === r.headers,
                h.get("Set-Cookie") === null && !h.has("X-Internal") && !h.has("etag"),
                throwsTypeError(() => h.set("X-New", "1")),
                throwsTypeError(() => h.append("pragma", "2")),
                throwsTypeError(() => h.delete("content-type")),
                [...h].map(([name, value]) => name + ": " + value + "\r\n").join("")];
        };
        const editable = new Headers(response.headers);
        editable.set("Content-Type", "local");
        return [response.headers !== copy.headers, metadata(response), metadata(copy), await copy.text()];
        "#,
        &["/data"],
    )
    .await;
    let metadata = json!(["Created", true, true, true, true, true, VISIBLE]);
    assert_eq!(actual, json!([true, metadata, metadata, "Hello!"]));
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn only_the_final_response_sets_fetch_and_xhr_metadata() {
    let actual = run(
        r#"
        const response = await fetch("/start");
        const copy = response.clone(), url = location.origin + "/data";
        const xhr = new XMLHttpRequest();
        xhr.open("GET", "/start");
        const loaded = await new Promise(resolve => {
            xhr.onload = () => resolve(xhr.responseURL === url && xhr.status === 201);
            xhr.onerror = () => resolve(false);
            xhr.send();
        });
        return [response.url === url, response.redirected, copy.redirected, copy.type,
            copy.headers.get("content-language"), copy.headers.get("location"),
            loaded, xhr.getResponseHeader("pragma"), xhr.getResponseHeader("content-language")];
        "#,
        &["/start", "/data", "/start", "/data"],
    )
    .await;
    assert_eq!(
        actual,
        json!([true, true, true, "basic", "en", null, true, "no-cache", "en"])
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn header_iteration_and_failed_writes_preserve_the_list() {
    let actual = run(
        r#"
        const h = new Headers([["b","2"],["a","1"]]), rows = h.entries();
        const first = rows.next().value;
        first[1] = "edited";
        h.set("b", "updated");
        h.append("c", "3");
        const standalone = new Headers([["Set-Cookie", "a=1"],["Set-Cookie","b=2"]]);
        const cookies = standalone.getSetCookie();
        cookies.length = 0;
        const capped = new Headers();
        for (let i = 0; i < 128; i++) capped.append("a","v");
        let rejected = 0;
        try { capped.append("a", "extra"); } catch (e) { rejected += e instanceof RangeError; }
        capped.set("a","updated");
        try { capped.set("a","x".repeat(16384)); } catch (e) { rejected += e instanceof RangeError; }
        return [h.get("a"), [...rows], standalone.getSetCookie(), rejected, capped.get("a")];
        "#,
        &[],
    )
    .await;
    assert_eq!(
        actual,
        json!([
            "1",
            [["b", "updated"], ["c", "3"]],
            ["a=1", "b=2"],
            2,
            "updated"
        ])
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn xhr_metadata_tracks_the_completed_response_and_resets_on_reuse_abort_and_error() {
    let actual = run(
        r#"
        const xhr = new XMLHttpRequest();
        const empty = () => xhr.status === 0 && xhr.statusText === "" && xhr.responseURL === "" &&
            xhr.getResponseHeader("Content-Type") === null && xhr.getAllResponseHeaders() === "";
        const send = () => new Promise(resolve => {
            xhr.onload = () => resolve("load");
            xhr.onerror = () => resolve("error");
            xhr.send();
        });
        const before = empty();
        xhr.open("GET", "/data#section");
        const loaded = [await send(), xhr.status, xhr.statusText, xhr.responseURL === location.origin + "/data",
            xhr.getResponseHeader("CACHE-control"), xhr.getResponseHeader("Set-Cookie") === null,
            xhr.getResponseHeader("x-internal") === null, xhr.getAllResponseHeaders()];
        xhr.open("GET", "/data");
        const reopened = empty();
        await send();
        xhr.abort();
        const aborted = empty();
        xhr.open("GET", "/broken");
        return [before, loaded, reopened, aborted, await send(), empty()];
        "#,
        &["/data", "/data", "/broken"],
    )
    .await;
    assert_eq!(
        actual,
        json!([
            true,
            [
                "load",
                201,
                "Created",
                true,
                "no-cache, max-age=0",
                true,
                true,
                VISIBLE
            ],
            true,
            true,
            "error",
            true
        ])
    );
}
