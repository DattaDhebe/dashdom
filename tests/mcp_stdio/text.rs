//! Read and search the live tab through the public stdio protocol.

use super::{control, Client, Site, JAPANESE};
use serde_json::json;
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn page_and_search_live_text_beyond_the_snapshot() {
    let site = Site::start(JAPANESE).await;
    let mut client = Client::start(true);
    let url = site.url("/inline");
    let page = client.call(
        "dashdom_navigate",
        json!({"session_id":"article","url":url}),
    );
    // The form mirrors input into <output> without navigation. Its surrounding
    // controls contribute "Go" and "Cancel" to the normalized body.
    let prefix = format!("{} العربية ABC 東京", "🚆駅".repeat(2100));
    let value = format!("{prefix} A.+\t  東京 मराठी A.+ 東京");
    let body = format!("Go {prefix} A.+ 東京 मराठी A.+ 東京 Cancel");
    let total = body.chars().count();
    let updated = client.call(
        "dashdom_fill",
        json!({"session_id":"article","element_ref":control(&page,"input"),"value":value}),
    );
    let revision = &updated["revision"];
    assert_ne!(revision, &page["revision"]);
    assert!(!updated["text"].as_str().unwrap().contains("東京"));

    let first = client.call("dashdom_text", json!({"session_id":"article"}));
    assert_eq!(
        first,
        json!({"url":url,"revision":revision,"offset":0,"total":total,
            "text":body.chars().take(4000).collect::<String>(),
            "next_offset":4000,"match_offset":null})
    );
    let rest = client.call(
        "dashdom_text",
        json!({"session_id":"article","offset":first["next_offset"],"revision":revision}),
    );
    assert_eq!(
        rest,
        json!({"url":url,"revision":revision,"offset":4000,"total":total,
            "text":body.chars().skip(4000).collect::<String>(),
            "next_offset":null,"match_offset":null})
    );

    // A regex search would also match ABC. Count Unicode scalars, including
    // combining marks, independently of byte offsets and UTF-16 code units.
    let query = "A.+ 東京";
    let start = format!("Go {prefix} ").chars().count();
    let second = start + "A.+ 東京 मराठी ".chars().count();
    let hit = client.call(
        "dashdom_text",
        json!({"session_id":"article","query":"  A.+\n 東京  ","limit":18}),
    );
    assert_eq!(hit["match_offset"], start);
    assert_eq!(hit["next_offset"], second);
    assert_eq!(hit["revision"], *revision);
    assert_eq!(hit["total"], total);
    let offset = hit["offset"].as_u64().unwrap() as usize;
    let context = hit["text"].as_str().unwrap();
    let length = context.chars().count();
    assert!((query.chars().count() + 1..=18).contains(&length));
    assert!(offset <= start && offset + length >= start + query.chars().count());
    assert_eq!(
        context,
        body.chars().skip(offset).take(length).collect::<String>()
    );
    let last = client.call(
        "dashdom_text",
        json!({"session_id":"article","query":query,"offset":hit["next_offset"],
            "revision":revision,"limit":query.chars().count()}),
    );
    assert_eq!(
        last,
        json!({"url":url,"revision":revision,"text":query,"offset":second,
            "total":total,"match_offset":second,"next_offset":null})
    );
    let missing = client.call(
        "dashdom_text",
        json!({"session_id":"article","query":"a.+ 東京"}),
    );
    assert_eq!(
        missing,
        json!({"url":url,"revision":revision,"text":"","offset":total,
            "total":total,"match_offset":null,"next_offset":null})
    );
    for args in [
        json!({"session_id":"article","offset":1}),
        json!({"session_id":"article","query":query,"offset":second}),
        json!({"session_id":"article","offset":1,"revision":page["revision"]}),
        json!({"session_id":"article","query":query,"revision":page["revision"]}),
    ] {
        assert!(client.error("dashdom_text", args).contains("revision"));
    }
    client.error("dashdom_text", json!({})); // The default tab has no page.
    client.finish();
    assert_eq!(site.requests(), ["GET /inline"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn text_omits_private_values_and_enforces_query_bounds() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!(
        "http://{}/?token=private-url",
        listener.local_addr().unwrap()
    );
    let server = tokio::spawn(async move {
        let (socket, _) = listener.accept().await.unwrap();
        let mut reader = BufReader::new(socket);
        let mut headers = String::new();
        while !headers.ends_with("\r\n\r\n") {
            assert_ne!(reader.read_line(&mut headers).await.unwrap(), 0);
        }
        reader
            .into_inner()
            .write_all(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n\
              <title>private-title</title><body>aaaaaa\
              <script>/* private-script */</script><div hidden><b>private-hidden</b></div>\
              <input value='private-input'><textarea>private-draft</textarea> end",
            )
            .await
            .unwrap();
    });
    let mut client = Client::start(true);
    let page = client.call("dashdom_navigate", json!({"url":url,"view":"summary"}));
    server.await.unwrap();
    let result = client.call("dashdom_text", json!({}));
    assert_eq!(result["url"], page["url"]);
    assert!(!result.to_string().contains("private"));
    assert_eq!(result["text"], "aaaaaa end");
    assert_eq!(result["total"], 10);
    let end = client.call(
        "dashdom_text",
        json!({"offset":10,"revision":result["revision"]}),
    );
    assert_eq!(end["text"], "");
    assert_eq!(end["offset"], 10);
    assert_eq!(end["next_offset"], json!(null));
    let hidden = client.call("dashdom_text", json!({"query":"private"}));
    assert_eq!(hidden["text"], "");
    assert_eq!(hidden["offset"], 10);
    let hit = client.call("dashdom_text", json!({"query":"aaa","limit":3}));
    assert_eq!(hit["match_offset"], 0);
    assert_eq!(hit["next_offset"], 3);
    client.call(
        "dashdom_text",
        json!({"query":"🚆".repeat(256),"limit":256}),
    );
    for args in [
        json!({"query":"🚆".repeat(257)}),
        json!({"query":" \t\n"}),
        json!({"query":"🚆駅","limit":1}),
        json!({"limit":0}),
        json!({"limit":4001}),
        json!({"offset":-1}),
        json!({"offset":11,"revision":result["revision"]}),
        json!({"offset":11,"revision":result["revision"],"query":"aaa"}),
    ] {
        client.error("dashdom_text", args);
    }
    assert_eq!(client.call("dashdom_text", json!({})), result);
    client.finish();
}
