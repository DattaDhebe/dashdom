//! Exercise live focus, cancellation, grouping and form defaults over stdio.
use super::Client;
use serde_json::{json, Value};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

pub(super) async fn page(body: &str) -> Client {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/", listener.local_addr().unwrap());
    let reply = format!("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\n\r\n<!doctype html><body><output id='log'></output>{body}");
    let server = tokio::spawn(async move {
        let mut stream = BufReader::new(listener.accept().await.unwrap().0);
        let mut headers = String::new();
        while !headers.ends_with("\r\n\r\n") {
            assert_ne!(stream.read_line(&mut headers).await.unwrap(), 0);
        }
        stream
            .into_inner()
            .write_all(reply.as_bytes())
            .await
            .unwrap();
    });
    let mut client = Client::start(true);
    client.call("dashdom_navigate", json!({"url":url}));
    server.await.unwrap();
    client
}

fn press(client: &mut Client, role: &str, name: &str, key: &str) -> Value {
    client.call(
        "dashdom_press",
        json!({"target":{"role":role,"name":name},"key":key,"view":"summary"}),
    )
}

fn log(client: &mut Client) -> Value {
    client.call("dashdom_extract", json!({"selector":"#log"}))["elements"][0]["text"].clone()
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn edit_selection_respects_focus_range_cancellation_and_unicode() {
    let mut client = page(
        r#"
        <input aria-label="City" value="Rome"><input aria-label="Country" readonly>
        <script>
        const city = document.querySelector('input'), log = document.getElementById('log');
        city.onfocus = () => city.setSelectionRange(0, 4);
        city.onbeforeinput = e => { if (e.data === '!') e.preventDefault(); };
        city.oninput = () => log.textContent = city.value + ':' + city.selectionStart;
        city.onchange = () => log.textContent += ' changed';
        city.onblur = () => log.textContent += ' blurred';
        </script>"#,
    )
    .await;
    let tool = "dashdom_interact";
    let target = json!({"role":"textbox","name":"City"});
    client.error(tool, json!({"action":"insert_text","text":"a"}));
    let focus = client.call(tool, json!({"action":"focus","target":target}));
    client.call(
        tool,
        json!({"action":"type","text":"A!😀B","revision":focus["revision"]}),
    );
    assert_eq!(log(&mut client), "A😀B:4");
    client.error(
        tool,
        json!({"action":"backspace","revision":focus["revision"]}),
    );
    press(&mut client, "textbox", "City", "ArrowLeft");
    client.call(tool, json!({"action":"backspace"}));
    assert_eq!(log(&mut client), "AB:1");
    client.call(tool, json!({"action":"delete"}));
    assert_eq!(log(&mut client), "A:1");
    client.call(tool, json!({"action":"select_text"}));
    client.call(tool, json!({"action":"insert_text","text":"東京"}));
    client.call(tool, json!({"action":"blur"}));
    assert_eq!(log(&mut client), "東京:2 changed blurred");
    client.error(
        tool,
        json!({"action":"type","target":{"role":"textbox","name":"Country"},"text":"X"}),
    );
    client.error(
        tool,
        json!({"action":"focus","target":target,"text":"unused"}),
    );
    client.error(
        tool,
        json!({"action":"type","target":target,"text":"a".repeat(1025)}),
    );
    client.error(tool, json!({"action":"type","target":target,"text":"\n"}));
    client.error(tool, json!({"action":"type","target":target}));
    assert_eq!(log(&mut client), "東京:2 changed blurred");
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn typing_stops_when_a_handler_changes_the_focused_control() {
    let mut client = page(r#"
        <input aria-label="City"><input id="next">
        <script>
        const first = document.querySelector('input'), next = document.getElementById('next');
        first.onkeydown = () => next.focus();
        for (const field of [first, next]) field.oninput = () => document.getElementById('log').textContent = 'unexpected';
        </script>"#).await;
    client.error(
        "dashdom_interact",
        json!({"action":"type","text":"abc","target":{"role":"textbox","name":"City"}}),
    );
    assert_eq!(log(&mut client), "");
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn captures_on_the_original_path_even_when_target_moves() {
    let mut client = page(r#"
        <section><button>Go</button></section>
        <script>
        const button = document.querySelector('button'), parent = button.parentNode;
        const steps = [];
        const record = name => function(e) {
            if (this !== e.currentTarget || e.composedPath()[0] !== button ||
                (name === 'window' && e.composedPath().at(-1) !== window)) throw Error('event path');
            steps.push(name + e.eventPhase);
        };
        window.addEventListener('train', record('window'), true);
        document.addEventListener('train', record('document'), {capture:true});
        parent.addEventListener('train', () => button.remove(), true);
        button.addEventListener('train', record('bubble'));
        button.addEventListener('train', record('capture'), true);
        parent.addEventListener('train', record('parent'));
        window.addEventListener('train', record('window'));
        const event = new Event('train', {bubbles:true});
        button.dispatchEvent(event);
        if (event.currentTarget !== null || event.eventPhase !== Event.NONE ||
            event.composedPath().length) throw Error('after dispatch');
        button.dispatchEvent(new Event('train', {bubbles:true}));
        document.querySelector('#log').textContent = steps.join(' ');
        </script>"#).await;
    assert_eq!(
        log(&mut client),
        "window1 document1 capture2 bubble2 parent3 window3 capture2 bubble2"
    );
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn respects_listener_identity_once_passive_and_cancellation() {
    let mut client = page(
        r#"
        <button>Go</button><script>
        const button = document.querySelector('button'), steps = [];
        const listener = {handleEvent(e) { steps.push('target'); e.preventDefault(); }};
        button.addEventListener('go', listener, {capture:true, passive:true});
        button.addEventListener('go', listener, {capture:true, once:true});
        button.addEventListener('go', listener);
        button.removeEventListener('go', listener, false);
        const fail = () => steps.push('unexpected');
        button.addEventListener('go', e => {
            button.removeEventListener('go', fail);
            e.stopPropagation();
        }, {once:true});
        button.addEventListener('go', fail);
        button.addEventListener('go', () => steps.push('sibling'));
        document.addEventListener('go', e => {
            steps.push('parent');
            e.stopImmediatePropagation();
            e.preventDefault();
        });
        document.addEventListener('go', fail);
        const event = new Event('go', {bubbles:true, cancelable:true});
        steps.push(button.dispatchEvent(event), button.dispatchEvent(event));
        document.querySelector('#log').textContent = steps.join(' ');
        </script>"#,
    )
    .await;
    assert_eq!(
        log(&mut client),
        "target sibling target sibling parent true false"
    );
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn enter_uses_first_submitter_and_honors_each_cancellation_point() {
    let mut client = page(r#"
        <form><input aria-label="City"><button id="go">Go</button><button>Later</button></form>
        <script>
        const log = document.querySelector('#log');
        for (const type of ['keydown','keypress','beforeinput','click','submit','keyup']) {
            document.addEventListener(type, event => {
                if (type === 'keydown') log.textContent = '';
                log.textContent += type + (type==='submit' ? '-' + event.submitter.id : '') + ' ';
                if (type === 'submit' || type === document.querySelector('input').value) event.preventDefault();
            });
        }
        </script>"#).await;
    for (cancel, expected) in [
        ("keydown", "keydown keyup"),
        ("keypress", "keydown keypress keyup"),
        ("beforeinput", "keydown keypress beforeinput keyup"),
        ("click", "keydown keypress beforeinput click keyup"),
        ("", "keydown keypress beforeinput click submit-go keyup"),
    ] {
        client.call(
            "dashdom_fill",
            json!({"target":{"role":"textbox","name":"City"},"value":cancel}),
        );
        press(&mut client, "textbox", "City", "Enter");
        assert_eq!(log(&mut client), expected);
    }
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn explicit_submit_and_window_key_cancellation_suppress_defaults() {
    let mut client = page(r#"
        <form><input aria-label="City"><button onclick="this.form.requestSubmit(this)">Search</button></form>
        <script>
        let cancel = true;
        window.addEventListener('keydown', e => {
            if (cancel && e.key === 'Enter') { e.preventDefault(); cancel=false; }
        });
        document.addEventListener('submit', e => {
            e.preventDefault();
            document.getElementById('log').textContent += 'sent';
        });
        </script>"#).await;
    press(&mut client, "textbox", "City", "Enter");
    assert_eq!(log(&mut client), "");
    press(&mut client, "textbox", "City", "Enter");
    assert_eq!(log(&mut client), "sent");
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn implicit_submit_respects_default_and_blocking_inputs() {
    let mut client = page(r#"
        <form id="one"><input aria-label="One"><input type="hidden"><textarea></textarea></form>
        <form id="two"><input aria-label="Two"><input disabled></form>
        <form id="three"><input aria-label="Three"><button disabled>First</button><button>Second</button></form>
        <form id="four"><input aria-label="Four"></form><button id="outside" form="four" hidden>External</button>
        <script>document.addEventListener('submit', e => {
          e.preventDefault(); document.querySelector('#log').textContent += e.target.id + ':' + (e.submitter?.id ?? 'none') + ' ';
          e.target.requestSubmit();
        });</script>"#).await;
    for name in ["One", "Two", "Three", "Four"] {
        press(&mut client, "textbox", name, "Enter");
    }
    assert_eq!(log(&mut client), "one:none four:outside");
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn radio_group_ownership_and_silent_property_changes() {
    let mut client = page(
        r#"
        <form id="first">
          <label><input type="radio" name="seat" checked value="a">Aisle</label>
          <label><input type="radio" name="seat" checked value="w">Window</label>
          <fieldset disabled><input name="seat" value="skip"></fieldset>
          <input type="radio" checked><input type="radio" checked>
        </form>
        <form id="other"><input type="radio" name="seat" value="separate" checked></form>
        <input type="radio" aria-label="外" form="first" name="seat">
        <button onclick="document.querySelector('input').checked=true">Reset</button>
        <script>for (const type of ['input','change']) document.addEventListener(type,e=>{
          const fields = new FormData(document.getElementById('first'));
          document.getElementById('log').textContent+=type+'='+fields.getAll('seat').join(',')+' ';
        });</script>"#,
    )
    .await;
    let states = |c: &mut Client| {
        c.call("dashdom_controls", json!({"role":"radio"}))["controls"]
            .as_array()
            .unwrap()
            .iter()
            .map(|e| e["checked"].as_bool().unwrap())
            .collect::<Vec<_>>()
    };
    assert_eq!(states(&mut client), [false, true, true, true, true, false]);
    for _ in 0..2 {
        client.call(
            "dashdom_click",
            json!({"target":{"role":"radio","name":"外"}}),
        );
    }
    assert_eq!(states(&mut client), [false, false, true, true, true, true]);
    client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Reset"}}),
    );
    assert_eq!(states(&mut client), [true, false, true, true, true, false]);
    assert_eq!(log(&mut client), "input=on change=on");
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn radio_arrow_order_canceled_click_and_keyboard_focus() {
    let mut client = page(r#"
        <form><input aria-label="From" id="from">
          <input id="a" type="radio" name="r" aria-label="A" checked>
          <input type="radio" name="r" disabled><input type="radio" name="r" hidden>
          <input id="b" type="radio" name="r" aria-label="B">
          <button id="next">Next</button>
        </form>
        <script>const log = document.querySelector('#log');
        for (const t of ['keydown','blur','focusout','focus','focusin','click','input','change','keyup']) {
            for (const el of document.querySelectorAll('input,button')) el.addEventListener(t,e=>{
                if (t==='keydown') log.textContent='';
                log.textContent+=t+'-'+el.id+(t==='click'?'-'+el.checked:'')+' ';
                if(t==='click' && el.id==='b') e.preventDefault();
            });
        }</script>"#).await;
    press(&mut client, "textbox", "From", "Tab");
    press(&mut client, "radio", "A", "ArrowRight");
    assert_eq!(
        log(&mut client),
        "keydown-a blur-a focusout-a focus-b focusin-b click-b-true keyup-b"
    );
    let choices = client.call("dashdom_controls", json!({"role":"radio"}));
    assert_eq!(choices["controls"][0]["checked"], true);
    assert_eq!(choices["controls"][2]["checked"], false);
    assert_eq!(choices["controls"][2]["focused"], true);
    press(&mut client, "radio", "B", "Tab");
    press(&mut client, "button", "Next", "Shift+Tab");
    assert_eq!(
        log(&mut client),
        "keydown-next blur-next focusout-next focus-a focusin-a keyup-a"
    );
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn press_is_revision_guarded_and_space_activates_after_keyup() {
    let mut client = page(r#"
        <button aria-label="Open" onkeyup="document.querySelector('#log').textContent += event.code" onclick="document.querySelector('#log').textContent += 'Click'">Open</button>
        <button disabled>Disabled</button><button>Same</button><button>Same</button>
        <button onkeyup="return false" onclick="document.querySelector('#log').textContent='bad'">Blocked</button>
        <textarea aria-label="Note"></textarea>"#).await;
    let controls = client.call("dashdom_controls", json!({}));
    let mut args = json!({"element_ref":controls["controls"][0]["reference"], "key":"Space", "revision":controls["revision"]});
    client.call("dashdom_press", args.clone());
    assert!(client
        .error("dashdom_press", args.clone())
        .contains("revision"));
    args["key"] = json!("Unrecognized");
    client.error("dashdom_press", args);
    for name in ["Disabled", "Same"] {
        client.error(
            "dashdom_press",
            json!({"key":"Enter","target":{"role":"button","name":name}}),
        );
    }
    press(&mut client, "button", "Blocked", "Space");
    press(&mut client, "textbox", "Note", "Enter");
    let page = client.call("dashdom_snapshot", json!({}));
    assert_eq!(page["elements"][5]["value"], "\n");
    assert_eq!(log(&mut client), "SpaceClick");
    client.finish();
}
