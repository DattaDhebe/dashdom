//! Observe real module requests and outcomes through the browser's stdio API.
use super::Client;
use serde_json::json;
use std::sync::{Arc, Mutex};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

struct Site {
    origin: String,
    requests: Arc<Mutex<Vec<String>>>,
    server: tokio::task::JoinHandle<()>,
}

impl Drop for Site {
    fn drop(&mut self) {
        self.server.abort();
    }
}

impl Site {
    async fn start() -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let origin = format!("http://{}", listener.local_addr().unwrap());
        let requests = Arc::new(Mutex::new(Vec::new()));
        let log = requests.clone();
        let server = tokio::spawn(async move {
            loop {
                let (stream, _) = listener.accept().await.unwrap();
                let mut reader = BufReader::new(stream);
                let mut headers = String::new();
                while !headers.ends_with("\r\n\r\n") {
                    assert_ne!(reader.read_line(&mut headers).await.unwrap(), 0);
                }
                let path = headers.split_whitespace().nth(1).unwrap();
                log.lock().unwrap().push(path.to_owned());
                let mime = if path.ends_with(".js") {
                    "text/javascript"
                } else {
                    "text/html"
                };
                let body = route(path);
                let (status, extra) = match path {
                    "/meta/go.js" => ("302 Found", "Location: /final/start.js\r\n"),
                    _ if body.is_empty() => ("404 Not Found", ""),
                    _ => ("200 OK", ""),
                };
                let response = format!(
                    "HTTP/1.1 {status}\r\n{extra}Content-Type: {mime}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
                    body.len()
                );
                reader
                    .into_inner()
                    .write_all(response.as_bytes())
                    .await
                    .unwrap();
            }
        });
        Self {
            origin,
            requests,
            server,
        }
    }
}

fn route(path: &str) -> &'static str {
    match path {
        "/meta/inline" => {
            r#"<base href="/reader/"><output>pending</output>
            <script type=importmap>{
                "imports":{"entry":"./global.js","pkg/":"./lib/","42":"./number.js",
                           "undefined":"./missing.js","denied":"./never.js"},
                "scopes":{"./":{"entry":"./scoped.js","denied":null}}
            }</script>
            <script type=module>
                const resolve = import.meta.resolve, base = import.meta.url;
                import.meta.url = "/ignored/";
                document.querySelector("base").setAttribute("href", "/changed/");
                let calls = 0;
                const key = {toString() { calls++; return "pkg/a/../x.js"; }};
                const bad = ["unmapped", "denied", "pkg/../outside.js", Symbol(),
                    "./".repeat(8193), "./" + "語".repeat(1900)];
                const errors = bad.map(name => {
                    try { resolve(name); return false; }
                    catch (e) { return e instanceof TypeError; }
                });
                const marker = {};
                let propagated = false;
                try { resolve({toString() { throw marker; }}); }
                catch (e) { propagated = e === marker; }
                const output = document.querySelector("output");
                output.textContent = [resolve.name, resolve.length, base, resolve("entry"),
                    resolve.call({url:"/wrong/"}, "./leaf.js?rev=2#top"),
                    resolve(key), calls, resolve(42), resolve(), resolve("./".repeat(8192)) === base,
                    resolve("https://assets.example.invalid/lib.js"), errors.every(Boolean),
                    propagated].join("|");
                output.id = "done";
            </script>"#
        }
        "/meta/redirect" => {
            r#"<output>pending</output>
            <script type=importmap>{
                "imports":{"entry":"/global.js"},
                "scopes":{"/meta/":{"entry":"/wrong.js"},"/final/":{"entry":"/scoped.js"}}
            }</script>
            <script type=module src="/meta/go.js"></script>"#
        }
        "/final/start.js" => {
            r#"const resolve = import.meta.resolve;
            for (let i = 0; i < 70; ++i) resolve("./unused-" + i + ".js");
            const dep = await import("./live.js");
            const output = document.querySelector("output");
            output.textContent = [import.meta.url, resolve("entry"), resolve("./peer.js"),
                dep.default].join("|");
            output.id = "done";"#
        }
        "/final/live.js" => "export default 'loaded';",
        "/pages/start" => {
            r#"<base href="../shop/"><output>pending</output>
            <script type=importmap>{"imports":{"title":"./global.js"}}</script>
            <script src="./boot.js"></script>
            <script type=module src="./app/start.js"></script>
            <script type=module>
                import {label} from "./local.js";
                const chunk = await import("./lazy.js");
                const out = document.querySelector("output");
                out.textContent = [...trace, label, chunk.default, import.meta.url].join("|");
                out.id = "done";
            </script>"#
        }
        "/shop/boot.js" => "globalThis.trace = ['classic'];",
        "/shop/app/start.js" => "import {label} from '../global.js'; trace.push(label);",
        "/shop/view" => {
            r#"
            <output>pending</output>
            <template><script type=importmap>invalid</script></template>
            <script type=importmap src="/never.js"></script>
            <script type=" IMPORTMAP ">
                {
                    "imports": {
                        "./app/entry.js":"/never.js",
                        "title":"./global.js",
                        "lib/":"/never/",
                        "lib/v1/":"../packages/"
                    },
                    "scopes":{"./app/":{"title":"./local.js"}}
                }
            </script>
            <script type=importmap>
                {
                    "imports":{"lib/v1/":"/never/","base":"../base.js"},
                    "scopes":{"/shop/app/":{"title":"/never.js","lazy":"./lazy.js"}}
                }
            </script>
            <script type=module src="./app/entry.js"></script>"#
        }
        "/shop/app/entry.js" => {
            r#"
            import * as title from "title";
            import { tag } from "lib/v1/util.js";
            const same = title === await import("title");
            const chunk = await import("lazy");
            const output = document.querySelector("output");
            output.textContent = [title.label, tag, same, chunk.default].join("|");
            output.id = "done";"#
        }
        "/shop/local.js" => "export const label = 'scoped';",
        "/shop/global.js" => "export const label = 'global';",
        "/shop/lazy.js" => "import {label} from 'title'; export default 'lazy-' + label;",
        "/packages/util.js" => "import base from 'base'; export const tag = base + '-util';",
        "/base.js" => "export default 'shared';",
        "/missing" => {
            r#"<script type=importmap>{"imports":{"other":"/never.js"}}</script>
            <script type=module>import 'secret-package'</script>"#
        }
        "/blocked" => {
            r#"<script type=importmap>{
                "imports":{"secret-package":"/never.js"},
                "scopes":{"/":{"secret-package":null}}
            }</script><script type=module>import 'secret-package'</script>"#
        }
        "/escape" => {
            r#"<script type=importmap>{"imports":{"pkg/":"/dir/"}}</script>
            <script type=module>import 'pkg/%2e%2e/never.js'</script>"#
        }
        "/malformed" => {
            r#"<output>safe</output><script type=importmap>{secret</script>
            <script type=module src="/never.js"></script>"#
        }
        "/dynamic" => {
            r#"<output>pending</output>
            <script type=importmap>{"imports":{"blocked":null,"pkg/":"/dir/"}}</script>
            <script type=module>
                const results = await Promise.allSettled([
                    import("unknown"), import("blocked"), import("pkg/../never.js")
                ]);
                const output = document.querySelector("output");
                output.textContent = results.map(r => r.status).join("|");
                output.id = "settled";
            </script>"#
        }
        _ => "",
    }
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn import_meta_resolve_captures_inline_base_and_never_fetches() {
    let site = Site::start().await;
    let origin = &site.origin;
    let mut client = Client::start_with_args(true, &["--allow-origin", origin]);
    client.call(
        "dashdom_navigate",
        json!({"url":format!("{origin}/meta/inline")}),
    );
    let page = client.call(
        "dashdom_wait",
        json!({"selector":"#done","timeout_ms":3000}),
    );
    assert_eq!(
        page["text"],
        format!(
            "resolve|1|{origin}/reader/|{origin}/reader/scoped.js|{origin}/reader/leaf.js?rev=2#top|\
             {origin}/reader/lib/x.js|1|{origin}/reader/number.js|{origin}/reader/missing.js|true|\
             https://assets.example.invalid/lib.js|true|true"
        )
    );
    client.finish();
    assert_eq!(*site.requests.lock().unwrap(), ["/meta/inline"]);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn import_meta_resolve_uses_the_final_module_url_and_preserves_loader_budget() {
    let site = Site::start().await;
    let origin = &site.origin;
    let mut client = Client::start_with_args(true, &["--allow-origin", origin]);
    client.call(
        "dashdom_navigate",
        json!({"url":format!("{origin}/meta/redirect")}),
    );
    let page = client.call(
        "dashdom_wait",
        json!({"selector":"#done","timeout_ms":3000}),
    );
    assert_eq!(
        page["text"],
        format!("{origin}/final/start.js|{origin}/scoped.js|{origin}/final/peer.js|loaded")
    );
    client.finish();
    assert_eq!(
        *site.requests.lock().unwrap(),
        [
            "/meta/redirect",
            "/meta/go.js",
            "/final/start.js",
            "/final/live.js"
        ]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn document_base_resolves_scripts_maps_and_imports_without_changing_the_page_url() {
    let site = Site::start().await;
    let mut client = Client::start(true);
    let url = format!("{}/pages/start", site.origin);
    client.call("dashdom_navigate", json!({"url":url}));
    let page = client.call(
        "dashdom_wait",
        json!({"selector":"#done","timeout_ms":3000}),
    );
    assert_eq!(page["url"], url);
    assert_eq!(
        page["text"],
        format!("classic|global|scoped|lazy-global|{}/shop/", site.origin)
    );
    client.finish();
    assert_eq!(
        *site.requests.lock().unwrap(),
        [
            "/pages/start",
            "/shop/boot.js",
            "/shop/app/start.js",
            "/shop/global.js",
            "/shop/local.js",
            "/shop/lazy.js"
        ]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn script_src_bypasses_maps_but_static_and_dynamic_dependencies_share_them() {
    let site = Site::start().await;
    let mut client = Client::start(true);
    client.call(
        "dashdom_navigate",
        json!({"url":format!("{}/shop/view",site.origin)}),
    );
    let page = client.call(
        "dashdom_wait",
        json!({"selector":"#done","timeout_ms":3000}),
    );
    assert_eq!(page["text"], "scoped|shared-util|true|lazy-global");
    client.finish();
    let mut requests = site.requests.lock().unwrap().clone();
    requests.sort();
    assert_eq!(
        requests,
        [
            "/base.js",
            "/packages/util.js",
            "/shop/app/entry.js",
            "/shop/global.js",
            "/shop/lazy.js",
            "/shop/local.js",
            "/shop/view"
        ]
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn disabled_javascript_skips_maps_and_bad_imports_make_no_network_requests() {
    let site = Site::start().await;
    let mut client = Client::start(true);
    let mut expected = Vec::new();
    for (path, text) in [("/shop/view", "pending"), ("/malformed", "safe")] {
        let page = client.call(
            "dashdom_navigate",
            json!({
                "url":format!("{}{path}",site.origin), "javascript":false
            }),
        );
        assert_eq!(page["text"], text);
        expected.push(path);
    }
    let initial = client.call("dashdom_snapshot", json!({}));
    for (path, reason) in [
        ("/missing", "bare module"),
        ("/blocked", "blocked by import map"),
        ("/escape", "blocked by import map"),
        ("/malformed", "invalid import map"),
    ] {
        let error = client.error(
            "dashdom_navigate",
            json!({"url":format!("{}{path}",site.origin)}),
        );
        assert!(
            error.contains(reason) && !error.contains("secret"),
            "{path}: {error}"
        );
        assert_eq!(client.call("dashdom_snapshot", json!({})), initial);
        expected.push(path);
    }
    client.finish();
    assert_eq!(*site.requests.lock().unwrap(), expected);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn rejected_dynamic_imports_settle_without_fetching_or_aborting_the_page() {
    let site = Site::start().await;
    let mut client = Client::start(true);
    client.call(
        "dashdom_navigate",
        json!({"url":format!("{}/dynamic",site.origin)}),
    );
    let page = client.call(
        "dashdom_wait",
        json!({"selector":"#settled","timeout_ms":3000}),
    );
    assert_eq!(page["text"], "rejected|rejected|rejected");
    client.finish();
    assert_eq!(*site.requests.lock().unwrap(), ["/dynamic"]);
}
