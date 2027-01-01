//! Document-local tasks, graph snapshots and transfers as observed over MCP.
use super::keyboard::page;
use serde_json::{json, Value};

async fn check(script: &str, expected: Value) {
    let mut client = page(&format!(
        r#"<script>
        const log = document.getElementById("log");
        function done(value) {{
            log.textContent = JSON.stringify(value);
            log.setAttribute("data-ready", "");
        }}
        function fails(operation) {{
            try {{ operation(); return "none"; }} catch (e) {{ return e.name; }}
        }}
        {script}
        </script>"#
    ))
    .await;
    client.call(
        "dashdom_wait",
        json!({"selector":"#log[data-ready]", "timeout_ms":5000}),
    );
    let result = client.call(
        "dashdom_extract",
        json!({"selector":"#log", "text_only":true}),
    );
    client.finish();
    assert_eq!(result["texts"][0], expected.to_string());
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn first_use_inside_a_promise_and_delivery_each_preserve_job_order() {
    check(
        r#"
        const order = [];
        Promise.resolve().then(() => {
            order.push("enter");
            const {port1:a, port2:b} = new MessageChannel();
            a.addEventListener("message", e => {
                order.push(e.data);
                queueMicrotask(() => order.push("micro"));
            });
            a.onmessage = () => order.push("stale");
            a.onmessage = function(e) {
                order.push(this === a && e.currentTarget === a);
                if (e.data === 2) done(order);
            };
            b.postMessage(1);
            b.postMessage(2);
            order.push("leave");
        });
        queueMicrotask(() => order.push("queued"));
        "#,
        json!(["enter", "leave", "queued", 1, true, "micro", 2, true]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn paused_and_closed_ports_do_not_disturb_other_channels() {
    check(
        r#"
        const a = new MessageChannel(), b = new MessageChannel(), c = new MessageChannel();
        const out = [];
        a.port1.addEventListener("message", e => out.push(e.data));
        a.port2.postMessage("paused");
        b.port1.onmessage = () => out.push("cancelled");
        b.port2.postMessage(1);
        b.port1.close();
        b.port1.close();
        c.port1.onmessage = e => {
            if (e.data === 1) {
                out.push("begin");
                a.port1.start();
                a.port1.start();
                a.port2.close();
                a.port2.postMessage("late");
                c.port2.postMessage(2);
            } else done(out);
        };
        c.port2.postMessage(1);
        "#,
        json!(["begin", "paused"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn port_transfer_moves_pending_messages_and_preserves_graph_identity() {
    check(
        r#"
        const bus = new MessageChannel(), route = new MessageChannel(), values = [];
        route.port1.onmessage = () => values.push("old");
        route.port2.postMessage("queued");
        bus.port1.onmessage = e => {
            const moved = e.ports[0];
            values.push(e instanceof MessageEvent, moved instanceof MessagePort,
                moved !== route.port1, e.ports.length, Object.isFrozen(e.ports),
                e.data.port === moved, e.data.same === moved, e.data.self === e.data,
                e.origin, e.source, e.lastEventId);
            moved.onmessage = msg => {
                values.push(msg.data);
                if (msg.data === "new") moved.postMessage("reply");
            };
        };
        route.port2.onmessage = e => done([values, e.data]);
        const info = {port:route.port1, same:route.port1};
        info.self = info;
        bus.port2.postMessage(info, {transfer:[route.port1]});
        route.port1.postMessage("from old");
        route.port2.postMessage("new");
        "#,
        json!([
            [true, true, true, 1, true, true, true, true, "", null, "", "queued", "new"],
            "reply"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn clone_keeps_shared_views_and_does_not_detach_on_validation_failure() {
    check(
        r#"
        const bytes = new Uint8Array([3, 12, 7, 99]);
        const obj = {view:new DataView(bytes.buffer, 1, 2), rest:bytes.subarray(2),
            map:new Map(), values:new Set(), array:[, undefined, -0, NaN, 5n]};
        obj.map.set(obj, obj.values);
        obj.values.add(obj);
        Object.defineProperty(obj, "__proto__", {value:"plain",enumerable:true});
        const transfer = [bytes.buffer];
        const errors = [
            fails(() => structuredClone({fn:()=>{}}, {transfer})),
            fails(() => structuredClone(bytes, {transfer:[bytes.buffer, bytes.buffer]})),
            bytes.byteLength
        ];
        const result = structuredClone(obj, {transfer});
        done([errors, bytes.byteLength, result.view.byteOffset, result.view.getUint8(0),
            result.rest[0], result.view.buffer === result.rest.buffer,
            result.map.get(result) === result.values, result.values.has(result),
            0 in result.array, 1 in result.array, Object.is(result.array[2],-0),
            Number.isNaN(result.array[3]), result.array[4] === 5n,
            Object.getPrototypeOf(result) === Object.prototype, result.__proto__]);
        "#,
        json!([
            ["DataCloneError", "DataCloneError", 4],
            0,
            1,
            12,
            7,
            true,
            true,
            true,
            false,
            true,
            true,
            true,
            true,
            true,
            "plain"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn invalid_messages_and_resource_limits_leave_ports_usable() {
    check(
        r#"
        const {port1:a,port2:b} = new MessageChannel();
        const c = new MessageChannel(), buffer = new ArrayBuffer(9);
        for (let i=0; i<128; ++i) c.port1.postMessage(i);
        const results = [
            fails(() => new MessagePort()), fails(() => a.postMessage()),
            fails(() => a.postMessage(b)), fails(() => a.postMessage(1, [a])),
            fails(() => a.postMessage(1, [b,b])), fails(() => a.postMessage(document)),
            fails(() => a.postMessage(new Uint8Array(65537))),
            fails(() => a.postMessage(" ".repeat(16385))),
            fails(() => a.postMessage(new Array(513))),
            fails(() => c.port1.postMessage("full", [buffer])),
            buffer.byteLength
        ];
        b.addEventListener("message", e => done([...results, e.data === undefined]));
        b.onmessage = null;
        a.postMessage(undefined);
        "#,
        json!([
            "TypeError",
            "TypeError",
            "DataCloneError",
            "DataCloneError",
            "DataCloneError",
            "DataCloneError",
            "QuotaExceededError",
            "QuotaExceededError",
            "QuotaExceededError",
            "QuotaExceededError",
            9,
            true
        ]),
    )
    .await;
}
