//! Six locales, four agent workflows and two independent variants of each.
//! Every case gets a fresh binary and a server that records what it received.

use super::Client;
use serde_json::{json, Value};
use std::{
    collections::HashSet,
    fmt::Write as _,
    sync::{Arc, Mutex},
};
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

#[derive(Clone, Copy)]
struct Locale {
    lang: &'static str,
    dir: &'static str,
    field: &'static str,
    action: &'static str,
    city: &'static str,
}

struct App {
    client: Client,
    origin: String,
    locale: Locale,
    log: Arc<Mutex<Vec<String>>>,
}

impl App {
    async fn open(locale: Locale, body: String) -> Self {
        let Locale { lang, dir, .. } = locale;
        // The controls inherit from a nearer ancestor than the document root.
        let (outer_lang, outer_dir) = if dir == "rtl" {
            ("en", "ltr")
        } else {
            ("ar", "rtl")
        };
        let page = format!(
            r#"<!doctype html><html lang="{outer_lang}" dir="{outer_dir}">
            <body><main lang="{lang}" dir="{dir}"><section>{body}</section></main>
            <output id="locale"></output><script>
            document.querySelector('#locale').textContent = navigator.language;
            </script></body></html>"#
        );
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let origin = format!("http://{}", listener.local_addr().unwrap());
        let log = Arc::new(Mutex::new(Vec::new()));
        let requests = log.clone();
        // The server echoes the actual destination. It never receives an expected answer.
        // Each test has its own Tokio runtime, which drops this listener on completion.
        tokio::spawn(async move {
            while let Ok((stream, _)) = listener.accept().await {
                let (read, mut write) = stream.into_split();
                let mut lines = BufReader::new(read.take(16 * 1024)).lines();
                let Ok(Some(request)) = lines.next_line().await else {
                    continue;
                };
                let (route, _) = request.rsplit_once(' ').unwrap();
                let mut language = String::new();
                while let Ok(Some(line)) = lines.next_line().await {
                    if line.is_empty() {
                        break;
                    }
                    if let Some((key, value)) = line.split_once(':') {
                        if key.eq_ignore_ascii_case("accept-language") {
                            language.push_str(value.trim());
                        }
                    }
                }
                requests.lock().unwrap().push(format!("{language} {route}"));
                let html = if route == "GET /" {
                    page.clone()
                } else {
                    format!(
                        "<output id='answer'>{}</output>",
                        route.replace('&', "&amp;")
                    )
                };
                let response = format!(
                    "HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{html}",
                    html.len()
                );
                let _ = write.write_all(response.as_bytes()).await;
            }
        });

        let mut client = Client::start(true);
        client.call(
            "dashdom_navigate",
            json!({"url":format!("{origin}/"), "language":lang, "view":"summary"}),
        );
        let observed = client.call("dashdom_extract", json!({"selector":"#locale"}));
        assert_eq!(observed["elements"][0]["text"], lang);
        let app = Self {
            client,
            origin,
            locale,
            log,
        };
        app.assert_no_submission();
        app
    }

    fn assert_no_submission(&self) {
        assert_eq!(
            *self.log.lock().unwrap(),
            [format!("{} GET /", self.locale.lang)]
        );
    }

    fn find(&mut self, role: &str, name: &str) -> Value {
        let page = self
            .client
            .call("dashdom_controls", json!({"role":role,"name":name}));
        assert_eq!(page["url"], format!("{}/", self.origin));
        let controls = page["controls"].as_array().unwrap();
        assert_eq!(page["total"], controls.len());
        for control in controls {
            assert_eq!(control["role"], role);
            assert_eq!(control["name"], name);
            assert_eq!(control["lang"], self.locale.lang);
            assert_eq!(control["dir"], self.locale.dir);
            assert!(!control["reference"].as_str().unwrap().is_empty());
        }
        page
    }

    fn click(&mut self, role: &str, name: &str) {
        self.client.call(
            "dashdom_click",
            json!({"target":{"role":role, "name":name}, "view":"summary"}),
        );
    }

    fn finish(mut self, expected: &str) {
        let result = self
            .client
            .call("dashdom_extract", json!({"selector":"#answer"}));
        assert_eq!(result["url"], format!("{}{expected}", self.origin));
        assert_eq!(result["elements"][0]["text"], format!("GET {expected}"));
        let closed = self.client.call("dashdom_close_session", json!({}));
        assert_eq!(closed["closed"], true);
        self.client.finish();
        let lang = self.locale.lang;
        assert_eq!(
            *self.log.lock().unwrap(),
            [format!("{lang} GET /"), format!("{lang} GET {expected}")]
        );
    }
}

// A fixed control position should never solve both variants.
fn ordered(a: &str, b: &str, reverse: bool) -> String {
    if reverse {
        format!("{b}{a}")
    } else {
        format!("{a}{b}")
    }
}

async fn labels(locale: Locale, wrapped: bool) {
    let Locale {
        lang,
        field,
        action,
        city,
        ..
    } = locale;
    let input = if wrapped {
        format!("<label>{field}<input name='q'></label>")
    } else {
        format!("<label for='f31'>{field}</label><input name='q' id='f31'>")
    };
    let value = if wrapped {
        format!("東京 + {city} & 42")
    } else {
        format!("{city} & café + 17")
    };
    let form = format!(
        "<form action='/search/{lang}'>{input}<button><span>{action}</span></button></form>"
    );
    let decoys = format!(
        "<a href='/wrong'>{action}</a><form action='/wrong'>
         <input aria-label='{field} 2' name='other'><button>{action} 2</button></form>"
    );
    let mut app = App::open(locale, ordered(&form, &decoys, wrapped)).await;
    let hit = app.find("textbox", field);
    assert_eq!(hit["total"], 1);
    assert_eq!(hit["controls"][0]["readonly"], false);
    assert_eq!(app.find("button", action)["total"], 1);
    app.client.call(
        "dashdom_fill",
        json!({
            "target":{"role":"textbox","name":field},"value":value,"view":"summary"
        }),
    );
    app.assert_no_submission();
    app.click("button", action);
    let query = url::form_urlencoded::Serializer::new(String::new())
        .append_pair("q", &value)
        .finish();
    app.finish(&format!("/search/{lang}?{query}"));
}

async fn replacement(locale: Locale, reversed: bool) {
    let Locale {
        lang, action, city, ..
    } = locale;
    let (ids, name, version) = if reversed {
        ("city op", format!("{city} {action}"), 73)
    } else {
        ("op city", format!("{action} {city}"), 26)
    };
    // Reuse the same accessible name across a real node replacement.
    let attrs = format!("aria-labelledby='{ids}' aria-label='fallback' name='version'");
    let new = format!("<button id='fresh' {attrs} value='{version}'>new</button>");
    let form = format!(
        "<form action='/replace/{lang}'><div id='mount'><button {attrs} value='old'>old</button></div></form>"
    );
    let reload = format!("<button type='button' id='reload'>{action}</button>");
    let body = ordered(&form, &reload, reversed);
    let mut app = App::open(
        locale,
        format!(
            r#"<span id='op'>{action}</span><span id='city'>{city}</span>{body}<script>
        document.querySelector('#reload').onclick = () => setTimeout(() => {{
            document.querySelector('#mount').innerHTML = {};
        }}, 5);</script>"#,
            json!(new)
        ),
    )
    .await;
    let before = app.find("button", &name);
    assert_eq!(before["total"], 1);
    let old = &before["controls"][0]["reference"];
    app.click("button", action);
    app.client.call(
        "dashdom_wait",
        json!({"selector":"#fresh","timeout_ms":3000,"view":"summary"}),
    );
    let stale = app
        .client
        .error("dashdom_click", json!({"element_ref":old}));
    assert!(stale.contains("stale"), "{stale}");
    let outdated = app.client.error(
        "dashdom_click",
        json!({
            "target":{"role":"button","name":name},"revision":before["revision"]
        }),
    );
    assert!(outdated.contains("revision"), "{outdated}");
    let after = app.find("button", &name);
    assert_eq!(after["total"], 1);
    assert_ne!(after["revision"], before["revision"]);
    assert_ne!(after["controls"][0]["reference"], *old);
    app.assert_no_submission();
    app.click("button", &name);
    app.finish(&format!("/replace/{lang}?version={version}"));
}

async fn rejected_action(locale: Locale, disabled: bool) {
    let Locale {
        lang,
        action,
        city,
        field,
        ..
    } = locale;
    let scoped = format!("{action} {city}");
    let (guard, decoys, reason, code) = if disabled {
        (
            format!("<input aria-label='{field}' readonly name='lock' value='yes'>"),
            format!("<button disabled name='pick' value='wrong'>{action}</button>"),
            "disabled",
            38,
        )
    } else {
        (
            String::new(),
            format!(
                "<button name='pick' value='a'>{action}</button>
                  <button name='pick' value='b'>{action}</button>"
            ),
            "ambiguous",
            91,
        )
    };
    let valid = format!("<button name='pick' value='{code}' aria-label='{scoped}'>OK</button>");
    let buttons = ordered(&decoys, &valid, disabled);
    let body = format!("<form action='/select/{lang}'>{guard}{buttons}</form>");
    let mut app = App::open(locale, body).await;
    let hits = app.find("button", action);
    assert_eq!(hits["total"], if disabled { 1 } else { 2 });
    for hit in hits["controls"].as_array().unwrap() {
        assert_eq!(hit["disabled"], disabled);
    }
    let error = app.client.error(
        "dashdom_click",
        json!({"target":{"role":"button","name":action}}),
    );
    assert!(error.contains(reason), "{error}");
    if disabled {
        assert_eq!(app.find("textbox", field)["controls"][0]["readonly"], true);
        let error = app.client.error(
            "dashdom_fill",
            json!({
                "target":{"role":"textbox","name":field}, "value":"wrong"
            }),
        );
        assert!(error.contains("read-only"), "{error}");
    }
    app.assert_no_submission();
    app.click("button", &scoped);
    let lock = if disabled { "lock=yes&" } else { "" };
    app.finish(&format!("/select/{lang}?{lock}pick={code}"));
}

async fn pagination(locale: Locale, descending: bool) {
    let Locale { lang, city, .. } = locale;
    let (total, winner) = if descending { (127, 9) } else { (113, 108) };
    let mut links = String::new();
    let mut names = Vec::new();
    for n in 1..=total {
        let id = if descending { total + 1 - n } else { n };
        let name = format!("{city} {id}");
        write!(links, "<a href='/entry/{lang}/{id}'>{name}</a>").unwrap();
        names.push(name);
    }
    let mut app = App::open(locale, links).await;
    let first = app
        .client
        .call("dashdom_controls", json!({"role":"link","limit":100}));
    assert_eq!(first["next_offset"], 100);
    assert_eq!(first["controls"].as_array().unwrap().len(), 100);
    let continuation = json!({
        "role":"link", "limit":100, "offset":first["next_offset"], "revision":first["revision"]
    });
    let last = app.client.call("dashdom_controls", continuation.clone());
    assert!(last["next_offset"].is_null());
    assert_eq!(last["revision"], first["revision"]);
    let mut references = HashSet::new();
    let mut observed = Vec::new();
    for page in [&first, &last] {
        assert_eq!(page["total"], total);
        for item in page["controls"].as_array().unwrap() {
            assert!(references.insert(item["reference"].as_str().unwrap()));
            observed.push(item["name"].as_str().unwrap());
        }
    }
    assert_eq!(observed, names);
    let choice = format!("{city} {winner}");
    assert!(observed[100..].contains(&choice.as_str()));
    assert_eq!(app.find("link", &choice)["total"], 1);
    app.click("link", &choice);
    let error = app.client.error("dashdom_controls", continuation);
    assert!(error.contains("revision"), "{error}");
    app.finish(&format!("/entry/{lang}/{winner}"));
}

macro_rules! case {
    ($name:ident, $journey:ident, $variant:literal) => {
        #[tokio::test(flavor = "multi_thread", worker_threads = 1)]
        async fn $name() {
            $journey(LOCALE, $variant).await;
        }
    };
}

macro_rules! locale {
    ($module:ident, $lang:literal, $dir:literal, $field:literal, $action:literal, $city:literal) => {
        mod $module {
            use super::*;
            const LOCALE: Locale = Locale {
                lang: $lang,
                dir: $dir,
                field: $field,
                action: $action,
                city: $city,
            };
            case!(associated_label, labels, false);
            case!(wrapping_label, labels, true);
            case!(replacement_ordered, replacement, false);
            case!(replacement_reversed, replacement, true);
            case!(ambiguous_button, rejected_action, false);
            case!(disabled_button, rejected_action, true);
            case!(pagination_ascending, pagination, false);
            case!(pagination_descending, pagination, true);
        }
    };
}

locale!(en_us, "en-US", "ltr", "City", "Search", "New York");
locale!(fr_fr, "fr-FR", "ltr", "Ville", "Rechercher", "Orléans");
locale!(mr_in, "mr-IN", "ltr", "शहर", "शोधा", "पुणे");
locale!(ar_eg, "ar-EG", "rtl", "المدينة", "بحث", "القاهرة");
locale!(ja_jp, "ja-JP", "ltr", "都市", "検索", "京都");
locale!(zh_cn, "zh-CN", "ltr", "城市", "搜索", "上海");
