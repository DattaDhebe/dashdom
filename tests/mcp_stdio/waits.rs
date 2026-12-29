//! Exercise opt-in pre-dispatch waits and exact result matching over stdio.
use super::keyboard::page;
use serde_json::json;

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn delayed_control_is_activated_once_and_only_the_settled_answer_matches() {
    let mut client = page(
        r#"<input aria-label="City" readonly><script>
        const field = document.querySelector('input'), log = document.querySelector('output');
        let clicks = 0;
        setTimeout(() => field.removeAttribute('readonly'), 80);
        field.oninput = () => setTimeout(() => {
          const button = document.createElement('button');
          button.textContent = 'Search';
          button.disabled = true;
          document.body.append(button);
          setTimeout(() => button.disabled = false, 50);
          button.onclick = () => {
            const answer = field.value + ' / ' + ++clicks;
            log.textContent = 'Loading ' + answer;
            setTimeout(() => log.textContent = answer, 50);
          };
        }, 50);
        </script>"#,
    )
    .await;
    client.call(
        "dashdom_fill",
        json!({"target":{"role":"textbox","name":"City"},"value":"Pune","wait_ms":2000}),
    );
    client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Search"},"wait_ms":2000}),
    );
    let result = client.call(
        "dashdom_wait",
        json!({"selector":"#log","text":" Pune  /\n1 ","exact":true,"idle_ms":25,"timeout_ms":2000}),
    );
    assert!(result["text"].as_str().unwrap().contains("Pune / 1"));
    assert!(!result["text"].as_str().unwrap().contains("Loading"));
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn named_wait_rejects_ambiguity_expired_revisions_and_references_before_dispatch() {
    let mut client = page(
        r#"<button>Pay</button><button disabled>Pay</button><button disabled>Save</button>
        <script>document.addEventListener('click', () => document.title = 'Clicked');</script>"#,
    )
    .await;
    let click = "dashdom_click";
    let save = json!({"role":"button","name":"Save"});
    let before = client.call("dashdom_snapshot", json!({}));
    let reference = &before["elements"][0]["reference"];
    let stale = before["revision"].as_u64().unwrap() + 1;
    for (args, error) in [
        (
            json!({"target":{"role":"button","name":"Pay"},"wait_ms":500}),
            "ambiguous",
        ),
        (
            json!({"target":save,"revision":stale,"wait_ms":500}),
            "revision",
        ),
        (
            json!({"element_ref":reference,"wait_ms":500}),
            "named target",
        ),
        (json!({"target":save,"wait_ms":30001}), "wait_ms"),
        (json!({"target":save,"wait_ms":0}), "wait_ms"),
        (json!({"target":save}), "disabled"),
        (json!({"target":save,"wait_ms":20}), "timed out"),
        (
            json!({"target":{"role":"button","name":"Other"},"wait_ms":20}),
            "timed out",
        ),
    ] {
        let message = client.error(click, args);
        assert!(message.contains(error), "{message}");
    }
    let after = client.call("dashdom_snapshot", json!({}));
    assert_eq!(before["revision"], after["revision"]);
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn exact_wait_rejects_partial_duplicated_and_transient_results() {
    let mut client = page(
        r#"<p>Ready now</p><b>Ready</b><b>Ready</b><i></i>
        <button>Start</button><script>
        const result = document.querySelector('output');
        document.querySelector('i').textContent = 'x'.repeat(4001);
        document.querySelector('button').onclick = () => {
          result.textContent = 'Ready';
          setTimeout(() => result.textContent = 'Expired', 20);
        };
        </script>"#,
    )
    .await;
    let wait = "dashdom_wait";
    // Existing substring waits still accept these two selectors.
    for selector in ["p", "b"] {
        client.call(wait, json!({"selector":selector,"text":"Ready"}));
        let error = client.error(
            wait,
            json!({"selector":selector,"text":"Ready","exact":true,"timeout_ms":20}),
        );
        assert!(error.contains("timed out"), "{error}");
    }
    for args in [
        json!({"selector":"p","exact":true}),
        json!({"selector":"p","text":"  ","exact":true}),
        json!({"text":"Ready","exact":true,"idle_ms":10}),
        json!({"selector":"i","text":"x".repeat(4001),"exact":true}),
    ] {
        assert!(client.error(wait, args).contains("exact"));
    }
    let error = client.error(
        wait,
        json!({"selector":"i","text":"x".repeat(4000),"exact":true,"timeout_ms":20}),
    );
    assert!(error.contains("timed out"), "{error}");
    client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Start"}}),
    );
    let error = client.error(
        wait,
        json!({"selector":"#log","text":"Ready","exact":true,"idle_ms":80,"timeout_ms":180}),
    );
    assert!(error.contains("timed out"), "{error}");
    client.finish();
}
