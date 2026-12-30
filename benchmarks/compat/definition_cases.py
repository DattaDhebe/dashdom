"""Promise jobs scheduled during custom element definition and upgrade."""
from web_api_cases import case


def cases():
    yield case("definition-pending", ["ctor", "in", "return", "defined", "ctor-job", "in-job"], """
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
        await Promise.resolve();
        return log;
    """)
    yield case("definition-observed", ["a", "b", "first", "second", "later-a", "later-b", "last"], """
        root.innerHTML = '<x-item title="a"></x-item><x-item title="b"></x-item>';
        const log = [];
        const pending = customElements.whenDefined("x-item");
        pending.then(() => log.push("first"));
        customElements.whenDefined("x-item").then(() => log.push("second"));
        class Item extends HTMLElement {
            static get observedAttributes() { return ["title"]; }
            attributeChangedCallback(name, oldValue, value) {
                log.push(value);
                Promise.resolve().then(() => log.push("later-" + value));
            }
        }
        customElements.define("x-item", Item);
        pending.then(() => log.push("last"));
        await Promise.resolve();
        return log;
    """)
    yield case("definition-nested", ["outer", "inner", "outer-job", "inner-job", "connected-job"], """
        root.innerHTML = "<x-outer></x-outer><x-inner></x-inner>";
        const log = [];
        customElements.whenDefined("x-inner").then(() => log.push("inner-job"));
        customElements.whenDefined("x-outer").then(() => log.push("outer-job"));
        class Inner extends HTMLElement {
            connectedCallback() {
                log.push("inner");
                Promise.resolve().then(() => log.push("connected-job"));
            }
        }
        class Outer extends HTMLElement {
            connectedCallback() {
                log.push("outer");
                customElements.define("x-inner", Inner);
            }
        }
        customElements.define("x-outer", Outer);
        await Promise.resolve();
        return log;
    """)
    yield case("definition-empty", ["before", "defined", "after", "connected"], """
        const log = [];
        Promise.resolve().then(() => log.push("before"));
        customElements.whenDefined("x-empty").then(() => log.push("defined"));
        customElements.define("x-empty", class extends HTMLElement {
            connectedCallback() { Promise.resolve().then(() => log.push("connected")); }
        });
        Promise.resolve().then(() => log.push("after"));
        root.appendChild(document.createElement("x-empty"));
        await Promise.resolve();
        return log;
    """)
