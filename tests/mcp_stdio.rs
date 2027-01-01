//! Exercise the executable as an external client. No Dashdom or MCP SDK imports.
#[path = "mcp_stdio/auxiliary_documents.rs"]
mod auxiliary_documents;
#[path = "mcp_stdio/blob.rs"]
mod blob;
#[path = "mcp_stdio/blob_fetch.rs"]
mod blob_fetch;
#[path = "mcp_stdio/channels.rs"]
mod channels;
#[path = "mcp_stdio/content.rs"]
mod content;
#[path = "mcp_stdio/cors.rs"]
mod cors;
#[path = "mcp_stdio/custom_elements.rs"]
mod custom_elements;
#[path = "mcp_stdio/date_time.rs"]
mod date_time;
#[path = "mcp_stdio/dialog.rs"]
mod dialog;
#[path = "mcp_stdio/dom_traversal.rs"]
mod dom_traversal;
#[path = "mcp_stdio/dynamic_scripts.rs"]
mod dynamic_scripts;
#[path = "mcp_stdio/encoding.rs"]
mod encoding;
mod fixtures;
#[path = "mcp_stdio/forms.rs"]
mod forms;
#[path = "mcp_stdio/history.rs"]
mod history;
#[path = "mcp_stdio/indexed.rs"]
mod indexed;
#[path = "mcp_stdio/inline_frames.rs"]
mod inline_frames;
#[path = "mcp_stdio/keyboard.rs"]
mod keyboard;
#[path = "mcp_stdio/lifecycle.rs"]
mod lifecycle;
#[path = "mcp_stdio/maps.rs"]
mod maps;
#[path = "mcp_stdio/media_policy.rs"]
mod media_policy;
#[path = "mcp_stdio/modules.rs"]
mod modules;
#[path = "mcp_stdio/multilingual.rs"]
mod multilingual;
#[path = "mcp_stdio/mutation_observers.rs"]
mod mutation_observers;
#[path = "mcp_stdio/node_position.rs"]
mod node_position;
#[path = "mcp_stdio/response_headers.rs"]
mod response_headers;
#[path = "mcp_stdio/scheduled_callbacks.rs"]
mod scheduled_callbacks;
#[path = "mcp_stdio/select.rs"]
mod select;
#[path = "mcp_stdio/selection.rs"]
mod selection;
#[path = "mcp_stdio/shadow.rs"]
mod shadow;
#[path = "mcp_stdio/storage_api.rs"]
mod storage_api;
#[path = "mcp_stdio/text.rs"]
mod text;
#[path = "mcp_stdio/waits.rs"]
mod waits;
#[path = "mcp_stdio/workflow.rs"]
mod workflow;

use std::{
    env,
    io::{BufRead, BufReader, Read, Write},
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::mpsc::{self, Receiver, RecvTimeoutError},
    thread,
    time::{Duration, Instant},
};

use fixtures::{Catalog, Site, JAPANESE, MARATHI};
use serde_json::{json, Value};

const DEADLINE: Duration = Duration::from_secs(10);

struct Client {
    process: Child,
    lines: Receiver<String>,
    reader: Option<thread::JoinHandle<()>>,
    id: u64,
}

impl Client {
    fn start(allow_private: bool) -> Self {
        Self::start_with_args(allow_private, &[])
    }

    fn start_with_args(allow_private: bool, args: &[&str]) -> Self {
        let mut command = match env::var_os("DASHDOM_TEST_BIN") {
            Some(path) => {
                // Exercise a clean installation without Rust's library search paths.
                let path = PathBuf::from(path).canonicalize().unwrap();
                let mut command = Command::new(&path);
                command.current_dir(path.parent().unwrap());
                for key in ["PATH", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"] {
                    command.env_remove(key);
                }
                command
            }
            None => Command::new(env!("CARGO_BIN_EXE_dashdom")),
        };
        if allow_private {
            command.arg("--allow-private-network");
        }
        let mut process = command
            .args(args)
            .arg("mcp")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .expect("start dashdom mcp");
        let mut stdout = BufReader::new(process.stdout.take().unwrap());
        let (tx, lines) = mpsc::sync_channel(1);
        let reader = thread::spawn(move || loop {
            let mut line = String::new();
            if stdout.by_ref().take(1 << 20).read_line(&mut line).unwrap() == 0
                || tx.send(line).is_err()
            {
                break;
            }
        });
        let mut client = Self {
            process,
            lines,
            reader: Some(reader),
            id: 0,
        };
        let init = client.request(
            "initialize",
            json!({
                "protocolVersion":"2025-11-25",
                "capabilities": {},
                "clientInfo": {"name":"dashdom-acceptance","version":"1"}
            }),
        );
        assert_eq!(init["result"]["protocolVersion"], "2025-11-25", "{init}");
        assert!(
            init["result"]["capabilities"]["tools"].is_object(),
            "{init}"
        );
        client.send(json!({"jsonrpc":"2.0","method":"notifications/initialized"}));
        client
    }

    fn send(&mut self, message: Value) {
        let stdin = self.process.stdin.as_mut().unwrap();
        writeln!(stdin, "{message}").unwrap();
        stdin.flush().unwrap();
    }

    fn begin_request(&mut self, method: &str, params: Value) -> u64 {
        self.id += 1;
        self.send(json!({"jsonrpc":"2.0","id":self.id,"method":method,"params":params}));
        self.id
    }

    fn receive(&self, deadline: Instant) -> Value {
        let line = self
            .lines
            .recv_timeout(deadline.saturating_duration_since(Instant::now()))
            .unwrap_or_else(|err| {
                panic!("waiting for MCP response after request {}: {err}", self.id)
            });
        assert!(line.ends_with('\n'), "incomplete or oversized message");
        let response: Value = serde_json::from_str(&line)
            .unwrap_or_else(|err| panic!("stray stdout: {line:?} ({err})"));
        assert_eq!(response["jsonrpc"], "2.0");
        assert_ne!(
            response["result"].is_object(),
            response["error"].is_object()
        );
        response
    }

    fn request(&mut self, method: &str, params: Value) -> Value {
        let id = self.begin_request(method, params);
        let response = self.receive(Instant::now() + DEADLINE);
        assert_eq!(response["id"], id, "{method}: {response}");
        response
    }

    fn call(&mut self, name: &str, arguments: Value) -> Value {
        self.call_before(name, arguments, Instant::now() + DEADLINE)
    }

    fn begin_call(&mut self, name: &str, arguments: Value) -> u64 {
        self.begin_request("tools/call", json!({"name":name,"arguments":arguments}))
    }

    fn call_before(&mut self, name: &str, arguments: Value, deadline: Instant) -> Value {
        let id = self.begin_call(name, arguments);
        let reply = self.receive(deadline);
        assert_eq!(reply["id"], id, "{name}: {reply}");
        let result = &reply["result"];
        assert_ne!(result["isError"], true, "{name}: {reply}");
        let data = &result["structuredContent"];
        assert!(data.is_object(), "{name}: {reply}");
        assert_eq!(result["content"][0]["type"], "text");
        let text: Value =
            serde_json::from_str(result["content"][0]["text"].as_str().unwrap()).unwrap();
        assert_eq!(
            &text, data,
            "{name}: inconsistent text and structured output"
        );
        data.clone()
    }

    fn error(&mut self, name: &str, arguments: Value) -> String {
        let reply = self.request("tools/call", json!({"name":name,"arguments":arguments}));
        let message = if reply["error"].is_object() {
            assert!(reply["error"]["code"].is_number());
            &reply["error"]["message"]
        } else {
            assert_eq!(reply["result"]["isError"], true, "{name}: {reply}");
            &reply["result"]["content"][0]["text"]
        };
        let message = message.as_str().unwrap();
        assert!(!message.is_empty());
        message.to_lowercase()
    }

    fn finish(mut self) {
        drop(self.process.stdin.take());
        let start = Instant::now();
        loop {
            if let Some(status) = self.process.try_wait().unwrap() {
                assert!(status.success(), "{status}");
                break;
            }
            assert!(start.elapsed() < DEADLINE, "MCP did not exit on EOF");
            thread::sleep(Duration::from_millis(10));
        }
        assert_eq!(
            self.lines.recv_timeout(DEADLINE),
            Err(RecvTimeoutError::Disconnected),
            "extra stdout or an inherited pipe left open"
        );
        self.reader.take().unwrap().join().unwrap();
    }
}

impl Drop for Client {
    fn drop(&mut self) {
        // Reap the process even when an assertion panics or an RPC times out.
        if matches!(self.process.try_wait(), Ok(None)) {
            let _ = self.process.kill();
            let _ = self.process.wait();
        }
    }
}

fn control(page: &Value, tag: &str) -> String {
    page["elements"]
        .as_array()
        .unwrap()
        .iter()
        .find(|e| e["tag"] == tag)
        .unwrap_or_else(|| panic!("no {tag} in {page}"))["reference"]
        .as_str()
        .unwrap()
        .to_owned()
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn compact_views_preserve_the_live_page_and_default_contract() {
    let site = Site::start(JAPANESE).await;
    let mut client = Client::start(true);
    let url = site.url("/search");
    let refs = client.call("dashdom_navigate", json!({"url":url,"view":"refs"}));
    let full = client.call("dashdom_snapshot", json!({}));
    let field = control(&refs, "input");
    assert_eq!(field, control(&full, "input"));
    assert_eq!(refs["revision"], full["revision"]);
    assert_eq!(refs["url"], url);
    assert!(refs.get("text").is_none());
    assert_eq!(full["text"], "Find");
    let receipt = client.call(
        "dashdom_fill",
        json!({"element_ref":field,"value":"café & 東京","view":"summary","revision":full["revision"]}),
    );
    assert_ne!(receipt["revision"], full["revision"]);
    assert_eq!(receipt, json!({"url":url,"revision":receipt["revision"]}));
    assert!(client
        .error(
            "dashdom_click",
            json!({"element_ref":control(&refs,"button"),"revision":full["revision"]})
        )
        .contains("revision"));
    assert!(client
        .error("dashdom_controls", json!({"offset":1}))
        .contains("revision"));
    client.error(
        "dashdom_click",
        json!({"element_ref":control(&refs,"button"),"view":"unsupported"}),
    );
    assert_eq!(site.requests(), ["GET /search"]);
    let result = client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Find"},"revision":receipt["revision"],"view":"text"}),
    );
    assert!(result.get("elements").is_none());
    assert_eq!(result["text"], "Search complete");
    let texts = client.call("dashdom_extract", json!({"selector":"h1","text_only":true}));
    let complete = client.call("dashdom_extract", json!({"selector":"h1"}));
    assert_eq!(
        texts,
        json!({"url":result["url"],"texts":["Search complete"]})
    );
    assert_eq!(texts["texts"][0], complete["elements"][0]["text"]);
    assert_eq!(
        site.requests(),
        [
            "GET /search",
            "GET /results?q=caf%C3%A9+%26+%E6%9D%B1%E4%BA%AC"
        ]
    );
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn locale_controls_both_the_request_and_dom_and_static_mode_skips_scripts() {
    let site = Site::start(JAPANESE).await;
    let mut client = Client::start(true);
    let page = client.call(
        "dashdom_navigate",
        json!({"url":site.url("/locale"),"language":"ar-EG"}),
    );
    assert_eq!(page["dir"], "rtl");
    assert_eq!(page["text"], "1 2 العربية English 日本語");
    let page = client.call(
        "dashdom_navigate",
        json!({"url":site.url("/static"),"javascript":false}),
    );
    assert_eq!(page["text"], "Original");
    client.error(
        "dashdom_navigate",
        json!({"url":site.url("/locale"),"language":"en\r\nX-Bad: yes"}),
    );
    assert_eq!(site.requests(), ["GET /locale", "GET /static"]);
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn semantic_actions_reject_invalid_targets_without_side_effects() {
    const ROUTE: &str = "/controls?token=private-url";
    let site = Site::start(JAPANESE).await;
    let mut client = Client::start(true);
    let mut original = None;
    for (session, reopen) in [("first", false), ("second", false), ("first", true)] {
        let args = json!({"session_id":session});
        if reopen {
            assert_eq!(
                client.call("dashdom_close_session", args.clone())["closed"],
                true
            );
        }
        let page = client.call(
            "dashdom_navigate",
            json!({"session_id":session, "url":site.url(ROUTE)}),
        );
        let reply = client.request(
            "tools/call",
            json!({"name":"dashdom_controls", "arguments":args}),
        );
        let result = &reply["result"]["structuredContent"];
        let controls = result["controls"].as_array().unwrap();
        // Inspect both the structured response and the companion MCP text.
        for output in [page.to_string(), reply.to_string()] {
            for value in ["private-url", "private-password", "private-field"] {
                assert!(!output.contains(value), "sensitive value in tool result");
            }
        }
        assert_eq!(result["total"], 5);
        let buttons: Vec<_> = controls.iter().filter(|e| e["role"] == "button").collect();
        assert_eq!(buttons.len(), 2);
        assert_eq!(buttons[0]["name"], "Submit");
        assert_eq!(buttons[1]["name"], "Locked");
        assert_eq!(buttons[1]["disabled"], true);
        for args in [
            json!({"session_id":session, "element_ref":buttons[1]["reference"]}),
            json!({"session_id":session, "target":{"role":"button","name":"Locked"}}),
        ] {
            assert!(client.error("dashdom_click", args).contains("disabled"));
        }
        // The legacy snapshot can include hidden controls. Their old IDs must
        // not bypass the same state checks applied during name resolution.
        for hidden in page["elements"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|el| el["tag"] == "button")
            .skip(1)
            .take(2)
        {
            assert!(client
                .error(
                    "dashdom_click",
                    json!({"session_id":session, "element_ref":hidden["reference"]})
                )
                .contains("hidden"));
        }
        let reference = buttons[0]["reference"].as_str().unwrap();
        // Exercise the same DOM position in another session and in a reopened session.
        if let Some(old) = &original {
            assert_ne!(old, reference);
            let error = client.error(
                "dashdom_click",
                json!({"session_id":session,"element_ref":old}),
            );
            assert!(error.contains("stale"), "{error}");
        } else {
            original = Some(reference.to_owned());
        }
        client.error(
            "dashdom_click",
            json!({"session_id":session, "element_ref":reference,
                   "target":{"role":"button","name":"Submit"}}),
        );
        for name in ["Hidden", "Concealed", "Absent"] {
            let error = client.error(
                "dashdom_click",
                json!({"session_id":session, "target":{"role":"button","name":name}}),
            );
            assert!(error.contains("no matching control"), "{error}");
        }
        let error = client.error(
            "dashdom_fill",
            json!({"session_id":session,"target":{"role":"textbox","name":"Account"},"value":"changed"}),
        );
        assert!(error.contains("read-only"), "{error}");
        assert_eq!(client.call("dashdom_snapshot", args), page);
    }
    for session in ["first", "second"] {
        let closed = client.call("dashdom_close_session", json!({"session_id":session}));
        assert_eq!(closed["closed"], true);
    }
    client.finish();
    assert_eq!(site.requests(), vec![format!("GET {ROUTE}"); 3]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn releases_via_stdio() {
    let mut client = Client::start(true);
    let list = client.request("tools/list", json!({}));
    let tools = list["result"]["tools"].as_array().unwrap();
    for name in [
        "navigate",
        "snapshot",
        "text",
        "article",
        "table",
        "controls",
        "fill",
        "select",
        "press",
        "click",
        "wait",
        "extract",
        "changes",
        "history",
        "close_session",
    ] {
        let tool = tools
            .iter()
            .find(|t| t["name"] == format!("dashdom_{name}"))
            .unwrap_or_else(|| panic!("missing tool dashdom_{name}"));
        assert_eq!(tool["inputSchema"]["type"], "object");
        assert!(tool["inputSchema"]["properties"]["session_id"].is_object());
    }

    // Hand-checked data for each catalog, independent of page scripts and engine code.
    let withdrawn = Catalog {
        supported: &[7, 8, 13],
        ..JAPANESE
    };
    for (catalog, order, expected) in [
        (JAPANESE, "builds,support", &[7_u16, 8, 10][..]),
        (MARATHI, "support,builds", &[32, 33][..]),
        (withdrawn, "builds,support", &[7, 8][..]),
    ] {
        let site = Site::start(catalog).await;
        let page = client.call("dashdom_navigate", json!({"url": site.url("/")}));
        assert_eq!(page["title"], catalog.title);
        assert_eq!(page["lang"], catalog.lang);
        assert_eq!(page["url"], site.url("/"));
        let text = page["text"].as_str().unwrap();
        assert!(text.contains(catalog.submit));
        assert!(
            !text.contains("XMLHttpRequest"),
            "script source in snapshot"
        );
        let button = control(&page, "button");
        let revision = page["revision"].as_u64().unwrap();
        client.call(
            "dashdom_fill",
            json!({"element_ref":control(&page, "select"),"value":"linux"}),
        );
        client.call("dashdom_click", json!({"element_ref":button}));
        client.call(
            "dashdom_wait",
            json!({"selector":"#results a","timeout_ms":3000}),
        );
        let changes = client.call("dashdom_changes", json!({"since":revision}));
        assert!(
            changes["revision"].as_u64().unwrap() > revision,
            "{changes}"
        );
        let current = client.call("dashdom_snapshot", json!({}));
        assert_eq!(control(&current, "button"), button);
        let observed = client.call("dashdom_extract", json!({"selector":"#order"}));
        assert_eq!(observed["elements"][0]["text"], order);
        let result = client.call(
            "dashdom_extract",
            json!({
                "selector":"#results a[data-channel=stable][data-supported=true]"
            }),
        );
        assert_eq!(result["url"], page["url"]);
        let mut matches: Vec<_> = result["elements"]
            .as_array()
            .unwrap()
            .iter()
            .map(|link| {
                let build = link["text"].as_str().unwrap().parse::<u16>().unwrap();
                assert_eq!(link["href"], site.url(&format!("/build/{build}")));
                (build, link["reference"].as_str().unwrap())
            })
            .collect();
        matches.sort_unstable();
        assert_eq!(
            matches.iter().map(|(id, _)| *id).collect::<Vec<_>>(),
            expected
        );
        let (latest, link) = matches.last().unwrap();
        let detail = client.call("dashdom_click", json!({"element_ref":link}));
        assert_eq!(detail["url"], site.url(&format!("/build/{latest}")));
        assert_eq!(detail["text"], format!("Build {latest}"));
        assert_ne!(control(&detail, "button"), button);
        let error = client.error("dashdom_click", json!({"element_ref":button}));
        assert!(error.contains("stale"), "{error}");
        let closed = client.call("dashdom_close_session", json!({}));
        assert_eq!(closed["closed"], true);

        // Include every request, so retries, duplicate submissions and fallback
        // form navigation cannot pass by returning the right final text.
        let mut requests = site.requests();
        requests.sort();
        assert_eq!(
            requests,
            [
                "GET /".to_string(),
                format!("GET /build/{latest}"),
                "GET /supported?os=linux".to_string(),
                "POST /submit?os=linux".to_string()
            ]
        );
    }
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn cookies_and_storage_have_separate_lifetimes_and_scopes() {
    let site = Site::start(JAPANESE).await;
    let other_port = Site::start(MARATHI).await;
    let mut client = Client::start(true);
    client.call(
        "dashdom_navigate",
        json!({"url": site.url("/set"), "session_id":"a"}),
    );
    for (server, session, expected) in [
        (&site, "b", "absent|null|null"),
        // Cookie scope ignores ports. Web storage is origin-specific.
        (&other_port, "a", "member|null|null"),
        (&site, "a", "member|local|session"),
    ] {
        let page = client.call(
            "dashdom_navigate",
            json!({"url":server.url("/probe"), "session_id":session}),
        );
        assert_eq!(page["text"], expected);
    }
    client.call("dashdom_close_session", json!({"session_id":"a"}));
    let page = client.call(
        "dashdom_navigate",
        json!({"url":site.url("/probe"), "session_id":"a"}),
    );
    assert_eq!(page["text"], "absent|null|null");
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn another_tab_runs_input_handlers_during_a_runaway_script() {
    let site = Site::start(JAPANESE).await;
    let mut client = Client::start(true);
    let page = client.call("dashdom_navigate", json!({"url":site.url("/inline")}));
    let ready = client.call(
        "dashdom_fill",
        json!({"element_ref":control(&page, "input"),"value":"ready"}),
    );
    let input = control(&ready, "input");
    client.call(
        "dashdom_navigate",
        json!({"url":site.url("/arm-spin"),"session_id":"busy"}),
    );
    let busy = client.begin_call(
        "dashdom_wait",
        json!({"session_id":"busy","selector":"#never","timeout_ms":30000}),
    );
    // Both VMs have started. Keep the busy tab's fetch pending until its
    // observer is outstanding, then release the callback that spins forever.
    let snapshot = client.call("dashdom_snapshot", json!({}));
    assert!(snapshot["text"].as_str().unwrap().contains("ready"));
    site.release_spin().await;
    // The server can observe the response write, but not the first loop
    // instruction. Give the callback a turn and reject any premature reply.
    assert_eq!(
        client.lines.recv_timeout(Duration::from_millis(30)),
        Err(RecvTimeoutError::Timeout)
    );
    let deadline = Instant::now() + Duration::from_secs(3);
    // call_before checks the response ID. A healthy tab that only makes
    // progress after the interrupted tab returns its error fails this check.
    let filled = client.call_before(
        "dashdom_fill",
        json!({"element_ref":input,"value":"responsive"}),
        deadline,
    );
    assert!(filled["text"].as_str().unwrap().contains("responsive"));
    let failure = client.receive(deadline);
    assert_eq!(failure["id"], busy, "{failure}");
    assert_eq!(failure["result"]["isError"], true, "{failure}");
    let message = failure["result"]["content"][0]["text"]
        .as_str()
        .unwrap()
        .to_lowercase();
    assert!(
        message.contains("script") && message.contains("timed out"),
        "{failure}"
    );
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn cancellation_and_session_close_release_pending_waits() {
    const LIMIT: Duration = Duration::from_secs(3);
    let site = Site::start(JAPANESE).await;
    let mut client = Client::start(true);
    client.call("dashdom_navigate", json!({"url":site.url("/build/42")}));

    let start_wait = |client: &mut Client| {
        let id = client.begin_call(
            "dashdom_wait",
            json!({"selector":"#never","timeout_ms":30000}),
        );
        // Check both that this wait remains outstanding and that an unrelated
        // context can still navigate while the default context is occupied.
        let other = client.call_before(
            "dashdom_navigate",
            json!({"url":site.url("/build/7"), "session_id":"other"}),
            Instant::now() + LIMIT,
        );
        assert_eq!(other["text"], "Build 7");
        assert_eq!(
            client.lines.recv_timeout(Duration::from_millis(30)),
            Err(RecvTimeoutError::Timeout)
        );
        id
    };

    let wait_id = start_wait(&mut client);
    let deadline = Instant::now() + LIMIT;
    client.send(json!({
        "jsonrpc":"2.0","method":"notifications/cancelled",
        "params":{"requestId":wait_id, "reason":"stop waiting"}
    }));
    // rmcp suppresses responses to requests cancelled by the peer. The next
    // reply must belong to the snapshot and the session must be usable now.
    let page = client.call_before("dashdom_snapshot", json!({}), deadline);
    assert_eq!(page["text"], "Build 42");

    let wait_id = start_wait(&mut client);
    let deadline = Instant::now() + LIMIT;
    let close_id = client.begin_call("dashdom_close_session", json!({}));
    // This time the peer did not cancel the RPC. Both responses are required.
    let mut replies = [client.receive(deadline), client.receive(deadline)];
    replies.sort_unstable_by_key(|reply| reply["id"].as_u64().unwrap());
    let [wait, close] = replies;
    assert_eq!(wait["id"], wait_id);
    assert_eq!(wait["result"]["isError"], true, "{wait}");
    let message = wait["result"]["content"][0]["text"]
        .as_str()
        .unwrap()
        .to_lowercase();
    assert!(
        message.contains("cancel") || message.contains("closed"),
        "{message}"
    );
    assert_eq!(close["id"], close_id);
    assert_eq!(
        close["result"]["structuredContent"]["closed"], true,
        "{close}"
    );
    let new_page = client.call_before(
        "dashdom_navigate",
        json!({"url":site.url("/build/8")}),
        deadline,
    );
    assert_eq!(new_page["text"], "Build 8");
    let other = client.call("dashdom_snapshot", json!({"session_id":"other"}));
    assert_eq!(other["text"], "Build 7");
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn errors_are_explicit_and_the_server_remains_usable() {
    let site = Site::start(JAPANESE).await;
    let mut restricted = Client::start(false);
    let error = restricted.error("dashdom_navigate", json!({"url":site.url("/")}));
    assert!(error.contains("blocked"), "{error}");
    assert!(site.requests().is_empty());
    restricted.finish();

    let mut client = Client::start(true);
    client.error(
        "dashdom_navigate",
        json!({"url":"file:///unavailable.html"}),
    );
    let sensitive = client.call(
        "dashdom_navigate",
        json!({"url":site.url("/sensitive?token=private-value")}),
    );
    let extracted = client.call("dashdom_extract", json!({"selector":"a"}));
    let compact = client.call("dashdom_extract", json!({"selector":"a","text_only":true}));
    assert_eq!(compact["url"], extracted["url"]);
    let texts: Vec<_> = extracted["elements"]
        .as_array()
        .unwrap()
        .iter()
        .map(|e| &e["text"])
        .collect();
    assert_eq!(compact["texts"], json!(texts));
    assert!(compact.get("elements").is_none());
    for result in [sensitive, extracted, compact] {
        let output = result.to_string();
        assert!(!output.contains("private-value") && !output.contains("hidden-value"));
    }
    let page = client.call("dashdom_navigate", json!({"url":site.url("/build/42")}));
    let error = client.error(
        "dashdom_navigate",
        json!({"url":site.url("/missing?token=private-value")}),
    );
    assert!(
        error.contains("404") && !error.contains("private-value"),
        "{error}"
    );
    let full_error = client.error("dashdom_extract", json!({"selector":"["}));
    let text_error = client.error("dashdom_extract", json!({"selector":"[","text_only":true}));
    assert_eq!(text_error, full_error);
    let error = client.error("dashdom_wait", json!({"selector":"#never","timeout_ms":25}));
    assert!(
        error.contains("timeout") || error.contains("timed out"),
        "{error}"
    );
    let error = client.error(
        "dashdom_navigate",
        json!({"url":site.url("/spin"),"session_id":"busy"}),
    );
    assert!(
        error.contains("script") || error.contains("interrupt") || error.contains("limit"),
        "{error}"
    );
    assert!(site.requests().iter().any(|s| s == "GET /spin"));
    let error = client.error(
        "dashdom_navigate",
        json!({"url":site.url("/microtasks"),"session_id":"busy"}),
    );
    assert!(error.contains("timed out"), "{error}");
    client.call(
        "dashdom_navigate",
        json!({"url":site.url("/delayed-submit"),"session_id":"busy"}),
    );
    let error = client.error(
        "dashdom_wait",
        json!({"selector":"#never","timeout_ms":3000,"session_id":"busy"}),
    );
    assert!(error.contains("background navigation"), "{error}");
    assert!(!site.requests().iter().any(|s| s == "GET /wrong"));
    // 48 MiB cumulatively in unreachable cycles must fit a 32 MiB heap.
    // A single live allocation above the limit must still fail.
    let cycles = client.call(
        "dashdom_navigate",
        json!({"url":site.url("/cycles"),"session_id":"busy"}),
    );
    assert_eq!(cycles["text"], "Retained 96");
    let error = client.error(
        "dashdom_navigate",
        json!({"url":site.url("/heap"),"session_id":"busy"}),
    );
    assert!(
        error.contains("script") || error.contains("memory"),
        "{error}"
    );
    let snapshot = client.call("dashdom_snapshot", json!({}));
    assert_eq!(page["url"], snapshot["url"]);
    assert_eq!(snapshot["text"], "Build 42");
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn inline_events_and_duplicate_form_fields_respect_script_settings() {
    let site = Site::start(JAPANESE).await;
    let mut client = Client::start(true);
    let page = client.call("dashdom_navigate", json!({"url":site.url("/inline")}));
    let cancelled = client.call("dashdom_click", json!({"element_ref":control(&page, "a")}));
    assert!(cancelled["text"].as_str().unwrap().contains("cancelled"));
    for javascript in [true, false] {
        let page = client.call(
            "dashdom_navigate",
            json!({"url":site.url("/inline"),"javascript":javascript}),
        );
        let filled = client.call(
            "dashdom_fill",
            json!({"element_ref":control(&page, "input"),"value":"café ~&"}),
        );
        assert_eq!(
            filled["text"].as_str().unwrap().contains("café ~&"),
            javascript
        );
        let submitted = client.call(
            "dashdom_click",
            json!({"element_ref":control(&page,"button")}),
        );
        if javascript {
            client.call(
                "dashdom_wait",
                json!({"selector":"output","text":"received","timeout_ms":2000}),
            );
        } else {
            assert_eq!(submitted["text"], "plain form");
        }
    }
    assert_eq!(
        site.requests(),
        [
            "GET /inline",
            "GET /inline",
            "GET /search-data?q=caf%C3%A9+%7E%26&check=on&check=two&go=now&lang=fr+CA",
            "GET /inline",
            "GET /fallback?q=caf%C3%A9+%7E%26&check=on&check=two&go=now",
        ]
    );
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn script_globals_and_prototypes_are_fresh_on_each_navigation() {
    let site = Site::start(JAPANESE).await;
    let mut client = Client::start(true);
    for session in ["first", "second", "first"] {
        let snapshot = client.call(
            "dashdom_navigate",
            json!({"url":site.url("/realm"),"session_id":session}),
        );
        assert_eq!(snapshot["text"], "undefined undefined");
    }
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn classic_scripts_form_defaults_and_restricted_page_requests() {
    let site = Site::start(JAPANESE).await;
    let mut client = Client::start(true);
    client.call("dashdom_navigate", json!({"url":site.url("/external")}));
    let ready = client.call(
        "dashdom_wait",
        json!({"selector":"output","text":"timer","timeout_ms":2000}),
    );
    assert_eq!(ready["text"], "undefined undefined promise timer");
    let page = client.call("dashdom_navigate", json!({"url":site.url("/search")}));
    client.call(
        "dashdom_fill",
        json!({"element_ref":control(&page,"input"),"value":"café & 東京"}),
    );
    let result = client.call(
        "dashdom_click",
        json!({"element_ref":control(&page,"button")}),
    );
    assert_eq!(result["text"], "Search complete");
    client.call("dashdom_navigate", json!({"url":site.url("/boundary")}));
    let result = client.call(
        "dashdom_wait",
        json!({"selector":"output","text":"blocked","timeout_ms":2000}),
    );
    assert_eq!(result["text"], "blocked blocked");
    assert_eq!(
        site.requests(),
        [
            "GET /external",
            "GET /ready.js",
            "GET /search",
            "GET /results?q=caf%C3%A9+%26+%E6%9D%B1%E4%BA%AC",
            "GET /boundary",
            "GET /redirect"
        ]
    );
    client.finish();
}
