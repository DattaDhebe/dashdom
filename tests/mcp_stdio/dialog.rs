//! Native page controls, modal state and deferred events over MCP.
use super::{keyboard::page, mutation_observers::check};
use serde_json::json;

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn dialog_open_modes_and_values_follow_connection_and_attribute_changes() {
    check(
        r#"
        const dialog = document.createElement("dialog");
        const seen = [dialog instanceof HTMLDialogElement, dialog instanceof HTMLElement,
            failure(() => new HTMLDialogElement()), dialog.open, dialog.returnValue, dialog.closedBy,
            failure(() => dialog.showModal())];
        dialog.show();
        dialog.requestClose("detached");
        seen.push(dialog.open, dialog.returnValue, failure(() => dialog.show()),
            failure(() => dialog.showModal()));
        dialog.close(12);
        root.append(dialog);
        dialog.open = true;
        seen.push(dialog.getAttribute("open"), dialog.returnValue, failure(() => dialog.showModal()));
        dialog.close(undefined);
        dialog.close("ignored");
        seen.push(dialog.open, dialog.returnValue);
        dialog.showModal();
        seen.push(dialog.closedBy, failure(() => dialog.showModal()), failure(() => dialog.show()));
        dialog.closedBy = "ANY";
        seen.push(dialog.closedBy, dialog.getAttribute("closedby"));
        dialog.close(null);
        const copy = dialog.cloneNode();
        seen.push(dialog.returnValue, copy instanceof HTMLDialogElement, copy.returnValue);
        done(seen);
        "#,
        json!([
            true, true, "TypeError", false, "", "none", "InvalidStateError",
            true, "", "none", "InvalidStateError",
            "", "12", "InvalidStateError", false, "12",
            "closerequest", "none", "InvalidStateError", "any", "ANY", "null", true, ""
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn dialogs_focus_eligible_controls_and_restore_only_when_appropriate() {
    check(
        r#"
        root.innerHTML = '<button id="open">Open</button><dialog><button disabled>Skip</button>' +
            '<button id="first">First</button><input autofocus id="chosen"></dialog>' +
            '<button id="other">Other</button>';
        const opener = root.firstElementChild, dialog = root.querySelector("dialog");
        const seen = [], focus = () => seen.push(document.activeElement.id);
        opener.focus();
        dialog.showModal();
        focus();
        dialog.close();
        focus();
        dialog.querySelector("input").removeAttribute("autofocus");
        dialog.show();
        focus();
        root.lastElementChild.focus();
        dialog.close();
        focus();
        dialog.replaceChildren();
        dialog.showModal();
        seen.push(document.activeElement === dialog);
        dialog.close();
        focus();
        done(seen);
        "#,
        json!(["chosen", "open", "first", "other", true, "other"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn request_close_preserves_a_reopened_dialog_and_respects_inert_documents() {
    check(
        r#"
        const parsed = new DOMParser().parseFromString('<dialog open>Route</dialog>', "text/html");
        const dialog = parsed.querySelector("dialog");
        let cancels = 0;
        dialog.addEventListener("cancel", () => ++cancels);
        dialog.requestClose("inert");
        const seen = [dialog.open, cancels];
        dialog.open = false;
        seen.push(failure(() => dialog.showModal()));
        root.append(dialog);
        dialog.showModal();
        dialog.addEventListener("cancel", () => {
            dialog.close("inside");
            dialog.show();
        }, {once:true});
        dialog.requestClose("outside");
        seen.push(dialog.open, dialog.returnValue, cancels);
        dialog.requestClose("confirmed");
        seen.push(dialog.open, dialog.returnValue, cancels);
        done(seen);
        "#,
        json!([
            true,
            0,
            "InvalidStateError",
            true,
            "inside",
            1,
            false,
            "confirmed",
            2
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn dialog_submit_uses_the_successful_submitter_without_navigation() {
    check(
        r#"
        root.innerHTML = '<dialog><form method="dialog"><button type="submit" value="G24">' +
            'Confirm</button></form></dialog>';
        const dialog = root.querySelector("dialog"), form = dialog.querySelector("form");
        const button = form.querySelector("button"), address = location.href;
        let cancels = 0;
        dialog.oncancel = () => ++cancels;
        dialog.showModal();
        form.addEventListener("submit", e => e.preventDefault(), {once:true});
        button.click();
        const seen = [dialog.open, dialog.returnValue];
        button.click();
        done([...seen, dialog.open, dialog.returnValue, cancels, location.href === address]);
        "#,
        json!([true, "", false, "G24", 0, true]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn dialog_events_respect_cancellation_and_run_after_the_microtask_checkpoint() {
    let mut client = page(
        r#"<dialog closedby="none"></dialog><script>
        const dialog = document.querySelector("dialog"), log = document.getElementById("log");
        const seen = [];
        let toggled, closed;
        function finish() {
            if (!toggled || !closed) return;
            log.textContent = JSON.stringify([seen, toggled, closed]);
            log.setAttribute("data-ready", "");
        }
        dialog.addEventListener("beforetoggle", event => {
            seen.push([event.oldState, event.newState, event.cancelable, event.source === null]);
            if (seen.length === 1) event.preventDefault();
        });
        dialog.addEventListener("toggle", event => {
            toggled = [event.oldState, event.newState, event.cancelable, event.bubbles];
            finish();
        });
        dialog.onclose = event => {
            closed = [event.cancelable, event.bubbles, event.target === dialog, dialog.returnValue];
            finish();
        };
        dialog.showModal();
        seen.push(dialog.open);
        dialog.showModal();
        dialog.addEventListener("cancel", event => {
            seen.push([event.cancelable, event.bubbles, dialog.open]);
            event.preventDefault();
        }, {once:true});
        dialog.requestClose("stay");
        seen.push(dialog.open, dialog.returnValue);
        dialog.requestClose("G24");
        seen.push(dialog.open, dialog.returnValue, !!closed, !!toggled);
        Promise.resolve().then(() => seen.push("microtask", !!closed, !!toggled));
        </script>"#,
    )
    .await;
    client.call(
        "dashdom_wait",
        json!({"selector":"#log[data-ready]","timeout_ms":3000}),
    );
    let output = client.call(
        "dashdom_extract",
        json!({"selector":"#log","text_only":true}),
    );
    client.finish();
    let actual: serde_json::Value =
        serde_json::from_str(output["texts"][0].as_str().unwrap()).unwrap();
    assert_eq!(
        actual,
        json!([
            [
                ["closed", "open", true, true],
                false,
                ["closed", "open", true, true],
                [true, false, true],
                true,
                "",
                ["open", "closed", false, true],
                false,
                "G24",
                false,
                false,
                "microtask",
                false,
                false
            ],
            ["closed", "closed", false, false],
            [false, false, true, "G24"]
        ])
    );
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn modal_limits_agent_actions_to_the_top_dialog_and_restores_them_on_escape() {
    let mut client = page(
        r##"
        <button id="open">Start</button><button id="base">Confirm</button>
        <dialog id="first"><button>Continue</button><button>Confirm</button></dialog>
        <dialog id="next"><button>Confirm</button></dialog>
        <script>
        const first = document.querySelector("#first"), next = document.querySelector("#next");
        const log = document.getElementById("log");
        document.querySelector("#open").onclick = () => first.showModal();
        first.firstElementChild.onclick = () => next.showModal();
        first.lastElementChild.onclick = () => log.textContent += "first";
        next.firstElementChild.onclick = () => log.textContent += "next";
        document.querySelector("#base").onclick = () => log.textContent += "base";
        next.oncancel = ev => { ev.preventDefault(); next.oncancel = null; };
        </script>"##,
    )
    .await;
    let buttons = || json!({"role":"button"});
    let click = |name: &str| json!({"target":{"role":"button","name":name}});
    let escape = || json!({"target":{"role":"button","name":"Confirm"},"key":"Escape"});
    let snapshot = client.call("dashdom_snapshot", json!({}));
    assert_eq!(snapshot["elements"].as_array().unwrap().len(), 2);
    assert!(!snapshot["text"].as_str().unwrap().contains("Continue"));
    let start = client.call("dashdom_controls", buttons());
    assert_eq!(start["controls"].as_array().unwrap().len(), 2);
    let background = json!({"element_ref":start["controls"][1]["reference"]});
    client.call("dashdom_click", click("Start"));
    client.error("dashdom_click", background.clone());
    client.call("dashdom_click", click("Continue"));
    client.call("dashdom_press", escape());
    assert_eq!(
        client.call("dashdom_controls", buttons())["controls"]
            .as_array()
            .unwrap()
            .len(),
        1
    );
    client.call("dashdom_click", click("Confirm"));
    client.call("dashdom_press", escape());
    client.call("dashdom_click", click("Confirm"));
    client.call("dashdom_press", escape());
    client.call("dashdom_click", background);
    let log = client.call(
        "dashdom_extract",
        json!({"selector":"#log","text_only":true}),
    );
    assert_eq!(log["texts"][0], "nextfirstbase");
    client.finish();
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn removing_the_modal_subtree_or_open_attribute_releases_the_background() {
    check(
        r#"
        root.innerHTML = '<button>Start</button><section><dialog><input></dialog></section>';
        const opener = root.firstElementChild, section = root.lastElementChild;
        const modal = section.firstElementChild, seen = [];
        function sample() {
            opener.focus();
            seen.push(document.activeElement === opener, modal.open, modal.closedBy);
        }
        modal.showModal();
        sample();
        section.remove();
        root.append(section);
        sample();
        modal.close();
        modal.showModal();
        modal.removeAttribute("open");
        sample();
        modal.showModal();
        section.replaceChildren();
        sample();
        done(seen);
    "#,
        json!([
            false,
            true,
            "closerequest",
            true,
            true,
            "none",
            true,
            false,
            "none",
            true,
            true,
            "none"
        ]),
    )
    .await;
}
