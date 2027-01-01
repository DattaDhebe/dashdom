//! Exercise page timers and frame batches through the public MCP interface.
use super::keyboard::page;
use serde_json::{json, Value};

async fn check(script: &str, expected: Value) {
    let mut client = page(&format!(
        r#"<script>
        const log = document.getElementById("log");
        const done = value => {{
            log.textContent = JSON.stringify(value);
            log.setAttribute("data-ready", "");
        }};
        {script}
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
async fn interval_keeps_its_arguments_and_original_handle_until_stopped() {
    check(
        r#"
        const seen = [], state = {count:0};
        const id = setInterval(function (label, item) {
            "use strict";
            seen.push([this === window, item === state, label, ++item.count]);
            if (item.count === 3) {
                clearInterval(id);
                clearInterval(id);
                setTimeout(function (value) {
                    "use strict";
                    done([Number.isInteger(id) && id > 0, seen, this === window, value === state]);
                }, 25, state);
            }
        }, 0, "tick", state);
        "#,
        json!([
            true,
            [
                [true, true, "tick", 1],
                [true, true, "tick", 2],
                [true, true, "tick", 3]
            ],
            true,
            true
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn shared_timer_handles_support_cross_cancellation_in_a_microtask() {
    check(
        r#"
        const seen = [];
        const timeout = setTimeout(() => seen.push("unexpected timeout"), 0);
        const interval = setInterval(() => seen.push("unexpected interval"), 0);
        const running = setInterval(() => {
            seen.push("tick");
            Promise.resolve().then(() => {
                clearTimeout(running);
                seen.push("cancelled");
                setTimeout(() => done(seen), 25);
            });
        }, 0);
        seen.push(new Set([timeout, interval, running]).size);
        clearInterval(timeout);
        clearTimeout(interval);
        "#,
        json!([3, "tick", "cancelled"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn cancelled_intervals_release_pending_slots_across_turns() {
    check(
        r#"
        // More than one pending queue's worth of registrations in total,
        // with only a small batch alive at any one time.
        let rounds = 0, unexpected = 0;
        function batch() {
            const ids = Array.from({length:16}, () => setInterval(() => ++unexpected, 60000));
            Promise.resolve().then(() => {
                for (const id of ids) clearInterval(id);
                if (++rounds < 10) setTimeout(batch, 0);
                else setTimeout(() => done([rounds, unexpected]), 0);
            });
        }
        batch();
        "#,
        json!([10, 0]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn frames_share_a_timestamp_and_defer_new_requests_to_the_next_batch() {
    check(
        r#"
        const seen = [], origin = performance.timeOrigin, start = performance.now();
        const discarded = requestAnimationFrame(() => seen.push("cancelled before frame"));
        cancelAnimationFrame(discarded);
        let first, firstNow;
        requestAnimationFrame(function (time) {
            first = time;
            firstNow = performance.now();
            seen.push(["first", this === window, Number.isFinite(time) && time >= 0]);
            cancelAnimationFrame(later);
            requestAnimationFrame(next => {
                const now = performance.now();
                seen.push(["next", next > first, now >= next, performance.timeOrigin === origin,
                    Number.isFinite(now) && start <= firstNow && firstNow < now]);
                done(seen);
            });
        });
        const later = requestAnimationFrame(() => seen.push("cancelled during frame"));
        requestAnimationFrame(time => {
            seen.push(["second", time === first, performance.now() >= time]);
        });
        seen.push(["scheduled", Number.isInteger(later), Number.isFinite(origin) && origin > 0,
            Number.isFinite(start) && start >= 0]);
        "#,
        json!([
            ["scheduled", true, true, true],
            ["first", true, true],
            ["second", true, true],
            ["next", true, true, true, true]
        ]),
    )
    .await;
}
