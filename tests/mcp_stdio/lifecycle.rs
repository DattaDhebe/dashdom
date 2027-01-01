//! Exercise readiness, late scripts and content published by an idle callback.

use super::{keyboard::page, Client};
use serde_json::json;
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

async fn read_log(html: &str) -> String {
    let mut client = page(html).await;
    let log = client.call(
        "dashdom_extract",
        json!({"selector":"#log","text_only":true}),
    );
    client.finish();
    log["texts"][0].as_str().unwrap().to_owned()
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn window_ids_resolve_in_a_microtask_without_replacing_globals() {
    let text = read_log(
        r#"<button id="launch"><span id="counter"></span></button>
        <div id="document"></div><div id="fetch"></div><div id="constructor"></div>
        <div id="localValue"></div><div id="declared"></div>
        <script>
        const localValue = 42;
        var declared;
        queueMicrotask(() => {
            let missing = false;
            try { absentGlobal; } catch (e) { missing = e instanceof ReferenceError; }
            const el = document.getElementById("counter");
            const same = counter === el && launch.firstChild === el && !Object.hasOwn(window, "counter");
            window.counter = 23;
            const assigned = counter === 23 && Object.hasOwn(window, "counter");
            delete window.counter;
            counter.textContent = 0;
            const ok = same && assigned && missing && typeof fetch === "function" && constructor === Object &&
                localValue === 42 && window.localValue.id === "localValue" && declared === undefined;
            document.querySelector("output").textContent = ok ? el.textContent : "wrong";
        });
        </script>"#,
    )
    .await;
    assert_eq!(text, "0");
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn window_ids_track_unique_light_tree_elements_through_mutations() {
    let text = read_log(
        r#"<div id="root"><span id="startName"></span></div>
        <template><b id="insideTemplate"></b></template><svg id="foreignSvg"></svg>
        <script>
        const values = [];
        const el = startName;
        el.id = "renamed";
        values.push(!("startName" in window), renamed === el);
        const copy = el.cloneNode();
        root.append(copy);
        values.push(!("renamed" in window));
        copy.remove();
        values.push(renamed === el);
        const shadow = root.attachShadow({mode:"closed"});
        shadow.appendChild(el);
        values.push(!("renamed" in window), !("insideTemplate" in window), !("foreignSvg" in window));
        root.innerHTML = '<i id="injected"></i>';
        values.push(injected === root.firstElementChild);
        root.textContent = "";
        values.push(!("injected" in window));
        document.querySelector("output").textContent = values.map(Number).join("");
        </script>"#,
    )
    .await;
    assert_eq!(text, "111111111");
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn optional_bindings_respect_page_overrides_and_deletions_on_first_use() {
    super::mutation_observers::check(
        r#"
        const replaced = ["TreeWalker", "HTMLIFrameElement", "HTMLDialogElement",
            "HTMLAudioElement", "CSS", "MediaQueryList"];
        const removed = ["NodeFilter", "ToggleEvent", "HTMLVideoElement", "MediaQueryListEvent"];
        const substitute = function PageType() { throw Error("unexpected constructor"); };
        for (const name of replaced) window[name] = substitute;
        for (const name of removed) delete window[name];
        const walker = document.createTreeWalker(root, 1, el => el === left ? 2 : 1);
        const frame = document.createElement("iframe"), dialog = document.createElement("dialog");
        root.append(frame, dialog);
        let toggle;
        dialog.addEventListener("beforetoggle", e => { toggle = [e.oldState, e.newState]; });
        dialog.show();
        const audio = new Audio(), video = document.createElement("video");
        const query = matchMedia("screen"), style = getComputedStyle(left);
        left.style.color = '#123';
        done([walker.nextNode() === right, frame.contentWindow.document === frame.contentDocument,
            dialog.open, toggle, audio instanceof HTMLMediaElement, audio instanceof Audio,
            video instanceof HTMLMediaElement, query.matches, style.color,
            replaced.every(name => window[name] === substitute),
            removed.every(name => !(name in window))]);
        "#,
        json!([
            true,
            true,
            true,
            ["closed", "open"],
            true,
            true,
            true,
            true,
            "rgb(17, 34, 51)",
            true,
            true
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn optional_bindings_keep_identity_and_microtask_order_during_first_access() {
    super::mutation_observers::check(
        r#"
        const order = [];
        Promise.resolve().then(() => {
            order.push("enter");
            const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
            const frame = document.createElement("iframe"), dialog = document.createElement("dialog");
            const audio = new Audio(), video = document.createElement("video");
            const list = matchMedia("print"), css = CSS;
            const event = new MediaQueryListEvent("change", {matches:true});
            const before = new ToggleEvent("beforetoggle", {newState:"open"});
            order.push("leave");
            queueMicrotask(() => done([order, walker instanceof TreeWalker,
                frame instanceof HTMLIFrameElement, dialog instanceof HTMLDialogElement,
                before instanceof ToggleEvent, audio instanceof HTMLAudioElement,
                video instanceof HTMLVideoElement, list instanceof MediaQueryList,
                event instanceof MediaQueryListEvent, css === CSS, css.escape("a b")]));
        });
        queueMicrotask(() => order.push("next"));
        "#,
        json!([["enter", "leave", "next"], true, true, true, true, true, true, true, true, true, "a\\ b"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn desktop_media_queries_select_the_expected_navigation_and_theme() {
    let log = read_log(r#"<script>
        const yes = ["", "screen", "not print", "only screen and (min-width:60em)",
            "print, screen and (orientation: landscape)", "(width:1280px) and (height:720px)",
            "(resolution:96dpi)", "(40em <= width < 90rem)", "(720px = height)",
            "(aspect-ratio:16/9)", "(color: 8)", "(prefers-color-scheme:light)",
            "(hover) and (pointer:fine)", "(forced-colors:none)", "(display-mode:browser)",
            "(scripting:enabled)", "(unknown) or (color)", "not ((width < 960px) or (monochrome))",
            "invalid syntax, (prefers-reduced-motion:no-preference)"];
        const no = ["print", "not all", "not (unknown)", "not (width:invalid)",
            "(width > 1280px)", "(max-width:79em)", "(resolution:2dppx)",
            "(color-gamut:p3)", "(prefers-color-scheme:dark)", "(prefers-reduced-motion)",
            "not (color) and (width)", "(width) or (height) and (color)", "(orientation:portrait)",
            "(width <= 1280px < 2000px)", "(1px < width > 2px)", "screen and nonsense"];
        const errors = yes.filter(q => !window.matchMedia(q).matches)
            .concat(no.filter(q => matchMedia(q).matches));
        const summary = [innerWidth, innerHeight, devicePixelRatio, screen.colorDepth,
            matchMedia("SCREEN AND (min-width:60em)").media, matchMedia("invalid syntax").media];
        document.querySelector("output").textContent = errors.length ? JSON.stringify(errors) : summary.join(" ");
        </script>"#).await;
    assert_eq!(log, "1280 720 1 24 screen and (min-width: 60em) not all");
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn media_query_list_listeners_are_local_and_synthetic_changes_do_not_resize() {
    let log = read_log(r#"<script>
        const list = matchMedia("(max-width: 600px)"), other = matchMedia(list.media);
        const seen = [list instanceof MediaQueryList, list instanceof EventTarget, list !== other];
        const callback = e => seen.push(e.target === list && e.currentTarget === list && e instanceof Event);
        list.onchange = e => seen.push(e.matches && e.media === list.media);
        list.addListener(callback);
        list.addEventListener("change", callback);
        list.addEventListener("change", () => seen.push("once"), {once:true});
        other.addListener(() => seen.push("wrong list"));
        const event = new MediaQueryListEvent("change", {matches:true, media:list.media});
        list.dispatchEvent(event);
        list.removeListener(callback);
        list.dispatchEvent(event);
        seen.push(list.matches, innerWidth);
        try { new MediaQueryList(); } catch(e) { seen.push(e.name); }
        document.querySelector("output").textContent = seen.join(" ");
        </script>"#).await;
    assert_eq!(
        log,
        "true true true true true once true false 1280 TypeError"
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn media_query_parser_bounds_input_and_nesting() {
    let log = read_log(r#"<script>
        const deep = "(".repeat(256) + "width" + ")".repeat(256);
        const queries = [deep, "screen" + " ".repeat(4096), "(invalid, screen)", "screen"];
        document.querySelector("output").textContent = queries.map(q => matchMedia(q).matches).join(" ");
        </script>"#).await;
    assert_eq!(log, "false false false true");
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn computed_style_reads_track_live_content_without_mutating_inline_style() {
    let log = read_log(
        r#"<article style="color:#123;visibility:hidden;--theme:day"><p>Train</p></article>
        <main style="color:#112244;--theme:night"></main><script>
        const el = document.querySelector("p"), style = getComputedStyle(el);
        const seen = [document.compatMode, document.scrollingElement === document.documentElement,
            style.display, style.visibility, style.color, style.getPropertyValue("--theme")];
        document.querySelector("main").appendChild(el);
        el.style.backgroundColor = '#def';
        seen.push(style.getPropertyValue("background-color"), style.color, style.visibility,
            style.getPropertyValue("--theme"));
        try { style.backgroundColor = "black"; } catch(e) { seen.push(e.name); }
        try { style.removeProperty("background-color"); } catch(e) { seen.push(e.name); }
        seen.push(style.backgroundColor);
        el.hidden = true;
        seen.push(style.display);
        el.remove();
        seen.push(style.display === "");
        document.querySelector("output").textContent = seen.join(" ");
        </script>"#,
    )
    .await;
    assert_eq!(
        log,
        "CSS1Compat true block hidden rgb(17, 34, 51) day rgb(221, 238, 255) rgb(17, 34, 68) visible night NoModificationAllowedError NoModificationAllowedError rgb(221, 238, 255) none true"
    );
}

const PAGE: &str = r#"<main></main><output></output><script>
const trace = [document.readyState];
if (!document.hidden && !document.prerendering) trace.push(document.visibilityState);
document.addEventListener("readystatechange", () => trace.push(document.readyState));
window.addEventListener("error", () => trace.push("window-error"));
document.addEventListener("DOMContentLoaded", () => {
    trace.push("parsed");
    queueMicrotask(() => {
        trace.push("microtask");
        const script = document.createElement("script");
        script.src = "/throw.js";
        script.onload = () => {
            trace.push("chunk-load");
            const missing = document.createElement("script");
            missing.src = "/missing.js";
            missing.onerror = () => trace.push("missing-" + document.readyState);
            document.head.append(missing);
        };
        document.head.append(script);
    });
});
window.addEventListener("load", event => {
    if (event.currentTarget === window && event.target === document) trace.push("window-load");
});
window.addEventListener("pageshow", event => {
    if (event instanceof PageTransitionEvent && !event.persisted) trace.push("shown");
    const cancelled = requestIdleCallback(() => trace.push("unexpected"));
    cancelIdleCallback(cancelled);
    requestIdleCallback(async deadline => {
        if (deadline instanceof IdleDeadline && typeof deadline.didTimeout === "boolean" &&
            deadline.timeRemaining() >= 0 && deadline.timeRemaining() <= 50) trace.push("idle");
        document.querySelector("output").textContent = trace.join(" ");
        const response = await fetch("/departures");
        document.querySelector("main").textContent = await response.text();
    }, {timeout:100});
});
</script>"#;

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn lifecycle_waits_for_chunks_then_exposes_idle_content() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let server = tokio::spawn(async move {
        for (path, status, mime, body) in [
            ("/", "200 OK", "text/html", PAGE),
            (
                "/throw.js",
                "200 OK",
                "text/javascript",
                "trace.push('chunk'); throw new Error('private');",
            ),
            ("/missing.js", "404 Not Found", "text/plain", ""),
            (
                "/departures",
                "200 OK",
                "text/plain",
                "G24 departs at 10:25",
            ),
        ] {
            let (socket, _) = listener.accept().await.unwrap();
            let mut reader = BufReader::new(socket);
            let mut headers = String::new();
            while !headers.ends_with("\r\n\r\n") {
                assert_ne!(reader.read_line(&mut headers).await.unwrap(), 0);
            }
            assert_eq!(headers.split_whitespace().nth(1), Some(path));
            let reply = format!(
                "HTTP/1.1 {status}\r\nContent-Type: {mime}\r\nConnection: close\r\n\r\n{body}"
            );
            reader
                .into_inner()
                .write_all(reply.as_bytes())
                .await
                .unwrap();
        }
    });
    let mut client = Client::start(true);
    client.call("dashdom_navigate", json!({"url":base}));
    client.call(
        "dashdom_wait",
        json!({"selector":"main", "text":"G24 departs", "timeout_ms":3000}),
    );
    let content = client.call(
        "dashdom_extract",
        json!({"selector":"main, output","text_only":true}),
    );
    assert_eq!(content["texts"], json!([
        "G24 departs at 10:25",
        "loading visible interactive parsed microtask chunk window-error chunk-load missing-interactive complete window-load shown idle"
    ]));
    client.finish();
    server.await.unwrap();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn embedded_root_properties_are_live_inherited_and_document_local() {
    let log = read_log(
        r##"<style>html {--size: 1rem} :root {--size: 2rem}</style>
        <style id="rules">:root {--size: 3rem}</style>
        <p id="probe">Status</p><div id="host"></div>
        <script>
        const html = document.documentElement, rules = document.querySelector("#rules");
        const probe = document.querySelector("#probe");
        const retained = getComputedStyle(probe);
        const size = () => retained.getPropertyValue("--size");
        const seen = [size(), html.style.getPropertyValue("--size") === ""];
        rules.textContent = ":root{--size:4rem}";
        seen.push(size());
        html.style.setProperty("--size", "5rem");
        seen.push(size());
        rules.textContent = ":root{--size:6rem !important}";
        seen.push(size());
        html.style.setProperty("--size", "7rem", "IMPORTANT");
        html.style.setProperty("--size", "invalid", "no");
        seen.push(size(), html.style.getPropertyPriority("--size"), html.style.getPropertyValue("--size"));
        html.setAttribute("style","--size:7rem ! important;--size:9rem");
        seen.push(size());
        probe.style.setProperty("--size","8rem");
        seen.push(size());
        probe.style.setProperty("--size","INITIAL");
        seen.push(size() === "");
        probe.setAttribute("style","--size: ;");
        seen.push(size() === "");
        probe.style.removeProperty("--size");
        html.removeAttribute("style");
        rules.media = "print";
        if (!(rules instanceof HTMLStyleElement) || rules.getAttribute("media") !== "print") throw Error("media");
        seen.push(size());
        rules.removeAttribute("media");
        seen.push(size());
        rules.remove();
        seen.push(size());
        const root = document.querySelector("#host").attachShadow({mode:"open"});
        const slot = document.createElement("slot");
        slot.style.setProperty("--size","9rem");
        root.appendChild(slot);
        document.querySelector("#host").appendChild(probe);
        seen.push(size());
        slot.remove();
        document.body.appendChild(probe);
        root.appendChild(rules);
        seen.push(size());
        document.body.appendChild(rules);
        seen.push(size());
        probe.remove();
        seen.push(size() === "");
        document.querySelector("output").textContent = seen.join(" ");
        </script>"##,
    )
    .await;
    assert_eq!(
        log,
        "3rem true 4rem 5rem 6rem 7rem important 7rem 7rem 8rem true true 2rem 6rem 2rem 9rem 2rem 6rem true"
    );
}
