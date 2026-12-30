//! Exercise Web Storage through page snippets and the public stdio interface.
use super::Client;
use serde_json::{json, Value};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
    task::JoinHandle,
};

async fn pages(scripts: &[&str]) -> (String, JoinHandle<()>) {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let origin = format!("http://{}", listener.local_addr().unwrap());
    let scripts = scripts.iter().map(|s| s.to_string()).collect::<Vec<_>>();
    let server = tokio::spawn(async move {
        for body in scripts {
            let mut stream = BufReader::new(listener.accept().await.unwrap().0);
            let mut request = String::new();
            while !request.ends_with("\r\n\r\n") {
                assert_ne!(stream.read_line(&mut request).await.unwrap(), 0);
            }
            let response = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\n\r\n\
                <!doctype html><output></output><script>
                const s = localStorage, b = sessionStorage;
                const fail = fn => {{ try {{ fn(); return null; }} catch (e) {{ return e.name; }} }};
                const value = (() => {{ {body} }})();
                document.querySelector('output').textContent = JSON.stringify(value);
                </script>"
            );
            stream
                .into_inner()
                .write_all(response.as_bytes())
                .await
                .unwrap();
        }
    });
    (origin, server)
}

fn read(client: &mut Client, url: &str, id: &str) -> Value {
    let result = client.call("dashdom_navigate", json!({"url":url,"session_id":id}));
    serde_json::from_str(result["text"].as_str().unwrap()).unwrap()
}

async fn check(script: &str, expected: Value) {
    let (url, server) = pages(&[script]).await;
    let mut client = Client::start(true);
    assert_eq!(read(&mut client, &url, "first"), expected);
    client.finish();
    server.await.unwrap();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn storage_api_brands_receivers_and_converts_arguments() {
    check(
        r#"
        const proto = Storage.prototype, get = s.getItem, log = [];
        const key = {toString() { log.push("key"); return "theme"; }};
        const val = {toString() { log.push("value"); return "dark"; }};
        const returned = s.setItem(key, val);
        s.setItem(undefined, null);
        b.theme = "blue";
        const length = Object.getOwnPropertyDescriptor(proto, "length");
        const global = Object.getOwnPropertyDescriptor(window, "localStorage");
        return [
            s instanceof Storage && b instanceof Storage && s !== b && s === window.localStorage,
            Object.getPrototypeOf(s) === proto && s.constructor === Storage,
            Object.prototype.toString.call(s), typeof global.get, typeof global.set,
            length.enumerable && !length.set && typeof length.get === "function",
            log, returned === undefined, s.theme, get.call(b, "theme"), s.undefined,
            s.key(-1), s.key(2), s.key(4294967296) === s.key(0),
            fail(() => new Storage()), fail(() => get("theme")), fail(() => get.call({}, "theme")),
            fail(() => s.key()), fail(() => s.getItem()), fail(() => s.setItem("x")),
            fail(() => s.removeItem()), fail(() => s.setItem(Symbol(), "x"))
        ];
        "#,
        json!([
            true,
            true,
            "[object Storage]",
            "function",
            "undefined",
            true,
            ["key", "value"],
            true,
            "dark",
            "blue",
            "null",
            null,
            null,
            true,
            "TypeError",
            "TypeError",
            "TypeError",
            "TypeError",
            "TypeError",
            "TypeError",
            "TypeError",
            "TypeError"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn storage_api_named_properties_descriptors_and_collisions_share_one_store() {
    check(
        r#"
        s.title = 18;
        s[""] = "";
        s[2] = "second";
        Object.defineProperty(s, "visible", {value:false, configurable:true});
        const d = Object.getOwnPropertyDescriptor(s, "title");
        const symbol = Symbol();
        s[symbol] = 17;
        s.getItem = "hidden";
        s.length = "stored";
        s.setItem("constructor", "ctor");
        s["__proto__"] = "literal";
        const checks = [
            d.value, d.writable && d.enumerable && d.configurable,
            Reflect.defineProperty(s, "accessor", {get(){return 1;}}),
            Reflect.preventExtensions(s), s.visible, s.getItem("2"),
            "title" in s && "" in s && !("missing" in s) && s.missing === undefined,
            s.getItem("missing"), Object.keys(s).sort(), s.length,
            Array.from({length:s.length}, (_, i) => s.key(i)).sort(),
            typeof s.getItem, s.getItem("getItem"), s.getItem("length"),
            s.constructor === Storage, Object.getPrototypeOf(s) === Storage.prototype,
            s.getItem("__proto__"), Object.hasOwn(s, "length")
        ];
        delete s.title;
        s.removeItem("visible");
        checks.push(s.getItem("title"), s.visible === undefined, Object.keys(s).sort());
        s.clear();
        return [...checks, s.length, Object.keys(s).length, s[symbol]];
        "#,
        json!([
            "18",
            true,
            false,
            false,
            "false",
            "second",
            true,
            null,
            ["", "2", "title", "visible"],
            8,
            [
                "",
                "2",
                "__proto__",
                "constructor",
                "getItem",
                "length",
                "title",
                "visible"
            ],
            "function",
            "hidden",
            "stored",
            true,
            true,
            "literal",
            false,
            null,
            true,
            ["", "2"],
            0,
            0,
            17
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn storage_api_quota_errors_leave_prior_values_intact() {
    check(
        r#"
        const quota = fn => {
            try { fn(); return null; }
            catch (e) { return [e instanceof DOMException, e.name, e.code]; }
        };
        s["é"] = "é".repeat(65535);
        const bytes = quota(() => s["é"] += "x");
        for (let i = 0; i < 256; i++) b.setItem(i, i);
        const keys = quota(() => b.extra = "overflow");
        b[255] = "replace";
        delete b[0];
        b[256] = "new";
        return [bytes, s.length, s["é"].length, keys, b.length, b[255], b[256], b.getItem("extra")];
        "#,
        json!([
            [true, "QuotaExceededError", 22],
            1,
            65535,
            [true, "QuotaExceededError", 22],
            256,
            "replace",
            "new",
            null
        ]),
    )
    .await;
}

const WRITE: &str = "s.theme = 'dark'; b.theme = 'blue'; s.extra = 'transient'; return s.length;";
const READ: &str = "return [s.getItem('theme'), b.theme ?? null, Object.keys(s).sort(), b.key(0)];";

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn storage_api_keeps_named_values_within_one_origin_and_tab() {
    let (first, a) = pages(&[WRITE, READ, READ, READ]).await;
    let (other, b) = pages(&[READ]).await;
    let mut client = Client::start(true);
    let empty = json!([null, null, [], null]);
    assert_eq!(read(&mut client, &first, "one"), 2);
    assert_eq!(read(&mut client, &other, "one"), empty);
    assert_eq!(read(&mut client, &first, "two"), empty);
    assert_eq!(
        read(&mut client, &first, "one"),
        json!(["dark", "blue", ["extra", "theme"], "theme"])
    );
    client.call("dashdom_close_session", json!({"session_id":"one"}));
    assert_eq!(read(&mut client, &first, "one"), empty);
    client.finish();
    a.await.unwrap();
    b.await.unwrap();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn storage_api_enumerates_only_selected_profile_keys_after_restart() {
    let (origin, server) = pages(&[WRITE, READ]).await;
    let id = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let dir = std::env::temp_dir().join(format!("dashdom-storage-{}-{id}", std::process::id()));
    let args = [
        "--profile-dir",
        dir.to_str().unwrap(),
        "--profile-origin",
        origin.as_str(),
        "--persist-key",
        "theme",
    ];
    let mut client = Client::start_with_args(true, &args);
    assert_eq!(read(&mut client, &origin, "one"), 2);
    client.finish();
    let mut fresh = Client::start_with_args(true, &args);
    assert_eq!(
        read(&mut fresh, &origin, "one"),
        json!(["dark", "blue", ["theme"], "theme"])
    );
    fresh.finish();
    server.await.unwrap();
    std::fs::remove_file(dir.join("dashdom-state.json")).unwrap();
    std::fs::remove_file(dir.join("dashdom.lock")).unwrap();
    std::fs::remove_dir(dir).unwrap();
}
