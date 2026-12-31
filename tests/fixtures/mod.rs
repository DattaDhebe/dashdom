use std::{
    sync::{Arc, Mutex},
    time::Duration,
};

use serde_json::json;
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::{TcpListener, TcpStream},
    sync::Notify,
    task::{JoinHandle, JoinSet},
    time::{sleep, timeout},
};

#[derive(Clone, Copy)]
pub struct Catalog {
    pub seed: u16,
    pub lang: &'static str,
    pub title: &'static str,
    pub submit: &'static str,
    pub supported: &'static [u16],
    pub builds_first: bool,
}

pub const JAPANESE: Catalog = Catalog {
    seed: 7,
    lang: "ja",
    title: "ダウンロード",
    submit: "検索",
    supported: &[7, 8, 10, 13],
    builds_first: true,
};

pub const MARATHI: Catalog = Catalog {
    seed: 32,
    lang: "mr",
    title: "आवृत्त्या",
    submit: "शोधा",
    supported: &[32, 33, 38],
    builds_first: false,
};

pub struct Site {
    origin: String,
    requests: Arc<Mutex<Vec<String>>>,
    spin: Arc<SpinGate>,
    server: JoinHandle<()>,
}

#[derive(Default)]
struct SpinGate {
    release: Notify,
    sent: Notify,
}

impl Site {
    pub async fn start(catalog: Catalog) -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let origin = format!("http://{}", listener.local_addr().unwrap());
        let requests = Arc::new(Mutex::new(Vec::new()));
        let log = requests.clone();
        let spin = Arc::new(SpinGate::default());
        let gate = spin.clone();
        let server = tokio::spawn(async move {
            let first_sent = Arc::new(Notify::new());
            let mut connections = JoinSet::new();
            while let Ok((stream, _)) = listener.accept().await {
                let first_sent = first_sent.clone();
                let log = log.clone();
                let gate = gate.clone();
                connections.spawn(async move {
                    let request = respond(stream, catalog, &log, &first_sent, &gate);
                    let _ = timeout(Duration::from_secs(5), request).await;
                });
            }
        });
        Self {
            origin,
            requests,
            spin,
            server,
        }
    }

    pub fn url(&self, path: &str) -> String {
        format!("{}{path}", self.origin)
    }

    pub fn requests(&self) -> Vec<String> {
        self.requests.lock().unwrap().clone()
    }

    pub async fn release_spin(&self) {
        self.spin.release.notify_one();
        timeout(Duration::from_secs(3), self.spin.sent.notified())
            .await
            .expect("script did not fetch its start signal");
    }
}

impl Drop for Site {
    fn drop(&mut self) {
        self.server.abort();
    }
}

async fn respond(
    stream: TcpStream,
    catalog: Catalog,
    log: &Mutex<Vec<String>>,
    first_sent: &Notify,
    spin: &SpinGate,
) -> std::io::Result<()> {
    let (reader, mut writer) = stream.into_split();
    let mut lines = BufReader::new(reader.take(16 * 1024)).lines();
    let Some(request) = lines.next_line().await? else {
        return Ok(());
    };
    let route = request
        .split_whitespace()
        .take(2)
        .collect::<Vec<_>>()
        .join(" ");
    log.lock().unwrap().push(route.clone());
    let mut cookie = "absent";
    let mut requested_arabic = false;
    while let Some(line) = lines.next_line().await? {
        if line.is_empty() {
            break;
        }
        if line.eq_ignore_ascii_case("cookie: sid=member") {
            cookie = "member";
        }
        if line.eq_ignore_ascii_case("accept-language: ar-EG") {
            requested_arabic = true;
        }
    }

    let mut status = "200 OK";
    let mut headers = "";
    let mut mime = "text/html";
    let mut is_first = false;
    let body = match route.as_str() {
        "GET /" => include_str!("releases.html")
            .replace("{{lang}}", catalog.lang)
            .replace("{{title}}", catalog.title)
            .replace("{{submit}}", catalog.submit),
        "POST /submit?os=linux" | "GET /supported?os=linux" => {
            mime = "application/json";
            let builds = route.starts_with("POST");
            is_first = builds == catalog.builds_first;
            if !is_first {
                // Response order is chosen here, independently of request arrival order.
                first_sent.notified().await;
                sleep(Duration::from_millis(50)).await;
            }
            if builds {
                let seed = catalog.seed;
                json!([
                    {"id": seed + 9, "channel": "stable"},
                    {"id": seed + 3, "channel": "stable"},
                    {"id": seed + 6, "channel": "beta"},
                    {"id": seed, "channel": "stable"},
                    {"id": seed + 1, "channel": "stable"}
                ])
                .to_string()
            } else {
                json!(catalog.supported).to_string()
            }
        }
        "GET /sensitive?token=private-value" => {
            "<a href='/missing?api_key=hidden-value'>Next</a>".into()
        }
        "GET /controls?token=private-url" => r#"
            <input type="password" aria-label="Password" value="private-password">
            <input name="api_key" value="private-field">
            <input aria-label="Account" readonly value="unchanged">
            <form action="/unexpected">
                <button>Submit</button>
                <section hidden><button>Hidden</button></section>
                <button aria-hidden="true">Concealed</button>
                  <fieldset disabled><button>Locked</button></fieldset>
            </form>"#.into(),
        "GET /set" => {
            headers = "Set-Cookie: sid=member; Path=/; HttpOnly\r\n";
            r#"<script>
                if (document.cookie) throw new Error("unexpected cookie");
                document.cookie = "sid=overwritten; Path=/";
                document.cookie = "color=green; Path=/set";
                if (document.cookie !== "color=green") throw new Error("cookie mismatch");
                localStorage.setItem('k','local');
                sessionStorage.setItem('k','session');
               </script>"#.into()
        }
        "GET /probe" => format!(
            "<h1></h1><script>document.querySelector('h1').textContent = '{cookie}|' +
             localStorage.getItem('k') + '|' + sessionStorage.getItem('k');</script>"
        ),
        "GET /spin" => "<script>while (true) {}</script>".into(),
        "GET /arm-spin" => {
            "<script>fetch('/start-spin').then(() => { while (true) {} })</script>".into()
        }
        "GET /start-spin" => {
            spin.release.notified().await;
            "go".into()
        }
        "GET /delayed-submit" => {
            "<form action='/wrong'></form><script>setTimeout(() => document.forms[0].submit(), 100)</script>".into()
        }
        "GET /microtasks" => {
            "<script>function spin(){ Promise.resolve().then(spin) } spin()</script>".into()
        }
        "GET /realm" => r#"<main></main><script>
            document.querySelector('main').textContent =
                [typeof globalThis.tabValue, typeof Element.prototype.tabValue].join(' ');
            globalThis.tabValue = Element.prototype.tabValue = 42;
        </script>"#.into(),
        "GET /locale" if requested_arabic => r#"<html lang="ar" dir="rtl"><body><main><p>English</p></main>
            <script>
              const main = document.querySelector('main');
              main.children[0].insertAdjacentHTML('afterend', '<p lang="ja">日本語</p><p lang="ar">العربية</p>');
              const language = navigator.languages[0].split('-')[0];
              main.prepend([...main.children].find(el => el.lang === language));
              main.insertAdjacentHTML("afterbegin", "<b>1</b><b>2</b>");
            </script>"#.into(),
        "GET /static" => "<p>Original</p><script src='/must-not-load.js'></script>".into(),
        "GET /inline" => r#"<form action="/fallback" onsubmit="
            const data = new FormData(this, event.submitter);
            const params = new URLSearchParams(data);
            params.set('lang',new URLSearchParams('?region=fr+CA').get('region'));
            const out = document.querySelector('output');
            fetch('/search-data?' + params).then(r => r.text()).then(v => out.textContent = v);
            return false;">
            <input name="q" oninput="document.querySelector('output').textContent = this.value">
            <input type="checkbox" name="check" checked>
            <input type="checkbox" name="check" value="two" checked>
            <input disabled name="unwanted" value="skip">
            <button name="go" value="now">Go</button></form><output></output>
            <div onclick="event.preventDefault(); document.querySelector('output').textContent = 'cancelled'">
            <a href="/wrong">Cancel</a></div>"#.into(),
        "GET /search-data?q=caf%C3%A9+%7E%26&check=on&check=two&go=now&lang=fr+CA" => "received".into(),
        "GET /fallback?q=caf%C3%A9+%7E%26&check=on&check=two&go=now" => "<p>plain form</p>".into(),
        "GET /cycles" => r#"<output></output><script>
            const output = document.querySelector("output");
            const keep = {count:0};
            keep.self = keep;
            for (let i = 0; i < 96; ++i) {
                const temporary = {buffer:new ArrayBuffer(512 * 1024)};
                temporary.self = temporary;
                keep.count++;
            }
            output.textContent = "Retained " + keep.self.count;
        </script>"#.into(),
        "GET /heap" => {
            "<script>globalThis.huge = new ArrayBuffer(96 * 1024 * 1024)</script>".into()
        }
        "GET /search" => {
            "<form action='/results'><input name='q'><button>Find</button></form>".into()
        }
        "GET /results?q=caf%C3%A9+%26+%E6%9D%B1%E4%BA%AC" => "<h1>Search complete</h1>".into(),
        "GET /external" => "<output>waiting</output><script src='/ready.js'></script>".into(),
        "GET /ready.js" => {
            mime = "text/javascript";
            r#"classicScriptGlobal = 1;
               document.addEventListener('DOMContentLoaded', () => {
                 const out = document.getElementsByTagName('output')[0];
                 const p = document.createElement('p');
                 p.style.paddingRight = '2px';
                 if (p.style.removeProperty('padding-right') !== '2px' || p.style.paddingRight !== '')
                     throw new Error('style mismatch');
                 const image = new Image(32, 32);
                 image.dataset.displaySize = "small";
                 p.appendChild(image);
                 if (image.dataset.displaySize !== 'small' || image.getAttribute('data-display-size') !== 'small')
                     throw new Error('dataset mismatch');
                 p.classList.add('first','old');
                 p.classList.toggle('old');
                 document.body.insertBefore(p, out);
                 if (document.getElementsByClassName('first')[0] !== p ||
                     p.classList.contains('old') || p.closest('body') !== document.body ||
                     document.body.firstElementChild !== p || location.pathname !== '/external' ||
                     classicScriptGlobal !== 1) throw new Error('DOM mismatch');
                 p.parentNode.removeChild(p);
                 if (p.isConnected) throw new Error('removed element');
                 out.textContent = typeof process + ' ' + typeof require;
                 Promise.resolve().then(() => {out.textContent += ' promise'});
                 setTimeout(() => {out.textContent += ' timer'}, 10);
               });"#
                .into()
        }
        "GET /boundary" => r#"<output></output><script>
            Promise.all([fetch('file:///missing'),fetch('/redirect')].map(p =>
              p.then(() => 'unexpected', () => 'blocked'))).then(values => {
              document.querySelector('output').textContent = values.join(' ');
            });
            </script>"#
            .into(),
        "GET /redirect" => {
            status = "302 Found";
            headers = "Location: https://example.invalid/other-origin\r\n";
            String::new()
        }
        _ => {
            if let Some(id) = route.strip_prefix("GET /build/") {
                // Keep a real button in the same position on the destination page.
                format!("<h1>Build {id}</h1><input><button aria-label='Install'></button>")
            } else {
                status = "404 Not Found";
                "Missing".into()
            }
        }
    };
    let response = format!(
        "HTTP/1.1 {status}\r\n{headers}Content-Type: {mime}; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    writer.write_all(response.as_bytes()).await?;
    writer.shutdown().await?;
    if is_first {
        first_sent.notify_one();
    }
    if route == "GET /start-spin" {
        spin.sent.notify_one();
    }
    Ok(())
}
