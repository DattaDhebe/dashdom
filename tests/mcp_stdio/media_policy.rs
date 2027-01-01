//! Media remains idle while page scripts can handle a denied play request.
use super::{mutation_observers::check, Client};
use serde_json::json;
use std::sync::{Arc, Mutex};
use tokio::{
    io::{AsyncBufReadExt, AsyncWriteExt, BufReader},
    net::TcpListener,
};

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn parsed_created_and_cloned_media_have_typed_idle_state() {
    check(
        r#"
        root.innerHTML = '<video><source src="/movie.webm"></video><audio></audio>';
        const video = root.firstElementChild, sound = root.lastElementChild;
        const copy = video.cloneNode(true), track = new Audio("/welcome.ogg");
        copy.firstElementChild.setAttribute("src", "/other.webm");
        const media = [video, sound, copy, track, document.createElement("video"),
            document.createElement("audio")];
        done([
            media.every((el, i) => el instanceof (i % 2 ? HTMLAudioElement : HTMLVideoElement)),
            media.every(el => el instanceof HTMLMediaElement && el instanceof HTMLElement),
            !(root instanceof HTMLMediaElement),
            video.firstElementChild.getAttribute("src"), copy.firstElementChild.getAttribute("src"),
            track.getAttribute("src"), track.ownerDocument === document,
            HTMLMediaElement.HAVE_NOTHING, HTMLMediaElement.NETWORK_EMPTY,
            media.every(el => el.paused && el.currentTime === 0 &&
                el.readyState === el.HAVE_NOTHING && el.networkState === el.NETWORK_EMPTY),
            video.canPlayType("video/mp4"), sound.canPlayType("audio/ogg"),
            track.canPlayType("application/octet-stream")
        ]);
        "#,
        json!([
            true,
            true,
            true,
            "/movie.webm",
            "/other.webm",
            "/welcome.ogg",
            true,
            0,
            0,
            true,
            "",
            "",
            ""
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn cloning_preserves_media_attributes_without_copying_live_state() {
    check(
        r#"
        const video = document.createElement("video");
        root.append(video);
        const defaults = [video.preload, new Audio().preload, video.muted];
        video.controls = video.autoplay = video.loop = video.playsInline = true;
        video.currentTime = 27;
        video.muted = true;
        const copy = video.cloneNode();
        const values = [...defaults, video.muted, video.defaultMuted, copy.muted,
            ["controls", "autoplay", "loop", "playsinline"].every(name => copy.hasAttribute(name)),
            video.currentTime, copy.currentTime, copy.videoWidth, copy.videoHeight, copy.currentSrc,
            Number.isNaN(copy.duration), failure(() => copy.canPlayType()),
            failure(() => { copy.currentTime = Infinity; })];
        copy.defaultMuted = true;
        video.load();
        done([...values, copy.hasAttribute("muted"), copy.muted, video.currentTime]);
        "#,
        json!([
            "metadata",
            "auto",
            false,
            true,
            false,
            false,
            true,
            27,
            0,
            0,
            0,
            "",
            true,
            "TypeError",
            "TypeError",
            true,
            false,
            27
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn muted_video_and_audio_reject_play_asynchronously_and_stay_paused() {
    check(
        r#"
        const video = document.createElement("video"), sound = new Audio();
        video.muted = true;
        root.append(video, sound);
        let synchronous = true;
        const attempts = [video, sound].map(el => {
            const request = el.play();
            return request.catch(error => [
                request instanceof Promise, synchronous, error instanceof DOMException, error.name,
                el.pause() === undefined, el.load() === undefined,
                el.paused, el.currentTime, el.readyState, el.networkState
            ]);
        });
        synchronous = false;
        Promise.all(attempts).then(done);
        "#,
        json!([
            [
                true,
                false,
                true,
                "NotAllowedError",
                true,
                true,
                true,
                0,
                0,
                0
            ],
            [
                true,
                false,
                true,
                "NotAllowedError",
                true,
                true,
                true,
                0,
                0,
                0
            ]
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn play_after_a_click_falls_back_to_a_transcript_without_loading_media() {
    const PAGE: &str = r#"<!doctype html>
    <video autoplay muted><source src="/source.webm"></video>
    <button>Play</button><output>Waiting</output><p>Idle</p>
    <script>
        const video = document.querySelector("video"), sound = new Audio("/intro.ogg");
        const output = document.querySelector("output"), events = document.querySelector("p");
        for (const el of [video, sound]) {
            for (const name of ["loadedmetadata", "loadeddata", "canplay", "play", "playing", "ended"])
                el.addEventListener(name, event => events.textContent += " " + event.type);
        }
        document.body.append(sound);
        video.src = "/preview.mp4";
        video.load();
        document.querySelector("button").onclick = () => {
            video.play().catch(error => {
                if (error.name !== "NotAllowedError") return;
                fetch("/transcript").then(r => r.text()).then(text => output.textContent = text);
            });
        };
    </script>"#;
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/", listener.local_addr().unwrap());
    let requests = Arc::new(Mutex::new(Vec::new()));
    let log = requests.clone();
    let server = tokio::spawn(async move {
        loop {
            let mut reader = BufReader::new(listener.accept().await.unwrap().0);
            let mut headers = String::new();
            while !headers.ends_with("\r\n\r\n") {
                assert_ne!(reader.read_line(&mut headers).await.unwrap(), 0);
            }
            let path = headers.split_whitespace().nth(1).unwrap();
            log.lock().unwrap().push(path.to_owned());
            let (mime, body) = match path {
                "/" => ("text/html", PAGE),
                "/transcript" => ("text/plain", "Train departs at noon"),
                _ => ("application/octet-stream", ""),
            };
            let reply = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: {mime}\r\nConnection: close\r\n\r\n{body}"
            );
            reader
                .into_inner()
                .write_all(reply.as_bytes())
                .await
                .unwrap();
        }
    });
    let mut client = Client::start(true);
    client.call("dashdom_navigate", json!({"url":url}));
    client.call(
        "dashdom_click",
        json!({"target":{"role":"button","name":"Play"}}),
    );
    client.call(
        "dashdom_wait",
        json!({"selector":"output","text":"Train departs at noon","timeout_ms":3000}),
    );
    client.call("dashdom_wait", json!({"idle_ms":20}));
    let result = client.call(
        "dashdom_extract",
        json!({"selector":"output, p","text_only":true}),
    );
    client.finish();
    server.abort();
    assert_eq!(result["texts"], json!(["Train departs at noon", "Idle"]));
    assert_eq!(*requests.lock().unwrap(), ["/", "/transcript"]);
}
