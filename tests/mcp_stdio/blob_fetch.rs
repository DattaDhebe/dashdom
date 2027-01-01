//! Response bytes, local object URLs and page boundaries over stdio.
use super::Client;
use serde_json::{json, Value};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};
const BINARY: &[u8] = &[0xef, 0xbb, 0xbf, 65, 0, 255, 0xc3, 40, 0x80];

async fn check(scripts: &[&str], policy: &str, payload: Option<&[u8]>) -> Vec<Value> {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let origin = format!("http://{}", listener.local_addr().unwrap());
    let pages: Vec<_> = scripts
        .iter()
        .map(|script| {
            format!(
                r#"<!doctype html><meta charset="utf-8"><output></output><script>
        async function failure(work) {{
            try {{ await work(); return "unexpected"; }}
            catch (error) {{ return error.name; }}
        }}
        function done(result) {{
            const out=document.querySelector("output");
            out.textContent=JSON.stringify(result);
            out.setAttribute("data-ready","");
        }}
        (async () => {{ {script} }})().then(done, error=>done({{unexpected:error.name}}));
        </script>"#
            )
            .into_bytes()
        })
        .collect();
    let policy = if policy.is_empty() {
        String::new()
    } else {
        format!("Content-Security-Policy: {policy}\r\n")
    };
    let payload = payload.map(<[u8]>::to_vec);
    let server = tokio::spawn(async move {
        for (index, page) in pages.iter().enumerate() {
            let mut replies = vec![(format!("/page-{index}"), "text/html", page.as_slice())];
            if let Some(bytes) = &payload {
                replies.push(("/binary".into(), "application/octet-stream", bytes));
            }
            for (path, mime, data) in replies {
                let mut reader = BufReader::new(listener.accept().await.unwrap().0);
                let mut headers = String::new();
                while !headers.ends_with("\r\n\r\n") {
                    assert_ne!(reader.read_line(&mut headers).await.unwrap(), 0);
                }
                assert!(headers.starts_with(&format!("GET {path} ")));
                let mut stream = reader.into_inner();
                let head=format!("HTTP/1.1 200 OK\r\nContent-Type: {mime}\r\n{policy}Content-Length: {}\r\nConnection: close\r\n\r\n",data.len());
                stream.write_all(head.as_bytes()).await.unwrap();
                stream.write_all(data).await.unwrap();
            }
        }
    });
    let mut client = Client::start(true);
    let mut answers = Vec::new();
    for i in 0..scripts.len() {
        let url = format!("{origin}/page-{i}");
        client.call("dashdom_navigate", json!({"url":url}));
        client.call(
            "dashdom_wait",
            json!({"selector":"output[data-ready]","timeout_ms":4000}),
        );
        let answer = client.call(
            "dashdom_extract",
            json!({"selector":"output","text_only":true}),
        );
        answers.push(serde_json::from_str(answer["texts"][0].as_str().unwrap()).unwrap());
    }
    client.finish();
    tokio::time::timeout(super::DEADLINE, server)
        .await
        .unwrap()
        .unwrap();
    answers
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn network_bytes_survive_text_replacement_bom_and_clone_consumption() {
    let result = check(
        &[r#"
        const response=await fetch("/binary");
        const stream=response.clone().body.getReader(), blob=await response.clone().blob();
        const chunk=await stream.read(), bytes=await response.clone().bytes();
        bytes[0]=12;
        return [[...chunk.value],(await stream.read()).done,[...await blob.bytes()],blob.type,
            [...new Uint8Array(await response.clone().arrayBuffer())], await blob.text(), await response.text(),
            response.bodyUsed, await failure(()=>response.bytes())];
        "#],
        "",
        Some(BINARY),
    ).await;
    assert_eq!(
        result,
        [json!([
            BINARY,
            true,
            BINARY,
            "application/octet-stream",
            BINARY,
            "A\0��(�",
            "A\0��(�",
            true,
            "TypeError"
        ])]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn whole_body_text_reads_only_the_view_and_strips_exactly_one_bom() {
    let result = check(
        &[r#"
        const source=Uint8Array.of(88,239,187,191,239,187,191,65,0,255,89);
        const slice=new Blob([source]).slice(1,-1);
        const json=new Blob(['x\uFEFF{"n":1}!']).slice(1,-1);
        return [await slice.text(), await new Response(slice).text(), await new Response(json).json()];
        "#],
        "",
        None,
    )
    .await;
    let expected = "\u{feff}A\0�";
    assert_eq!(result, [json!([expected, expected, {"n": 1}])]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn both_transport_paths_keep_full_utf8_beyond_the_public_encoder_limit() {
    for tail in [vec![], vec![0, 255]] {
        let mut data = vec![b'a'; 65_535];
        data.extend_from_slice("🚆".as_bytes());
        data.extend_from_slice(&tail);
        let result = check(
            &[r#"
            const r=await fetch("/binary"), blob=await r.clone().blob();
            const full=await r.bytes();
            return [blob.size, full.length, [...full.slice(-4)], (await blob.text()).slice(65535)];
        "#],
            "",
            Some(&data),
        )
        .await;
        let text = if tail.is_empty() { "🚆" } else { "🚆\0�" };
        assert_eq!(
            result,
            [json!([
                data.len(),
                data.len(),
                &data[data.len() - 4..],
                text
            ])]
        );
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn object_urls_are_independent_of_each_other_and_of_in_flight_reads() {
    let result = check(
        &[r#"
        const file=new Blob(["hello"],{type:"Text/PLAIN"});
        const u=URL.createObjectURL(file), other=URL.createObjectURL(file);
        URL.revokeObjectURL(u+'#title');
        const ready=fetch(u+'#title');
        URL.revokeObjectURL(u);
        URL.revokeObjectURL(u);
        URL.revokeObjectURL("unknown");
        const r=await ready;
        return [u.startsWith("blob:"+location.origin+"/"),u!==other,r.url===u,r.status,r.type,
            r.headers.get("content-type"),r.headers.get("content-length"),await r.text(),
            await failure(()=>fetch(u)),await (await fetch(other)).text(),
            await failure(()=>fetch(other+"?unknown")),await failure(()=>fetch(other,{method:"POST"})),
            await failure(()=>URL.createObjectURL("text"))];
        "#],
        "",
        None,
    ).await;
    assert_eq!(
        result,
        [json!([
            true,
            true,
            true,
            200,
            "basic",
            "text/plain",
            "5",
            "hello",
            "TypeError",
            "hello",
            "TypeError",
            "TypeError",
            "TypeError"
        ])]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn byte_ranges_use_inclusive_endpoints_and_reject_invalid_offsets() {
    let result = check(
        &[r#"
        const u=URL.createObjectURL(new Blob(["12345"],{type:"text/plain"}));
        function part(range){return fetch(u,{headers:new Headers([["Range",range]])});}
        const a=await part("bytes=1-3"), b=await part("bytes=-2"), c=await part("bytes=3-99");
        const bad=[];
        for(const range of ["bytes=5-","items=1-2","bytes=2-0","bytes=0-1,2-3","bytes=-"])
            bad.push(await failure(()=>part(range)));
        return [a.status,await a.text(),a.headers.get("Content-Range"),a.headers.get("Content-Length"),
            b.status,await b.text(),await c.text(),bad];
    "#],"connect-src blob:",None).await;
    assert_eq!(
        result,
        [json!([
            206,
            "234",
            "bytes 1-3/5",
            "3",
            206,
            "45",
            "45",
            vec!["TypeError"; 5]
        ])]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn only_explicit_blob_sources_authorize_object_urls_under_a_connect_policy() {
    for (policy, want) in [
        ("connect-src 'none'", "TypeError"),
        ("connect-src 'self'", "TypeError"),
        ("connect-src *", "TypeError"),
        (
            "default-src 'none'; script-src 'unsafe-inline'",
            "TypeError",
        ),
        ("connect-src blob:, connect-src 'none'", "TypeError"),
        (
            "default-src 'none'; script-src 'unsafe-inline'; connect-src blob:",
            "ok",
        ),
    ] {
        let result = check(
            &[r#"
            const url=URL.createObjectURL(new Blob(["ok"]));
            try{return await (await fetch(url)).text();}catch(e){return e.name;}
        "#],
            policy,
            None,
        )
        .await;
        assert_eq!(result, [json!(want)], "{policy}");
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn object_url_registry_ends_with_the_page_even_on_the_same_origin() {
    let result = check(
        &[
            r#"
        const url=URL.createObjectURL(new Blob(["page one"]));
        localStorage.setItem("link",url);
        return await (await fetch(url)).text();
    "#,
            r#"
        const url=localStorage.getItem("link");
        return [url.startsWith("blob:"),await failure(()=>fetch(url))];
    "#,
        ],
        "",
        None,
    )
    .await;
    assert_eq!(result, [json!("page one"), json!([true, "TypeError"])]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn aborting_object_url_fetches_stops_pending_and_unconsumed_bodies() {
    let result = check(
        &[r#"
        const url=URL.createObjectURL(new Blob(["test"]));
        const first=new AbortController(), later=new AbortController();
        const aborted=fetch(url,{signal:first.signal});
        first.abort();
        const early=await failure(()=>aborted);
        const r=await fetch(url,{signal:later.signal});
        const copy=r.clone();later.abort();
        return [early,await failure(()=>r.arrayBuffer()),await failure(()=>copy.blob()),await (await fetch(url)).text()];
        "#],
        "",
        None,
    ).await;
    assert_eq!(
        result,
        [json!(["AbortError", "AbortError", "AbortError", "test"])]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn revocation_releases_registry_capacity_and_blobs_limit_part_counts() {
    let result = check(
        &[r#"
        const b=new Blob(["test"]), urls=[];
        for(let i=0;i<128;i++) urls.push(URL.createObjectURL(b));
        const quota=await failure(()=>URL.createObjectURL(b));
        URL.revokeObjectURL(urls[0]);
        const next=URL.createObjectURL(b);
        return [quota,await failure(()=>new Blob(Array(4097).fill(""))),
            await (await fetch(next)).text(),await failure(()=>fetch(urls[0]))];
    "#],
        "",
        None,
    )
    .await;
    assert_eq!(
        result,
        [json!([
            "QuotaExceededError",
            "QuotaExceededError",
            "test",
            "TypeError"
        ])]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn xhr_binary_response_types_receive_network_bytes_and_object_url_slices() {
    let result = check(
        &[r#"
        const file = new Blob([Uint8Array.of(30, 0, 255, 90)], {type:"application/x-test"});
        const url = URL.createObjectURL(file);
        async function read(source, type) {
            const xhr = new XMLHttpRequest();
            xhr.open("GET", source);
            xhr.responseType = type;
            if (source === url) xhr.setRequestHeader("Range", "bytes=1-2");
            await new Promise((ok, fail) => {
                xhr.onload = ok;
                xhr.onerror = () => fail(new Error());
                xhr.send();
            });
            const value = xhr.response;
            const bytes = type === "blob" ? await value.bytes() : new Uint8Array(value);
            return [xhr.status, value instanceof Blob ? value.type : value instanceof ArrayBuffer,
                [...bytes], await failure(() => xhr.responseText)];
        }
        return [await read("/binary", "arraybuffer"), await read(url, "blob"),
            await read(url, "arraybuffer")];
    "#],
        "",
        Some(BINARY),
    )
    .await;
    assert_eq!(
        result,
        [json!([
            [200, true, BINARY, "InvalidStateError"],
            [206, "application/x-test", [0, 255], "InvalidStateError"],
            [206, true, [0, 255], "InvalidStateError"]
        ])]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn xhr_blob_reads_preserve_the_received_type_and_bytes() {
    let result = check(
        &[r#"
        const xhr = new XMLHttpRequest();
        xhr.open("GET", "/binary");
        xhr.responseType = "blob";
        await new Promise((ok, fail) => {
            xhr.onload = ok;
            xhr.onerror = () => fail(new Error());
            xhr.send();
        });
        return [xhr.response.type, [...await xhr.response.bytes()], xhr.responseURL.endsWith("/binary")];
        "#],
        "",
        Some(BINARY),
    ).await;
    assert_eq!(result, [json!(["application/octet-stream", BINARY, true])]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn iterator_resume_reuses_the_cursor_and_orders_concurrent_pulls() {
    let result = check(
        &[r#"
        const bytes = new Uint8Array(9001);
        bytes.set([24,25], 4095);
        bytes.set([53,54], 8191);
        const response = new Response(bytes), stream = response.body;
        const it = stream.values({preventCancel:true});
        const pending = it.next(), stop = it.return("stop"), last = it.next();
        const first = await pending;
        const result = [first.value.at(-1), (await stop).value, (await last).done,
            response.bodyUsed, stream.locked];
        const rest = stream.values();
        const [a,b,c] = await Promise.all([rest.next(), rest.next(), rest.next()]);
        return [...result, a.value[0], a.value.at(-1), b.value[0], b.value.length, c.done,
            stream.locked, await failure(() => response.bytes())];
        "#],
        "",
        None,
    )
    .await;
    assert_eq!(
        result,
        [json!([
            24,
            "stop",
            true,
            true,
            false,
            25,
            53,
            54,
            809,
            true,
            false,
            "TypeError"
        ])]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn abort_rejects_the_iterator_and_releases_the_response_lock() {
    let result = check(
        &[r#"
        const ctrl = new AbortController();
        const r = await fetch("/binary", {signal:ctrl.signal});
        const stream = r.body, it = stream.values();
        ctrl.abort();
        return [await failure(() => it.next()), stream.locked, (await it.next()).done];
        "#],
        "",
        Some(BINARY),
    )
    .await;
    assert_eq!(result, [json!(["AbortError", false, true])]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn local_object_url_read_support_does_not_enable_uploads() {
    let result = check(
        &[r#"
        const bin = new Uint8Array([42]), blob = new Blob([bin]);
        const url = URL.createObjectURL(blob);
        const outcomes = [];
        for (const body of [blob, bin, bin.buffer, new DataView(bin.buffer)]) {
            outcomes.push(await failure(() => fetch("/upload", {method:"POST", body})));
        }
        outcomes.push(await failure(() => fetch(url, {body:"bad"})));
        return outcomes;
        "#],
        "",
        None,
    )
    .await;
    assert_eq!(result, [json!(vec!["TypeError"; 5])]);
}
