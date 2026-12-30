//! Exercise the UTF-8 codecs inside a real script through the public MCP interface.
use super::keyboard::page;
use serde_json::{json, Value};

async fn check(script: &str, expected: Value) {
    let mut client = page(&format!(
        r#"<script>
        const done = values => document.getElementById("log").textContent = JSON.stringify(values);
        const failure = fn => {{ try {{ fn(); return "none"; }} catch (e) {{ return e.name; }} }};
        const encoder = new TextEncoder(), decoder = new TextDecoder();
        {script}
        </script>"#
    ))
    .await;
    let log = client.call(
        "dashdom_extract",
        json!({"selector":"#log","text_only":true}),
    );
    client.finish();
    assert_eq!(log["texts"][0], expected.to_string());
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn encoding_scalar_boundaries_and_partial_destinations() {
    check(
        r#"
        const bytes = encoder.encode("Aé雪🦀\uD800");
        const target = new Uint8Array(6).fill(7);
        const first = encoder.encodeInto("A🦀B", target.subarray(1, 5));
        const before = [...target];
        const next = encoder.encodeInto("🦀B", target.subarray(2));
        done([encoder.encoding, encoder.encode().length, [...bytes], bytes.buffer.byteLength,
              decoder.decode(bytes.buffer), first, before, next, [...target]]);
        "#,
        json!([
            "utf-8", 0, [65,195,169,233,155,170,240,159,166,128,239,191,189], 13,
            "Aé雪🦀�", {"read":1,"written":1}, [7,65,7,7,7,7],
            {"read":2,"written":4}, [7,65,240,159,166,128]
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn encoding_split_bom_and_multibyte_scalar_across_views() {
    check(
        r#"
        const bom = [0xef, 0xbb, 0xbf], stream = {stream:true};
        const a = new Uint8Array([33, 0xef, 33]);
        const b = new Uint8Array([33, 0xbb, 0xbf, 0xf0, 0x9f, 33]);
        const c = new Uint8Array([33, 33, 0xa6, 0x80, 33, 33]);
        const keep = new TextDecoder(" \tUtF8\n", {ignoreBOM:true});
        const again = new Uint8Array([...bom, 65]);
        done([decoder.decode(a.subarray(1,2), stream),
              decoder.decode(new DataView(b.buffer,1,4), stream),
              decoder.decode(new Uint16Array(c.buffer,2,1), stream),
              decoder.decode(again), decoder.decode(again),
              decoder.decode(a.subarray(1,2), stream),
              decoder.decode(new Uint8Array([0xbb, 0xbf, ...bom])),
              keep.encoding, keep.fatal, keep.ignoreBOM, keep.decode(again)]);
        "#,
        json!([
            "",
            "",
            "🦀",
            "\u{feff}A",
            "A",
            "",
            "\u{feff}",
            "utf-8",
            false,
            true,
            "\u{feff}A"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn encoding_malformed_sequences_flush_fatal_and_reuse() {
    check(
        r#"
        const bytes = (...values) => new Uint8Array(values);
        const fatal = new TextDecoder("utf-8", {fatal:true}), stream = {stream:true};
        const split = bytes(0xf0,0x9f);
        done([decoder.decode(bytes(0xe1,0x80,65)), decoder.decode(bytes(0xc0,0xaf)),
              decoder.decode(bytes(0xed,0xa0,0x80)), decoder.decode(bytes(0xf4,0x90,0x80,0x80)),
              decoder.decode(split, stream), decoder.decode(), decoder.decode(),
              fatal.fatal, fatal.decode(split, stream), failure(() => fatal.decode()),
              failure(() => fatal.decode(bytes(255))), fatal.decode(bytes(0xef,0xbb,0xbf,66))]);
        "#,
        json!([
            "�A",
            "��",
            "���",
            "����",
            "",
            "�",
            "",
            true,
            "",
            "TypeError",
            "TypeError",
            "B"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn encoding_validates_types_receivers_and_per_call_limits() {
    check(
        r#"
        done([Object.prototype.toString.call(encoder), Object.prototype.toString.call(decoder),
              failure(() => new TextDecoder("unknown")), failure(() => decoder.decode([])),
              failure(() => encoder.encodeInto("x", new Uint8ClampedArray(1))),
              failure(() => encoder.encode.call({})), failure(() => decoder.decode.call({})),
              failure(() => encoder.encode("x".repeat(65537))),
              failure(() => encoder.encodeInto("x".repeat(65537), new Uint8Array(1))),
              failure(() => decoder.decode(new Uint8Array(196609)))]);
        "#,
        json!([
            "[object TextEncoder]",
            "[object TextDecoder]",
            "RangeError",
            "TypeError",
            "TypeError",
            "TypeError",
            "TypeError",
            "RangeError",
            "RangeError",
            "RangeError"
        ]),
    )
    .await;
}
