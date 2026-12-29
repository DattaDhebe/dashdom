//! Exercise native select state, script observers and actual GET submission.
use super::Client;
use serde_json::{json, Value};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

async fn page(body: &str, javascript: bool) -> Client {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/", listener.local_addr().unwrap());
    let reply = format!("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\n\r\n<!doctype html><body>{body}");
    tokio::spawn(async move {
        // The second request is the optional native form submission.
        for _ in 0..2 {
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
        }
    });
    let mut client = Client::start(true);
    client.call(
        "dashdom_navigate",
        json!({"url":url,"javascript":javascript}),
    );
    client
}

fn state(client: &mut Client) -> Value {
    let result = client.call(
        "dashdom_extract",
        json!({"selector":"#log","text_only":true}),
    );
    serde_json::from_str(result["texts"][0].as_str().unwrap()).unwrap()
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn option_constructor_and_select_collections_track_reordering_and_form_data() {
    let mut client = page(
        r#"<form><select name="stop"></select></form><output id="log"></output>
        <script>
        const s = document.querySelector('select'), options = s.options;
        const a = new Option("  First    stop  "), b = new Option("東京", "tokyo", false, true);
        b.id = "japan";
        s.add(a);
        const initial = [a.value, a.label, a.selected, s.value, a instanceof Option,
            b instanceof HTMLOptionElement, s instanceof HTMLSelectElement];
        options.add(b, 0);
        s.add(new Option("Last", "z"), 99);
        const inserted = [options === s.options, options.length, s.length, s.selectedIndex,
            b.index, a.index, options.namedItem("japan") === b, s.item(2).text, s.item(99),
            new FormData(s.form).get("stop")];
        s.add(a, b);
        const moved = [a.index, b.index, s.value];
        options.remove(1);
        const removed = [s.value, s.length, b.isConnected];
        options.length = 0;
        document.getElementById('log').textContent = JSON.stringify([
            initial, inserted, moved, removed, [s.length, s.selectedIndex, s.value]
        ]);
        </script>"#,
        true,
    )
    .await;
    assert_eq!(
        state(&mut client),
        json!([
            [
                "First stop",
                "First stop",
                true,
                "First stop",
                true,
                true,
                true
            ],
            [true, 3, 3, 0, 0, 1, true, "Last", null, "tokyo"],
            [0, 1, "tokyo"],
            ["First stop", 2, false],
            [0, -1, ""]
        ])
    );
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn dynamic_multiselect_keeps_default_and_live_selection_distinct() {
    let mut client = page(
        r#"<form><select multiple name="seat"></select></form>
        <output id="log"></output><script>
        const s = document.querySelector('select'), events = [];
        s.oninput = s.onchange = event => events.push(event.type);
        const a = new Option('Bike','b',true), b = new Option('Window','w',false,true);
        const group = document.createElement('optgroup');
        group.appendChild(a);
        s.add(group);
        s.add(b, a);
        const c = new Option('Aisle','a',true,true);
        s.add(c);
        let rejected=0;
        for (const bad of [()=>s.add(document.body),()=>s.add(a,document.body),()=>{s.length=5000}]) {
            try {bad()} catch {rejected++}
        }
        document.getElementById('log').textContent=JSON.stringify([
            [a.defaultSelected,a.selected,b.defaultSelected,b.selected,c.defaultSelected,c.selected],
            b.parentElement === group, [...s.options].map(o=>o.index),
            new FormData(s.form).getAll("seat"), events, rejected
        ]);
        </script>"#,
        true,
    ).await;
    assert_eq!(
        state(&mut client),
        json!([
            [true, false, false, true, true, true],
            true,
            [0, 1, 2],
            ["w", "a"],
            [],
            3
        ])
    );
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn replace_clear_and_script_setters_share_live_state() {
    let mut client = page(
        r##"
        <form><label>Features<select name=features multiple>
          <option selected value=audio>Sound</option>
          <optgroup disabled><option selected value=blocked>Ignored</option></optgroup>
          <option disabled value=off>Disabled</option>
          <option> 東京  駅 </option><option value=video>Picture</option>
        </select></label></form>
        <output id=log></output><button id=edit>Edit</button>
        <script>
        const list = document.querySelector("select"), events = [];
        function record(event) {
            if (event) events.push(event.type);
            document.querySelector("#log").textContent = JSON.stringify([
                list.value, list.selectedIndex, Array.from(list.selectedOptions, o => o.value),
                new FormData(list.form).getAll("features"), events
            ]);
        }
        list.form.oninput = list.form.onchange = record;
        document.querySelector("#edit").onclick = () => {
            list.selectedIndex = 3;
            if (list.value !== "東京 駅" || list.form.options !== undefined) return;
            list.value = "video";
            list.options[0].selected = true;
            list.options[4].selected = false;
            record();
        };
        record();
        </script>"##,
        true,
    )
    .await;
    let target = json!({"role":"listbox","name":"Features"});
    let before = client.call("dashdom_controls", target.clone());
    let control = &before["controls"][0];
    assert_eq!(control["multiple"], true);
    assert_eq!(control["option_count"], 5);
    assert_eq!(control["selected_indices"], json!([0, 1]));
    assert!(!before.to_string().contains("audio"));
    assert_eq!(
        state(&mut client),
        json!(["audio", 0, ["audio", "blocked"], ["audio"], []])
    );
    for value in ["blocked", "off", "absent"] {
        client.error(
            "dashdom_select",
            json!({"target":target,"values":["video",value]}),
        );
    }
    client.error("dashdom_fill", json!({"target":target,"value":"blocked"}));
    assert_eq!(client.call("dashdom_controls", target.clone()), before);
    let changed = client.call(
        "dashdom_select",
        json!({
            "element_ref":control["reference"], "revision":before["revision"],
            "values":["video","東京 駅"], "view":"summary"
        }),
    );
    assert!(changed.get("elements").is_none());
    client.error(
        "dashdom_select",
        json!({"target":target,"values":[],"revision":before["revision"]}),
    );
    let now = client.call("dashdom_controls", target.clone());
    assert_eq!(now["controls"][0]["selected_indices"], json!([3, 4]));
    assert_eq!(now["revision"], changed["revision"]);
    client.call(
        "dashdom_select",
        json!({"target":target,"values":["東京 駅","video"]}),
    );
    assert_eq!(
        state(&mut client),
        json!([
            "東京 駅",
            3,
            ["東京 駅", "video"],
            ["東京 駅", "video"],
            ["input", "change"]
        ])
    );
    client.call("dashdom_select", json!({"target":target,"values":[]}));
    assert_eq!(
        state(&mut client),
        json!(["", -1, [], [], ["input", "change", "input", "change"]])
    );
    client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Edit"}}),
    );
    assert_eq!(
        state(&mut client),
        json!([
            "audio",
            0,
            ["audio"],
            ["audio"],
            ["input", "change", "input", "change"]
        ])
    );
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn focus_handler_cannot_cause_partial_replacement() {
    let mut client = page(
        r#"
        <select multiple aria-label="Pick">
          <option selected>A</option><option>B</option><option>C</option>
        </select>
        <script>
          const list = document.querySelector("select");
          list.addEventListener("focus", () => list.options[2].remove());
          list.oninput = list.onchange = () => { list.selectedIndex = 1; };
        </script>"#,
        true,
    )
    .await;
    let target = json!({"role":"listbox","name":"Pick"});
    client.error(
        "dashdom_select",
        json!({"target":target,"values":["B","C"]}),
    );
    let after = client.call("dashdom_controls", target);
    assert_eq!(after["controls"][0]["option_count"], 2);
    assert_eq!(after["controls"][0]["selected_indices"], json!([0]));
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn static_form_sends_repeated_values_in_document_order() {
    let mut client = page(
        r#"
        <form action="/save">
          <select multiple aria-label="Pick" name=features>
            <option value=b>B</option><option value=a>A</option>
          </select>
          <select name=color aria-label="Color">
            <option disabled>Choose</option><option>red</option><option>blue</option>
          </select>
          <select size=3 name=empty aria-label="Size"><option>none</option></select>
          <button>Save</button>
        </form>"#,
        false,
    )
    .await;
    let color = json!({"role":"combobox","name":"Color"});
    let combo = client.call("dashdom_controls", color.clone());
    assert_eq!(combo["controls"][0]["selected_index"], 1);
    client.error(
        "dashdom_select",
        json!({"target":color,"values":["red","blue"]}),
    );
    client.call("dashdom_fill", json!({"target":color,"value":"blue"}));
    client.call(
        "dashdom_select",
        json!({"target":{"role":"listbox","name":"Pick"},"values":["a","b"]}),
    );
    let saved = client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Save"}}),
    );
    assert!(
        saved["url"]
            .as_str()
            .unwrap()
            .ends_with("/save?features=b&features=a&color=blue"),
        "{saved}"
    );
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn selection_and_discovery_limits_are_independent() {
    let options = "<option selected value='private'>Label</option>".repeat(105);
    let mut client = page(
        &format!("<select multiple aria-label='Many'>{options}</select>"),
        false,
    )
    .await;
    let target = json!({"role":"listbox","name":"Many"});
    let before = client.call("dashdom_controls", target.clone());
    let control = &before["controls"][0];
    assert_eq!(control["selected_count"], 105);
    assert_eq!(control["selected_indices"].as_array().unwrap().len(), 100);
    assert!(!before.to_string().contains("private"));
    client.error(
        "dashdom_select",
        json!({"target":target,"values":vec!["private";101]}),
    );
    client.error(
        "dashdom_select",
        json!({"target":target,"values":["a".repeat(65537)]}),
    );
    assert_eq!(client.call("dashdom_controls", target.clone()), before);
    client.call("dashdom_select", json!({"target":target,"values":[]}));
    let empty = client.call("dashdom_controls", target);
    assert_eq!(empty["controls"][0]["selected_indices"], json!([]));
    client.finish();
}
