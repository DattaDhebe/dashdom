//! Exercise live constraint validation, form ownership and actual submit requests.
use super::Client;
use serde_json::{json, Value};
use tokio::{
    io::{AsyncBufReadExt, AsyncReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

async fn page(html: &str) -> Client {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/", listener.local_addr().unwrap());
    let html = format!("<!doctype html><body><output id=log></output>{html}");
    tokio::spawn(async move {
        while let Ok((stream, _)) = listener.accept().await {
            let mut stream = BufReader::new(stream);
            let mut headers = String::new();
            while !headers.ends_with("\r\n\r\n") {
                if stream.read_line(&mut headers).await.unwrap_or_default() == 0 {
                    return;
                }
            }
            let length = headers
                .lines()
                .find_map(|line| {
                    let (name, value) = line.split_once(':')?;
                    name.eq_ignore_ascii_case("content-length")
                        .then(|| value.trim().parse::<usize>().unwrap())
                })
                .unwrap_or(0);
            assert!(length <= 4096);
            let mut data = vec![0; length];
            stream.read_exact(&mut data).await.unwrap();
            let mut request = headers.split_ascii_whitespace();
            let method = request.next().unwrap();
            let path = request.next().unwrap();
            let body = if path == "/" && method == "GET" {
                html.clone()
            } else {
                format!(
                    "<output id=log>{method} {path} {}</output>",
                    String::from_utf8(data).unwrap()
                )
            };
            let reply = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n{body}"
            );
            stream
                .into_inner()
                .write_all(reply.as_bytes())
                .await
                .unwrap();
        }
    });
    let mut client = Client::start(true);
    client.call("dashdom_navigate", json!({"url":url,"javascript":true}));
    client
}

fn log(client: &mut Client) -> Value {
    client.call(
        "dashdom_extract",
        json!({"selector":"#log","text_only":true}),
    )["texts"][0]
        .clone()
}

async fn check(html: &str, expected: Value) {
    let mut client = page(html).await;
    let text = log(&mut client);
    let snapshot = client.call("dashdom_snapshot", json!({}));
    client.finish();
    let observed: Value = serde_json::from_str(text.as_str().unwrap_or_default())
        .unwrap_or_else(|_| panic!("invalid output {text:?} in {snapshot}"));
    assert_eq!(observed, expected);
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn dirty_fields_keep_defaults_and_reset_by_current_form_owner() {
    check(
        r#"
        <form id=f>
          <input id=a value=first><input id=b>
          <textarea id=t>note</textarea><input id=c type=checkbox checked>
          <select id=s><option selected>Red</option><option>Blue</option></select>
          <button id=reset type=reset>Reset</button>
        </form>
        <input id=outside form=f value=old><input id=other value=old>
        <script>
        const by = id => document.getElementById(id), f = by("f"), a = by("a"), b = by("b");
        const t = by("t"), c = by("c"), s = by("s"), out = [];
        a.defaultValue = "initial";
        out.push(a.value, a.getAttribute("value"));
        a.value = "live"; b.value = "typed"; t.value = "edited"; c.checked = false; s.value = "Blue";
        by("outside").value = by("other").value = "new";
        const clone = a.cloneNode();
        a.setAttribute("value", "replacement"); t.defaultValue = "revised";
        out.push(a.value, a.defaultValue, a.matches("[value=replacement]"), b.getAttribute("value"),
            t.value, t.defaultValue, clone.value, clone.defaultValue);
        f.addEventListener("reset", e => { f.reset(); e.preventDefault(); }, {once: true});
        f.reset();
        out.push(a.value, c.checked, s.value);
        by("reset").click();
        out.push(a.value, b.value, t.value, c.checked, s.value, by("outside").value, by("other").value);
        a.removeAttribute("value");
        out.push(a.value, a.getAttribute("value"));
        by("log").textContent = JSON.stringify(out);
        </script>
        "#,
        json!(["initial","initial","live","replacement",true,null,"edited","revised",
            "live","initial","live",false,"Blue","replacement","","revised",true,"Red","old","new","",null]),
    ).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn input_locator_defaults_are_revision_bound_and_submission_uses_live_text() {
    let mut client = page(
        r#"<form method=post action=/book>
        <input aria-label=Destination name=city value="" data-flag>
        <input aria-label=Route name=route value=N80>
        <button>Reserve</button></form>"#,
    )
    .await;
    let initial = client.call(
        "dashdom_extract",
        json!({"selector":"input","locator":true,"locator_attribute":"data-flag","limit":1}),
    );
    assert_eq!(initial["elements"][0]["attributes"]["data-flag"], "");
    assert!(initial["elements"][0]["attributes"].get("value").is_none());
    assert!(client
        .error(
            "dashdom_extract",
            json!({"selector":"input","locator_attribute":"value"})
        )
        .contains("requires locator"));
    let filled = client.call(
        "dashdom_fill",
        json!({"target":{"role":"textbox","name":"Destination"},"value":"Kyoto"}),
    );
    assert_eq!(filled["elements"][0]["value"], "Kyoto");
    assert!(client
        .error(
            "dashdom_extract",
            json!({"selector":"input","locator":true,"locator_attribute":"value",
        "offset":1,"revision":initial["revision"]})
        )
        .contains("revision"));
    let current = client.call(
        "dashdom_extract",
        json!({"selector":"input[value='']","locator":true,"locator_attribute":"value"}),
    );
    assert_eq!(current["elements"][0]["attributes"]["value"], "");
    assert_eq!(current["elements"][0]["value"], "Kyoto");
    client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Reserve"}}),
    );
    assert_eq!(log(&mut client), "POST /book city=Kyoto&route=N80");
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn invalid_events_block_submission_until_valid_or_explicitly_bypassed() {
    check(
        r#"
        <form id=f>
          <input id=a required><input required disabled><textarea readonly required></textarea>
          <fieldset disabled><input required></fieldset>
          <button id=send>Send</button><button id=skip formnovalidate>Skip</button>
        </form>
        <input id=b form=f required>
        <script>
        const by = id => document.getElementById(id), f = by("f"), a = by("a"), b = by("b"), out = [];
        f.addEventListener("invalid", () => out.push("unexpected bubble"));
        document.addEventListener("invalid", e => {
            out.push(e.target.id);
            if (e.target === a) e.preventDefault();
        }, true);
        f.addEventListener("submit", e => {
            e.preventDefault();
            out.push(e instanceof SubmitEvent, e.submitter?.id || "none");
        });
        out.push(f.checkValidity(), document.activeElement === document.body);
        out.push(f.reportValidity(), document.activeElement === b);
        f.requestSubmit(by("send"));
        by("skip").click();
        f.noValidate = true; f.requestSubmit();
        f.noValidate = false; a.value = "ok"; b.value = "ok";
        by("send").click();
        by("log").textContent = JSON.stringify(out);
        </script>
        "#,
        json!(["a","b",false,true,"a","b",false,true,"a","b",true,"skip",true,"none",true,"send"]),
    ).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn live_validity_tracks_patterns_email_urls_numbers_and_custom_errors() {
    check(
        r#"
        <form>
          <input id=code required pattern="[A-Z]{2}">
          <input id=mail type=email multiple value="a@b, invalid">
          <input id=url type=url value="relative/path">
          <input id=n type=number min=1 max=9 step=2 value=0>
        </form>
        <script>
        const by = id => document.getElementById(id), c = by("code"), n = by("n"), v = c.validity;
        const out = [v instanceof ValidityState, v.valueMissing, !v.valid, !!c.validationMessage];
        c.value = "AB1";
        out.push(v === c.validity, v.patternMismatch, by("mail").validity.typeMismatch,
            by("url").validity.typeMismatch, n.validity.rangeUnderflow, n.validity.stepMismatch);
        n.value = "11"; out.push(n.validity.rangeOverflow);
        n.value = "5"; c.value = "AZ"; by("mail").value = "a@b, c@d"; by("url").value = "https://example.org/";
        out.push(c.form.checkValidity());
        c.setCustomValidity("Already used");
        out.push(v.customError, c.validationMessage, c.checkValidity());
        c.disabled = true; out.push(c.willValidate, c.checkValidity(), c.validationMessage);
        c.setCustomValidity(""); c.disabled = false; out.push(v.valid);
        by("log").textContent = JSON.stringify(out);
        </script>
        "#,
        json!([true,true,true,true,true,true,true,true,true,true,true,true,true,"Already used",false,false,true,"",true]),
    ).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn required_groups_and_placeholder_options_are_tree_scoped() {
    check(
        r#"
        <form id=f>
          <input id=one type=radio name=g required>
          <select id=s required><option value="">Choose</option><option value="">Empty</option></select>
          <select id=m multiple required><option selected value="">Empty</option></select>
          <select id=o required><optgroup label=x><option value="">Empty</option></optgroup></select>
          <input id=c type=checkbox required>
        </form>
        <input id=two type=radio name=g form=f>
        <section></section>
        <script>
        const by = id => document.getElementById(id), f = by("f"), s = by("s");
        const root = document.querySelector("section").attachShadow({mode:"closed"});
        root.innerHTML = '<form id=f></form><input type=radio name=g form=f checked required>';
        const out = [by("one").validity.valueMissing, by("two").validity.valueMissing,
            s.validity.valueMissing, by("m").checkValidity(), by("o").checkValidity(),
            by("c").validity.valueMissing, root.lastChild.form === root.firstChild, root.firstChild.checkValidity()];
        by("two").checked = true; s.selectedIndex = 1; by("c").checked = true;
        out.push(f.checkValidity(), root.lastChild.checked);
        by("two").removeAttribute("form");
        out.push(by("one").validity.valueMissing);
        by("log").textContent = JSON.stringify(out);
        </script>
        "#,
        json!([true,true,true,true,true,true,true,true,true,true,true]),
    ).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn rejects_wrong_submitters_and_exposes_mutable_form_data() {
    check(
        r#"
        <form id=f><input id=q name=q value=term><button id=go name=op value=send>Go</button>
        <input id=img type=image name=point></form><button id=other>Other</button>
        <script>
        const by = id => document.getElementById(id), f = by("f"), out = [];
        function attempt(fn) { try { fn(); out.push("unexpected success"); } catch(e) { out.push(e.name); } }
        for (const id of ["q", "other"]) {
            attempt(() => f.requestSubmit(by(id)));
            attempt(() => new FormData(f, by(id)));
        }
        f.addEventListener("formdata", e => {
            out.push(e instanceof FormDataEvent, e.bubbles, e.cancelable);
            attempt(() => new FormData(f));
            e.formData.append("extra","1");
        });
        out.push(Array.from(new FormData(f, by("go"))));
        out.push(Array.from(new FormData(f, by("img"))));
        by("log").textContent = JSON.stringify(out);
        </script>
        "#,
        json!(["TypeError","TypeError","NotFoundError","NotFoundError",
            true,true,false,"InvalidStateError",[["q","term"],["op","send"],["extra","1"]],
            true,true,false,"InvalidStateError",[["q","term"],["point.x","0"],["point.y","0"],["extra","1"]]]),
    ).await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn submitter_overrides_post_actual_fields_and_direct_submit_bypasses_validation() {
    let mut client = page(
        r#"
        <form id=f action="/default?old=1">
          <input required name=q value="a b">
          <button name=go value=yes formaction="/alternate" formmethod=post>Save</button>
        </form>
        <script>
        document.getElementById("f").onformdata = e => e.formData.append("extra", "ok");
        </script>"#,
    )
    .await;
    client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Save"}}),
    );
    assert_eq!(log(&mut client), "POST /alternate q=a+b&go=yes&extra=ok");
    client.finish();

    let mut client = page(
        r#"
        <form id=f action="/default?old=1#done">
          <input required name=q><button type=button onclick="this.form.submit()">Direct</button>
        </form>
        <script>
        document.getElementById("f").onsubmit = e => e.preventDefault();
        </script>"#,
    )
    .await;
    let result = client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Direct"}}),
    );
    assert_eq!(log(&mut client), "GET /default?q=");
    assert!(result["url"]
        .as_str()
        .unwrap()
        .ends_with("/default?q=#done"));
    client.finish();
}
