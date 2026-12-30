"""Autonomous custom element fixtures for the local four-browser runner."""
from web_api_cases import case


def cases():
    yield case("component-upgrade", [True, True, True, False, "init", "hello", "connected"], """
        root.innerHTML = '<x-notice title="hello"></x-notice>';
        const el = root.firstChild, events = [];
        class Notice extends HTMLElement {
            static get observedAttributes() { return ["title"]; }
            constructor() { super(); events.push("init"); }
            attributeChangedCallback(_, old, value) { events.push(value); }
            connectedCallback() { events.push("connected"); }
        }
        customElements.define("x-notice", Notice);
        return [el === root.firstChild, el instanceof Notice, el instanceof HTMLElement,
                root instanceof Notice, ...events];
    """)
    yield case("component-registry", [True, True, True, True, "SyntaxError", "NotSupportedError",
                                      "NotSupportedError", "SyntaxError", "TypeError"], """
        const p = customElements.whenDefined("a-card");
        class Card extends HTMLElement {}
        class Other extends HTMLElement {}
        const same = p === customElements.whenDefined("a-card");
        customElements.define("a-card", Card);
        return [same, await p === Card, customElements.get("a-card") === Card,
            await customElements.whenDefined("a-card") === Card,
            await rejected(customElements.whenDefined("invalid")),
            thrown(() => customElements.define("a-card", Other)),
            thrown(() => customElements.define("x-card", Card)),
            thrown(() => customElements.define("font-face", Other)),
            thrown(() => new Other())];
    """)
    yield case("component-attributes", [["data-state", None, "open", None],
                                        ["data-state", "open", "open", None],
                                        ["data-state", "open", None, None]], """
        const events = [];
        class Menu extends HTMLElement {
            static get observedAttributes() { return ["data-state"]; }
            attributeChangedCallback(...args) { events.push(args); }
        }
        customElements.define("x-menu", Menu);
        const el = document.createElement("x-menu");
        el.setAttribute("other", "ignore");
        el.setAttribute("DATA-STATE", "open");
        el.setAttribute("data-state", "open");
        el.removeAttribute("data-state");
        el.removeAttribute("data-state");
        return events;
    """)
    yield case("component-move", ["new", "in", "out", "in", "out", True], """
        const events = [];
        class Counter extends HTMLElement {
            constructor() { super(); events.push("new"); }
            connectedCallback() { events.push("in"); }
            disconnectedCallback() { events.push("out"); }
        }
        customElements.define("x-counter", Counter);
        const el = new Counter();
        left.appendChild(el);
        right.append(el);
        right.replaceChildren();
        return [...events, el.localName === "x-counter" && !el.isConnected];
    """)
    yield case("component-fragment", [False, True, "init", "in", "out"], """
        const fragment = document.createDocumentFragment(), events = [];
        const el = document.createElement("x-row");
        fragment.append(el);
        class Row extends HTMLElement {
            constructor() { super(); events.push("init"); }
            connectedCallback() { events.push("in"); }
            disconnectedCallback() { events.push("out"); }
        }
        customElements.define("x-row", Row);
        const before = el instanceof Row;
        customElements.upgrade(fragment);
        customElements.upgrade(fragment);
        root.append(fragment);
        root.textContent = "";
        return [before, el instanceof Row, ...events];
    """)
    yield case("component-shadow", ["inner", "drop", "inner", True, True], """
        const host = document.createElement("div"), events = [];
        const tree = host.attachShadow({mode:"closed"});
        tree.innerHTML = "<x-label></x-label>";
        root.append(host);
        class Label extends HTMLElement {
            connectedCallback() { events.push("inner"); }
            disconnectedCallback() { events.push("drop"); }
        }
        customElements.define("x-label", Label);
        host.replaceChildren();
        host.remove();
        root.append(host);
        return [...events, tree.firstChild instanceof Label, host.shadowRoot === null];
    """)
    yield case("component-template", [False, True, True, "panel"], """
        const tpl = document.createElement("template");
        root.append(tpl);
        tpl.innerHTML = "<x-panel></x-panel>";
        class Panel extends HTMLElement {
            connectedCallback() { this.attachShadow({mode:"open"}).textContent = "panel"; }
        }
        customElements.define("x-panel", Panel);
        const orig = tpl.content.firstChild, copy = orig.cloneNode(true);
        root.append(copy);
        return [orig instanceof Panel, copy instanceof Panel, copy.isConnected, copy.shadowRoot.textContent];
    """)
    yield case("component-html", ["new","in","out","new","in","new","in","out","out"], """
        const events = [];
        class News extends HTMLElement {
            constructor() { super(); events.push("new"); }
            connectedCallback() { events.push("in"); }
            disconnectedCallback() { events.push("out"); }
        }
        customElements.define("x-news", News);
        root.innerHTML = "<x-news></x-news>";
        root.innerHTML = "<x-news></x-news>";
        root.insertAdjacentHTML("beforeend", "<x-news></x-news>");
        root.innerHTML = "";
        return events;
    """)
