"""Declarative shadow trees parsed from initial HTML, with one script outside the hosts."""
from web_api_cases import case


def cases():
    yield case("declarative-booking", ["Kyoto", "3 seats", "2 seats", True, True], """
        const tree = left.shadowRoot, button = tree.querySelector("button");
        const seats = tree.querySelector("strong"), initial = seats.textContent;
        let target;
        left.addEventListener("click", event => { target = event.target; });
        button.addEventListener("click", () => {
            seats.textContent = (parseInt(seats.textContent, 10) - 1) + " seats";
        });
        button.click();
        return [tree.querySelector("h2").textContent, initial, seats.textContent,
                target === left, document.querySelector("button") === null];
    """, markup='<article><template shadowrootmode="open"><h2>Kyoto</h2>'
                '<strong>3 seats</strong><button type="button">Reserve</button></template></article>')

    yield case("declarative-scope", ["open", True, True, "Inside", "Outside", "Outside", 0, True], """
        const tree = left.shadowRoot, inside = tree.getElementById("stop");
        return [tree.mode, tree instanceof ShadowRoot, tree.host === left,
                inside.textContent, document.getElementById("stop").textContent, left.textContent,
                left.querySelectorAll("template").length, !left.innerHTML.includes("Inside")];
    """, markup='<div><template shadowrootmode="open"><b id="stop">Inside</b></template>'
                '<b id="stop">Outside</b></div>')

    yield case("declarative-slots", ["G24", "North", True, 0, "Next", ["North", "G24"], True], """
        const tree = left.shadowRoot, [route, body] = tree.querySelectorAll("slot");
        const badge = left.querySelector("b");
        const initial = [route.assignedElements()[0].textContent, body.assignedNodes()[0].data,
                         badge.assignedSlot === route];
        badge.slot = "";
        return [...initial, route.assignedNodes().length, route.assignedNodes({flatten:true})[0].data,
                body.assignedNodes().map(item => item.textContent), badge.assignedSlot === body];
    """, markup='<section><template shadowrootmode="open"><slot name="line">Next</slot>'
                '<slot></slot></template>North<b slot="line">G24</b></section>')

    yield case("declarative-nested", ["Osaka", "09:20", True, True, True, True], """
        const outer = left.shadowRoot, host = outer.querySelector("x-departure");
        const inner = host.shadowRoot, time = inner.querySelector("time");
        return [inner.querySelector("slot").assignedNodes()[0].textContent, time.textContent,
                host.getRootNode() === outer, time.getRootNode() === inner,
                time.getRootNode({composed:true}) === document, outer.querySelector("time") === null];
    """, markup='<x-board><template shadowrootmode="open"><x-departure>'
                '<template shadowrootmode="open"><slot></slot><time>09:20</time></template>'
                '<span>Osaka</span></x-departure></template></x-board>')

    yield case("declarative-closed", [True, True, True, "NotSupportedError", "closed", 0, True], """
        const hidden = [left.shadowRoot === null, !document.querySelector("#fare"),
                        left.firstChild.assignedSlot === null];
        const mismatch = thrown(() => left.attachShadow({mode:"open"}));
        const tree = left.attachShadow({mode:"closed"});
        return [...hidden, mismatch, tree.mode, tree.childNodes.length, left.shadowRoot === null];
    """, markup='<div><template shadowrootmode="closed"><b id="fare">Economy</b>'
                '<slot></slot></template><i>Ticket</i></div>')

    yield case("declarative-reuse", ["NotSupportedError", "Server", True, True, 0, "Client", "NotSupportedError"], """
        const original = left.shadowRoot, old = original.firstChild;
        const mismatch = thrown(() => left.attachShadow({mode:"closed"}));
        const retained = original.textContent;
        const tree = left.attachShadow({mode:"open"});
        const cleared = [tree === original, old.parentNode === null, tree.childNodes.length];
        tree.textContent = "Client";
        return [mismatch, retained, ...cleared, left.shadowRoot.textContent,
                thrown(() => left.attachShadow({mode:"open"}))];
    """, markup='<section><template shadowrootmode="open"><span>Server</span></template></section>')

    yield case("declarative-first-valid", ["Train", 2, "Invalid", "Duplicate", True], """
        const templates = left.querySelectorAll("template");
        return [left.shadowRoot.textContent, templates.length,
                templates[0].content.textContent, templates[1].content.textContent,
                !document.querySelector("strong")];
    """, markup='<div><template shadowrootmode="other">Invalid</template>'
                '<template shadowrootmode="open"><strong>Train</strong></template>'
                '<template shadowrootmode="closed">Duplicate</template></div>')

    yield case("declarative-inner-html", [True, "Later", False, "Attached", "Later"], """
        left.innerHTML = '<template shadowrootmode="open"><b>Later</b></template>';
        const fragment = left.querySelector("template").content;
        const initial = [left.shadowRoot === null, fragment.textContent, fragment.firstChild.isConnected];
        left.attachShadow({mode:"open"}).textContent = "Attached";
        return [...initial, left.shadowRoot.textContent, fragment.textContent];
    """, markup='<div></div>')

    yield case("declarative-invalid-host", [True, "Unused", "Buy", "NotSupportedError"], """
        return [left.shadowRoot === null, left.querySelector("template").content.textContent,
                left.textContent, thrown(() => left.attachShadow({mode:"open"}))];
    """, markup='<button type="button"><template shadowrootmode="open">Unused</template>Buy</button>')

    yield case("declarative-connectivity", [True, True, True, False, False, True, True, "Platform 8"], """
        const tree = left.shadowRoot, label = tree.firstChild;
        const connected = [tree.isConnected, label.isConnected, label.ownerDocument === document];
        left.remove();
        const removed = [tree.isConnected, label.isConnected, label.getRootNode({composed:true}) === left];
        root.append(left);
        return [...connected, ...removed, label.isConnected, left.shadowRoot.firstChild.textContent];
    """, markup='<x-platform><template shadowrootmode="open"><span>Platform 8</span></template></x-platform>')

    yield case("declarative-hydration", ["08:00", True, True, True, "08:15"], """
        const tree = left.shadowRoot, time = tree.querySelector("time"), log = [];
        class Schedule extends HTMLElement {
            constructor() {
                super();
                log.push(this.shadowRoot.querySelector("time").textContent);
            }
            connectedCallback() {
                log.push(this.isConnected, this.shadowRoot === tree);
                this.shadowRoot.querySelector("time").textContent = this.getAttribute("data-updated");
            }
        }
        customElements.define("x-schedule", Schedule);
        return [...log, left instanceof Schedule && tree.firstChild === time, time.textContent];
    """, markup='<x-schedule data-updated="08:15"><template shadowrootmode="open">'
                '<time>08:00</time></template></x-schedule>')

    yield case("declarative-upgrade", ["closed", "Arrival", "out", "closed", "Arrival", True, True], """
        const log = [];
        class Arrival extends HTMLElement {
            connectedCallback() { log.push(this.getRootNode().mode, this.textContent); }
            disconnectedCallback() { log.push("out"); }
        }
        customElements.define("x-arrival", Arrival);
        left.remove();
        root.append(left);
        return [...log, left.shadowRoot === null, document.querySelector("x-arrival") === null];
    """, markup='<section><template shadowrootmode="closed"><x-arrival>Arrival</x-arrival></template></section>')
