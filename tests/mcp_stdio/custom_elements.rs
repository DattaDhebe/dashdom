//! Exercise browser state, real DOM edits and lifecycle ordering over MCP.
use super::mutation_observers::check;
use serde_json::json;

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn reactions_precede_mutation_delivery_and_preserve_existing_references() {
    check(
        r#"
        root.innerHTML = '<x-alert data-level="info"></x-alert>';
        const el = root.firstChild, log = [];
        el.addEventListener("ready", () => log.push("listener"));
        new MutationObserver(records => {
            log.push(...records.map(r => r.oldValue));
            done(log);
        }).observe(el, {attributes:true, attributeOldValue:true});
        class Notice extends HTMLElement {
            static get observedAttributes() { return ["data-level"]; }
            constructor() { super(); log.push(this === el); }
            connectedCallback() { this.dispatchEvent(new Event("ready")); }
            disconnectedCallback() { log.push("removed"); }
            attributeChangedCallback(name, old, value) { log.push(value); }
        }
        customElements.define("x-alert", Notice);
        el.dataset.level = "error";
        log.push(el instanceof Notice, root instanceof Notice, customElements.getName(Notice));
        root.textContent = "clear";
        "#,
        json!([true, "info", "listener", "error", true, false, "x-alert", "removed", "info"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn failed_constructors_and_mutations_do_not_duplicate_reactions() {
    check(
        r#"
        const log = [];
        root.innerHTML = "<x-item></x-item><x-item></x-item>";
        const first = root.firstChild;
        class Item extends HTMLElement {
            constructor() {
                super();
                log.push("ctor");
                if (this === first) throw new Error("incomplete");
            }
            connectedCallback() { log.push("connected"); }
            disconnectedCallback() { log.push("removed"); }
        }
        customElements.define("x-item", Item);
        customElements.upgrade(root);
        log.push(failure(() => root.lastChild.appendChild(root)));
        root.replaceChildren();
        done(log);
        "#,
        json!([
            "ctor",
            "ctor",
            "connected",
            "HierarchyRequestError",
            "removed"
        ]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn definition_limits_and_document_local_registry() {
    check(
        r#"
        class Many extends HTMLElement {
            static get observedAttributes() { return Array(65).fill("foo"); }
            attributeChangedCallback() {}
        }
        const log = [failure(() => customElements.define("x-many", Many)),
            customElements.get("x-many") === undefined,
            failure(() => customElements.define("x-bad", class extends HTMLElement {}, {extends:"button"}))];
        for (let i=0;i<256;i++) customElements.define("x-a"+i, class extends HTMLElement {});
        log.push(failure(() => customElements.define("x-extra", class extends HTMLElement {})));
        done(log);
        "#,
        json!(["RangeError", true, "NotSupportedError", "RangeError"]),
    )
    .await;
}

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
async fn pending_definition_handlers_run_before_upgrade_promise_jobs() {
    check(
        r#"
        root.innerHTML = "<x-item></x-item>";
        const log = [];
        customElements.whenDefined("x-item").then(() => log.push("defined"));
        class Item extends HTMLElement {
            constructor() {
                super();
                log.push("ctor");
                Promise.resolve().then(() => log.push("ctor-job"));
            }
            connectedCallback() {
                log.push("in");
                Promise.resolve().then(() => log.push("in-job"));
            }
        }
        customElements.define("x-item", Item);
        log.push("return");
        Promise.resolve().then(() => done(log));
        "#,
        json!(["ctor", "in", "return", "defined", "ctor-job", "in-job"]),
    )
    .await;
}
