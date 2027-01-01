//! Real host turns and same-tab navigations exercise the private IndexedDB bridge.
use super::{keyboard::page, Client};
use serde_json::{json, Value};
use std::sync::Arc;
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

fn observed(client: &mut Client) -> Value {
    client.call(
        "dashdom_wait",
        json!({"selector":"#log[data-ready]","timeout_ms":3000}),
    );
    let output = client.call(
        "dashdom_extract",
        json!({"selector":"#log","text_only":true}),
    );
    serde_json::from_str(output["texts"][0].as_str().unwrap()).unwrap()
}

async fn check(script: &str, expected: Value) {
    let mut client = page(&format!(
        r#"<script>
        const log = document.getElementById("log");
        const done = value => {{
            log.textContent = JSON.stringify(value);
            log.setAttribute("data-ready", "");
        }};
        const failure = fn => {{ try {{ fn(); return "none"; }} catch (e) {{ return e.name; }} }};
        {script}
        </script>"#
    ))
    .await;
    let actual = observed(&mut client);
    client.finish();
    assert_eq!(actual, expected);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn indexed_and_socket_globals_keep_page_overrides_when_siblings_are_read() {
    check(
        r#"
        const names = ["IDBFactory", "IDBRequest", "IDBOpenDBRequest", "IDBVersionChangeEvent",
            "IDBDatabase", "IDBTransaction", "IDBObjectStore", "WebSocket", "CloseEvent"];
        const visible = key => {
            const d = Object.getOwnPropertyDescriptor(window, key);
            return d?.configurable && d.enumerable;
        };
        const db = Object.getOwnPropertyDescriptor(window, "indexedDB");
        const flags = [names.every(visible), db.configurable, db.enumerable,
            Reflect.set(window, "indexedDB", null)];
        const replacement = function PageFactory() {};
        window.IDBFactory = replacement;
        delete window.IDBDatabase;
        window.WebSocket = replacement;
        const factory = window.indexedDB;
        const close = new CloseEvent("close", {code:1000});
        done([flags, factory.cmp(1, 2), factory.constructor !== replacement,
            IDBFactory === replacement, visible("IDBFactory"), "IDBDatabase" in window,
            WebSocket === replacement, visible("WebSocket"), close.code, close instanceof Event,
            delete window.indexedDB, typeof IDBRequest, "indexedDB" in window]);
        "#,
        json!([
            [true, true, false, false],
            -1,
            true,
            true,
            true,
            false,
            true,
            true,
            1000,
            true,
            true,
            "function",
            false
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn indexed_and_socket_first_reads_in_a_promise_preserve_turns_and_identity() {
    check(
        r#"
        const order = [];
        Promise.resolve().then(() => {
            order.push("enter");
            // Page replacements during the first read must not become permanent
            // serialization or event delivery hooks for later browser tasks.
            const {parse, stringify} = JSON, dispatch = EventTarget.prototype.dispatchEvent;
            let hooks = 0;
            JSON.parse = (...args) => { hooks++; return parse(...args); };
            JSON.stringify = (...args) => { hooks++; return stringify(...args); };
            EventTarget.prototype.dispatchEvent = function(e) { hooks++; return dispatch.call(this,e); };
            const factory = indexedDB, Factory = IDBFactory, Request = IDBRequest;
            const Close = CloseEvent, Socket = WebSocket;
            JSON.parse = parse;
            JSON.stringify = stringify;
            EventTarget.prototype.dispatchEvent = dispatch;
            const socket = new Socket("/cancelled");
            socket.onclose = e => order.push(e instanceof Close && e.code === 1006 ? "close" : "bad");
            socket.close();
            const open = factory.open("turns");
            open.onupgradeneeded = () => {
                order.push("upgrade");
                open.result.createObjectStore("items").put({name:"saved"}, 1);
            };
            open.onsuccess = () => {
                const db = open.result, tx = db.transaction("items");
                const items = tx.objectStore("items");
                queueMicrotask(() => {
                    const read = items.get(1);
                    read.onsuccess = () => order.push(read.result.name);
                });
                tx.oncomplete = () => {
                    db.close();
                    done([order, hooks, factory === indexedDB, Factory === IDBFactory,
                        factory instanceof Factory, open instanceof Request, Request === IDBRequest,
                        socket instanceof WebSocket, Socket === WebSocket, Close === CloseEvent,
                        failure(() => items.get(1))]);
                };
            };
            order.push("leave");
        });
        queueMicrotask(() => order.push("queued"));
        "#,
        json!([
            ["enter", "leave", "queued", "close", "upgrade", "saved"],
            0,
            true,
            true,
            true,
            true,
            true,
            true,
            true,
            true,
            "TransactionInactiveError"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn indexed_async_upgrade_cloning_and_readback() {
    check(
        r#"
        const open = indexedDB.open("notebook", 1);
        const steps = [indexedDB instanceof IDBFactory, open instanceof IDBOpenDBRequest,
            open.readyState, failure(() => open.result)];
        Promise.resolve().then(() => steps.push("microtask"));
        open.addEventListener("upgradeneeded", event => {
            const db = event.target.result;
            steps.push(event.oldVersion, event.newVersion, open.transaction.mode);
            const items = db.createObjectStore("items", {keyPath:"id", autoIncrement:true});
            const value = {tags:["saved"]};
            const write = items.add(value);
            value.tags[0] = "mutated";
            write.onsuccess = () => steps.push(write.result, write.source === items);
            open.transaction.oncomplete = () => steps.push("commit");
        });
        open.onsuccess = () => {
            const db = open.result;
            steps.push(open.transaction, db.name, db.version, db.objectStoreNames.contains("items"));
            const tx = db.transaction("items"), items = tx.objectStore("items");
            const read = items.get(1);
            read.onsuccess = () => {
                steps.push(read.result.tags[0]);
                read.result.tags[0] = "transient";
                Promise.resolve().then(() => {
                    items.getAll().onsuccess = event => steps.push(event.target.result);
                });
            };
            tx.oncomplete = () => {
                steps.push(failure(() => items.get(1)));
                db.close();
                steps.push(failure(() => db.transaction("items")));
                done(steps);
            };
        };
        "#,
        json!([true,true,"pending","InvalidStateError","microtask",0,1,"versionchange",
            1,true,"commit",null,"notebook",1,true,"saved",[{"id":1,"tags":["saved"]}],
            "TransactionInactiveError","InvalidStateError"]),
    ).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn indexed_duplicate_aborts_atomically_and_prevent_default_allows_recovery() {
    check(
        r#"
        const open = indexedDB.open("tasks"), steps = [];
        open.onupgradeneeded = () => open.result.createObjectStore("tasks").put("before", "a");
        open.onsuccess = () => {
            const db = open.result;
            const tx = db.transaction("tasks", "readwrite"), store = tx.objectStore("tasks");
            store.put("after", "a");
            store.add("duplicate", "a").onerror = e => steps.push(e.target.error.name);
            store.get("a").onerror = e => steps.push(e.target.error.name);
            tx.onabort = () => {
                steps.push(tx.error.name);
                const next = db.transaction(["tasks"], "readwrite"), items = next.objectStore("tasks");
                items.get("a").onsuccess = e => steps.push(e.target.result);
                items.add("duplicate", "a").onerror = e => e.preventDefault();
                items.put("second", "b");
                items.delete("a");
                items.getAllKeys().onsuccess = e => steps.push(e.target.result);
                next.oncomplete = () => {
                    const read = db.transaction("tasks").objectStore("tasks");
                    read.count().onsuccess = e => done([...steps, e.target.result]);
                };
            };
        };
        "#,
        json!(["ConstraintError","AbortError","ConstraintError","before",["b"],1]),
    ).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn indexed_blocked_upgrade_rollback_delete_and_new_database() {
    check(
        r#"
        const first = indexedDB.open("draft",2), steps = [];
        first.onupgradeneeded = () => first.result.createObjectStore("stable");
        first.onsuccess = () => {
            first.result.onversionchange = e => steps.push("change",e.oldVersion,e.newVersion);
            const second = indexedDB.open("draft",3);
            second.onblocked = e => { steps.push("blocked"); first.result.close(); };
            second.onupgradeneeded = () => {
                second.result.deleteObjectStore("stable");
                second.transaction.abort();
            };
            second.onerror = e => {
                steps.push(second.error.name);
                const reopen = indexedDB.open("draft");
                reopen.onsuccess = () => {
                    const db = reopen.result;
                    steps.push(db.version, [...db.objectStoreNames]);
                    db.close();
                    indexedDB.open("draft",1).onerror = event => {
                        steps.push(event.target.error.name);
                        indexedDB.deleteDatabase("draft").onsuccess = deleted => {
                            steps.push(deleted.oldVersion,deleted.newVersion);
                            const create = indexedDB.open("draft");
                            create.onupgradeneeded = fresh => steps.push(fresh.oldVersion,fresh.newVersion);
                            create.onsuccess = () => done([...steps,create.result.objectStoreNames.length]);
                        };
                    };
                };
            };
        };
        "#,
        json!(["change",2,3,"blocked","AbortError",2,["stable"],"VersionError",2,null,0,1,0]),
    ).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn indexed_limits_and_unsupported_shapes_fail_explicitly() {
    check(
        r#"
        const open = indexedDB.open("limits");
        open.onupgradeneeded = () => open.result.createObjectStore("docs");
        open.onsuccess = () => {
            const db = open.result, readonly = db.transaction("docs").objectStore("docs");
            const tx = db.transaction("docs","readwrite"), docs = tx.objectStore("docs");
            const steps = [
                failure(() => readonly.put("x",1)), failure(() => docs.get([])),
                failure(() => docs.openCursor()), failure(() => docs.put(new Date(), "x")),
                failure(() => docs.put("x".repeat(16385), 1)),
                failure(() => db.createObjectStore("late"))
            ];
            for (let i=0;i<9;i++) docs.put("x".repeat(16000), i);
            tx.onabort = () => {
                const count = db.transaction("docs").objectStore("docs").count();
                count.onsuccess = () => done([...steps,tx.error.name,count.result]);
            };
        };
        "#,
        json!([
            "ReadOnlyError",
            "DataError",
            "NotSupportedError",
            "DataCloneError",
            "QuotaExceededError",
            "InvalidStateError",
            "QuotaExceededError",
            0
        ]),
    )
    .await;
}

async fn visit(listener: &Arc<TcpListener>, client: &mut Client, marker: &str) -> Value {
    let url = format!("http://{}/{marker}", listener.local_addr().unwrap());
    let page = format!(
        r#"<!doctype html><output id="log"></output><script>
        const r = indexedDB.open("origin");
        r.onupgradeneeded = () => r.result.createObjectStore("docs").put("{marker}", 1);
        r.onsuccess = () => {{
            const request = r.result.transaction("docs").objectStore("docs").get(1);
            request.onsuccess = () => {{
                const output = document.getElementById("log");
                output.textContent = JSON.stringify(request.result);
                output.setAttribute("data-ready", "");
                r.result.close();
            }};
        }};
        </script>"#
    );
    let response = format!(
        "HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\n\r\n{page}"
    );
    let listener = Arc::clone(listener);
    let server = tokio::spawn(async move {
        let mut stream = BufReader::new(listener.accept().await.unwrap().0);
        let mut header = String::new();
        while !header.ends_with("\r\n\r\n") {
            assert_ne!(stream.read_line(&mut header).await.unwrap(), 0);
        }
        stream
            .into_inner()
            .write_all(response.as_bytes())
            .await
            .unwrap();
    });
    client.call("dashdom_navigate", json!({"url":url}));
    server.await.unwrap();
    observed(client)
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn indexed_data_follows_origin_and_session_across_documents() {
    let a = Arc::new(TcpListener::bind("127.0.0.1:0").await.unwrap());
    let b = Arc::new(TcpListener::bind("127.0.0.1:0").await.unwrap());
    let mut client = Client::start(true);
    assert_eq!(visit(&a, &mut client, "alpha").await, "alpha");
    assert_eq!(visit(&b, &mut client, "beta").await, "beta");
    assert_eq!(visit(&a, &mut client, "return").await, "alpha");
    client.finish();
    let mut fresh = Client::start(true);
    assert_eq!(visit(&a, &mut fresh, "fresh").await, "fresh");
    fresh.finish();
}
