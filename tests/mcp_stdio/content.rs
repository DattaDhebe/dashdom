//! Read live documents through the public MCP interface after their servers exit.
use super::{keyboard::page, Client};
use serde_json::json;
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn markdown_shows_updated_train_results_outside_the_article() {
    let mut client = page(
        r#"<article><h1>Station guide</h1><p>Service information</p></article>
        <form onsubmit="return false">
          <input aria-label="Passenger" value="private passenger">
          <button type="button">Find train</button>
          <div role="status">Waiting</div>
          <div aria-live="polite"><span></span><i hidden>private draft</i></div>
          <output id="arrival"></output>
          <div hidden><output>private arrival</output></div>
        </form>
        <script>
        document.querySelector('button').onclick = () => {
            document.querySelector('[role=status]').textContent = 'Train K83 confirmed';
            document.querySelector('span').textContent = 'Platform 6';
            document.getElementById('arrival').textContent = 'Arrival 17:35';
        };
        </script>"#,
    )
    .await;
    let result = client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Find train"},"view":"markdown"}),
    );
    let md = result["markdown"].as_str().unwrap();
    for text in [
        "Station guide",
        "Train K83 confirmed",
        "Platform 6",
        "Arrival 17:35",
    ] {
        assert_eq!(md.matches(text).count(), 1, "{md}");
    }
    assert!(!md.contains("Waiting") && !md.contains("private"), "{md}");
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn markdown_keeps_record_text_and_authors_past_the_article_preview() {
    let mut client = page(
        r#"<article><script>
        for (let i = 1; i <= 10; i++) {
            const number = String(i).padStart(2, "0");
            document.write('<div class="record"><p>Observation ', number,
                '</p><small class="author">Writer ', number, '</small></div>');
        }
        </script>
        <div aria-hidden="true"><small class="author">private writer</small></div>
        <textarea aria-label="Notes">private notes</textarea>
        </article>"#,
    )
    .await;
    let authors = client.call(
        "dashdom_extract",
        json!({"selector":".record .author","text_only":true,"limit":10}),
    );
    assert_eq!(authors["texts"][0], "Writer 01");
    assert_eq!(authors["texts"][9], "Writer 10");
    let result = client.call(
        "dashdom_wait",
        json!({"selector":"article","text":"Writer 10","view":"markdown"}),
    );
    let md = result["markdown"].as_str().unwrap();
    for i in 1..=10 {
        for text in [format!("Observation {i:02}"), format!("Writer {i:02}")] {
            assert_eq!(md.matches(&text).count(), 1, "{md}");
        }
    }
    assert!(!md.contains("private"), "{md}");
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn read_articles_and_tables_in_one_live_revision() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let url = format!("{base}/timetable?token=private");
    let server = tokio::spawn(async move {
        let (socket, _) = listener.accept().await.unwrap();
        let mut reader = BufReader::new(socket);
        let mut headers = String::new();
        while !headers.ends_with("\r\n\r\n") {
            assert_ne!(reader.read_line(&mut headers).await.unwrap(), 0);
        }
        let page = r#"<!doctype html><html lang="ja"><title>Guide</title>
            <nav>private menu</nav><main><article>
            <h1>東京</h1><p>See <a href="/station">新宿</a></p>
            <p hidden>private text</p><h2>発車</h2><p id="notice">On time</p>
            <table hidden><tr><td>private</td></tr></table>
            <table><caption>列車</caption><thead><tr><th>行先</th><th>時刻</th></tr></thead>
            <tbody><tr><td>東京</td><td>09:15</td></tr>
            <tr><td>大阪</td><td id="time">11:05</td></tr></tbody></table>
            <table><tr><th>Line</th></tr><tr><td>中央線</td></tr></table>
            </article></main>
            <button onclick="document.querySelector('#notice').textContent='Delayed';document.querySelector('#time').textContent='11:20'">Refresh</button>
            </html>"#;
        let reply = format!("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\n\r\n{page}");
        reader
            .into_inner()
            .write_all(reply.as_bytes())
            .await
            .unwrap();
    });
    let mut client = Client::start(true);
    let page = client.call("dashdom_navigate", json!({"url":url,"view":"summary"}));
    server.await.unwrap();
    let revision = &page["revision"];
    let first = client.call("dashdom_article", json!({"limit":2}));
    assert_eq!(first["root"], "article");
    assert_eq!(first["revision"], *revision);
    assert_eq!(first["url"], page["url"]);
    assert_eq!(first["total"], 4);
    assert_eq!(first["next_offset"], 2);
    assert_eq!(first["blocks"][0]["tag"], "h1");
    assert_eq!(first["blocks"][0]["text"], "東京");
    assert_eq!(
        first["blocks"][1]["links"][0]["href"],
        format!("{base}/station")
    );
    assert!(!first.to_string().contains("private"));
    let more = json!({"offset":first["next_offset"],"revision":revision});
    let tail = client.call("dashdom_article", more.clone());
    assert_eq!(tail["blocks"][1]["text"], "On time");
    assert_eq!(tail["next_offset"], json!(null));

    let table = client.call("dashdom_table", json!({"limit":1}));
    assert_eq!(table["table_count"], 2);
    assert_eq!(table["caption"], "列車");
    assert_eq!(table["columns"], json!(["行先", "時刻"]));
    assert_eq!(table["rows"], json!([["東京", "09:15"]]));
    assert_eq!(table["truncated"], false);
    assert_eq!(table["total"], 2);
    assert_eq!(table["revision"], *revision);
    assert_eq!(table["next_offset"], 1);
    assert!(!table.to_string().contains("private"));
    let rows = json!({"index":0,"offset":table["next_offset"],"revision":revision});
    let last = client.call("dashdom_table", rows.clone());
    assert_eq!(last["rows"], json!([["大阪", "11:05"]]));
    assert_eq!(last["next_offset"], json!(null));
    let second = client.call("dashdom_table", json!({"index":1}));
    assert_eq!(second["rows"], json!([["中央線"]]));

    for tool in ["dashdom_article", "dashdom_table"] {
        for invalid in [
            json!({"session_id":"another"}),
            json!({"limit":0}),
            json!({"limit":21}),
            json!({"offset":1}),
            json!({"offset":42,"revision":revision}),
        ] {
            client.error(tool, invalid);
        }
    }
    client.error("dashdom_table", json!({"index":2}));
    client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Refresh"},"revision":revision}),
    );
    assert!(client.error("dashdom_article", more).contains("revision"));
    assert!(client.error("dashdom_table", rows).contains("revision"));
    let fresh = client.call("dashdom_article", json!({}));
    assert_eq!(fresh["blocks"][3]["text"], "Delayed");
    let fresh = client.call("dashdom_table", json!({"revision":fresh["revision"]}));
    assert_eq!(fresh["rows"][1][1], "11:20");
    client.finish();
}
