//! Local Blob and Response bodies exercised through a page script and MCP.
use super::keyboard::page;
use serde_json::{json, Value};

async fn check(script: &str, expected: Value) {
    let mut client = page(&format!(
        r#"<script>
        function done(value) {{
            const log = document.getElementById("log");
            log.textContent = JSON.stringify(value);
            log.setAttribute("data-ready", "");
        }}
        (async () => {{ {script} }})().then(done, e => done({{error:e.name}}));
        </script>"#
    ))
    .await;
    client.call(
        "dashdom_wait",
        json!({"selector":"#log[data-ready]","timeout_ms":3000}),
    );
    let output = client.call(
        "dashdom_extract",
        json!({"selector":"#log","text_only":true}),
    );
    client.finish();
    let actual: Value = serde_json::from_str(output["texts"][0].as_str().unwrap()).unwrap();
    assert_eq!(actual, expected);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn each_string_part_normalizes_surrogates_and_respects_the_endings_option() {
    let native = if cfg!(windows) {
        "a\r\nb\r\nc\r\nd"
    } else {
        "a\nb\nc\nd"
    };
    check(
        r#"
        const blob = new Blob(["a\uD800", "\uDC00", "🚆", "\0"], {type:"Text/PLAIN; Charset=UTF-8"});
        const lines = "a\r\nb\rc\nd";
        return [blob instanceof Blob, Object.prototype.toString.call(blob), blob.size, blob.type,
            await blob.text(), await new Blob([lines]).text(),
            await new Blob([lines], {endings:"native"}).text(),
            new Blob([], {type:"bad\nvalue"}).type, new Blob([], {type:"café"}).type];
        "#,
        json!([true, "[object Blob]", 12, "text/plain; charset=utf-8", "a��🚆\0",
            "a\r\nb\rc\nd", native, "", ""]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn nested_blobs_snapshot_buffer_windows_and_return_independent_copies() {
    check(
        r#"
        const source = Uint8Array.of(42, 0, 255, 1, 2, 3, 4, 42), tail = Uint8Array.of(5, 6);
        const nested = new Blob([new Int8Array(source.buffer, 1, 1), new Uint16Array(source.buffer, 2, 1)]);
        const blob = new Blob([nested, new DataView(source.buffer, 4, 2), source.subarray(6, 7), tail.buffer]);
        source.fill(10);
        tail.fill(11);
        const bytes = await blob.bytes(), buffer = await blob.arrayBuffer();
        bytes.fill(12);
        const saved = [...new Uint8Array(buffer)];
        new Uint8Array(buffer).fill(13);
        return [blob.size, bytes instanceof Uint8Array, buffer instanceof ArrayBuffer, saved,
            [...await blob.bytes()], [...new Uint8Array(await blob.arrayBuffer())], [...await nested.bytes()]];
        "#,
        json!([8, true, true, [0,255,1,2,3,4,5,6], [0,255,1,2,3,4,5,6],
            [0,255,1,2,3,4,5,6], [0,255,1]]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn slices_use_byte_offsets_and_their_own_content_type() {
    check(
        r#"
        const blob = new Blob(["aéZ"], {type:"text/plain"});
        const middle = blob.slice(-3, -1, "Text/CUSTOM");
        return [blob.size, middle.size, middle.type, await middle.text(), [...await middle.bytes()],
            await middle.slice(0, 1).text(), await blob.slice(-100, 100).text(),
            blob.slice().type, blob.slice(3, 1).size, blob.slice(1, 3, "bad\tvalue").type, blob.type,
            await Promise.all([1.5, 1.7, 2.5, -1.7].map(i => new Blob(["abcde"]).slice(i).text()))];
        "#,
        json!([4, 2, "text/custom", "é", [195,169], "�", "aéZ", "", 0, "", "text/plain", ["cde","cde","cde","de"]]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn blob_streams_have_independent_reader_locks_cursors_and_cancellation() {
    check(
        r#"
        const source = Uint8Array.from({length:9001}, (_, i) => i % 251);
        const blob = new Blob([source]), stream = blob.stream(), second = blob.stream();
        const reader = stream.getReader(), other = second.getReader();
        const log = [stream instanceof ReadableStream, reader instanceof ReadableStreamDefaultReader,
            stream !== second, stream.locked, (await other.read()).value[0]];
        await other.cancel();
        let offset = 0, matches = true;
        for (;;) {
            const {value, done} = await reader.read();
            if (done) break;
            if (!(value instanceof Uint8Array)) return ["wrong chunk type"];
            for (const byte of value) if (byte !== source[offset++]) matches = false;
            value.fill(0);
        }
        log.push(matches, offset, await reader.closed === undefined, (await other.read()).done);
        reader.releaseLock();
        const fresh = blob.stream().getReader();
        log.push(stream.locked, (await fresh.read()).value[1], (await blob.bytes())[1]);
        await fresh.cancel();
        return log;
        "#,
        json!([true, true, true, true, 0, true, 9001, true, true, false, 1, 1]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn response_clones_preserve_a_blob_byte_for_byte_while_text_decodes_utf8() {
    check(
        r#"
        const source = new Blob([Uint8Array.of(239,187,191,65,0,255)], {type:"Application/Octet-Stream"});
        const response = new Response(source), bytes = response.clone(), buffer = response.clone();
        const copy = response.clone();
        copy.headers.set("Content-Type", "text/custom");
        const typed = await copy.blob();
        const result = [response.headers.get("Content-Type"), typed instanceof Blob, typed.type,
            [...await typed.bytes()], [...await bytes.bytes()], [...new Uint8Array(await buffer.arrayBuffer())],
            response.bodyUsed, await response.text(), await source.text()];
        return [...result, [response, copy, bytes, buffer].every(r => r.bodyUsed)];
        "#,
        json!(["application/octet-stream", true, "text/custom",
            [239,187,191,65,0,255], [239,187,191,65,0,255], [239,187,191,65,0,255],
            false, "A\0�", "A\0�", true]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn responses_copy_typed_views_and_raw_buffers_before_the_source_changes() {
    check(
        r#"
        const data = Uint8Array.of(12, 255, 0, 128, 34);
        const full = new Response(data.buffer), view = new Response(data.subarray(1, 4));
        const copy = view.clone(), slice = new Response(new DataView(data.buffer, 2, 2));
        data.fill(9);
        const reader = copy.body.getReader(), chunks = [];
        for (;;) {
            const next = await reader.read();
            if (next.done) break;
            chunks.push(...next.value);
        }
        const json = new Response(new TextEncoder().encode('{"n":12}'));
        return [full.headers.has("content-type"), [...await full.bytes()], chunks,
            [...await view.bytes()], [...await (await slice.blob()).bytes()], (await json.json()).n];
        "#,
        json!([false, [12,255,0,128,34], [255,0,128], [255,0,128], [0,128], 12]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn response_coerces_ordinary_values_and_rejects_unsupported_body_sources() {
    check(
        r#"
        const values = [1, false, {}, {toString(){return "a\uD800";}}];
        const texts = await Promise.all(values.map(value => new Response(value).text()));
        const errors = [];
        for (const value of [Symbol(), new FormData(), new Blob().stream()]) {
            try { new Response(value); errors.push("accepted"); }
            catch (e) { errors.push(e.name); }
        }
        return [texts, new Response(1).headers.get("Content-Type"), errors];
        "#,
        json!([
            ["1", "false", "[object Object]", "a�"],
            "text/plain;charset=UTF-8",
            ["TypeError", "TypeError", "TypeError"]
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn empty_blobs_are_consumable_but_null_responses_remain_reusable() {
    check(
        r#"
        const blob = new Blob(), empty = new Response(blob);
        const none = new Response(null, {status:204, headers:{"Content-Type":"text/plain"}});
        const result = await none.blob();
        return [blob.size, blob.type, (await blob.stream().getReader().read()).done,
            empty.body !== null, (await empty.arrayBuffer()).byteLength, empty.bodyUsed,
            none.body === null, result.size, result.type, (await none.bytes()).length,
            (await none.arrayBuffer()).byteLength, none.bodyUsed, none.clone().body === null];
        "#,
        json!([
            0,
            "",
            true,
            true,
            0,
            true,
            true,
            0,
            "text/plain",
            0,
            0,
            false,
            true
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn invalid_constructors_and_clones_throw_while_body_readers_reject() {
    check(
        r#"
        function failure(fn) {
            let result;
            try { result = fn(); } catch (e) { return "throw " + e.name; }
            if (!(result instanceof Promise)) return "returned";
            return result.then(() => "resolved", e => "reject " + e.name);
        }
        const r = new Response(new Blob(["once"])), reader = r.body.getReader();
        const errors = await Promise.all([
            () => new Blob("abc"), () => new Blob([Symbol()]),
            () => new Blob([], {endings:"invalid"}), () => new Response(new Blob(), {status:204}),
            () => Blob.prototype.slice.call({}), () => Blob.prototype.stream.call({}),
            () => r.clone(), () => Blob.prototype.bytes.call({}), () => r.blob()
        ].map(failure));
        reader.releaseLock();
        return [errors, await r.text(), failure(() => r.clone()),
            await failure(() => r.bytes()), await failure(() => r.arrayBuffer())];
        "#,
        json!([
            [
                "throw TypeError",
                "throw TypeError",
                "throw TypeError",
                "throw TypeError",
                "throw TypeError",
                "throw TypeError",
                "throw TypeError",
                "reject TypeError",
                "reject TypeError"
            ],
            "once",
            "throw TypeError",
            "reject TypeError",
            "reject TypeError"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn async_iteration_preserves_blob_and_response_bytes_and_releases_the_lock() {
    check(
        r#"
        const blob = new Blob([Uint8Array.of(0, 255, 128), "é"]);
        const response = new Response(blob);
        async function collect(stream) {
            const bytes = [];
            for await (const chunk of stream) {
                if (!stream.locked || !(chunk instanceof Uint8Array)) return ["unexpected reader"];
                bytes.push(...chunk);
            }
            return [bytes, stream.locked];
        }
        return [await collect(blob.stream()), await collect(response.body), response.bodyUsed,
            await collect(new Blob().stream())];
        "#,
        json!([
            [[0, 255, 128, 195, 169], false],
            [[0, 255, 128, 195, 169], false],
            true,
            [[], false]
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn values_locks_immediately_and_return_before_the_first_pull_cancels_by_default() {
    check(
        r#"
        const response = new Response("unread"), stream = response.body, iterator = stream.values();
        const log = [stream.locked, response.bodyUsed, iterator[Symbol.asyncIterator]() === iterator];
        for (const open of [() => stream.getReader(), () => stream.values()]) {
            try { open(); log.push("accepted"); } catch (error) { log.push(error.name); }
        }
        const result = await iterator.return("stop");
        const next = await iterator.next();
        return [...log, result.done, result.value, next.done, next.value === undefined,
            stream.locked, response.bodyUsed, (await stream.getReader().read()).done];
        "#,
        json!([true, false, true, "TypeError", "TypeError", true, "stop", true, true, false, true, true]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn breaking_a_loop_discards_the_rest_of_that_response_only() {
    check(
        r#"
        const response = new Response("x".repeat(9001)), copy = response.clone();
        const stream = response.body;
        let received = false;
        for await (const chunk of stream) {
            received = chunk[0] === 120;
            break;
        }
        const unlocked = !stream.locked, reader = stream.getReader();
        return [received, unlocked, response.bodyUsed, (await reader.read()).done,
            await response.text().catch(e => e.name), (await copy.text()).length];
        "#,
        json!([true, true, true, true, "TypeError", 9001]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn prevent_cancel_leaves_unread_data_available_after_return_or_break() {
    check(
        r#"
        const response = new Response("abc"), stream = response.body;
        const iterator = stream.values({preventCancel:true});
        const returned = await iterator.return(42);
        const log = [returned.done, returned.value, stream.locked, response.bodyUsed];
        const copy = response.clone(), bytes = [];
        for await (const chunk of copy.body.values({preventCancel:true})) {
            bytes.push(...chunk);
            break;
        }
        log.push(copy.body.locked);
        for await (const chunk of copy.body) bytes.push(...chunk);
        return [...log, bytes, await response.text()];
        "#,
        json!([true, 42, false, false, false, [97, 98, 99], "abc"]),
    )
    .await;
}
