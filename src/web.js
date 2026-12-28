// Installed once per page. The host function and pending work stay private
// to this closure. Host calls carry data, never interpolated source code.
(host, locationJSON, language, javascript) => {
    "use strict";
    const parse = JSON.parse, stringify = JSON.stringify;
    let address = parse(locationJSON);
    function invoke(op, index = -1, key = "", value = "") {
        const reply = parse(host(op, index, String(key), String(value)));
        if ("error" in reply) throw new Error(reply.error);
        return reply.result;
    }

    const eventState = new WeakMap();
    class Event {
        constructor(type, init = {}) {
            this.type = String(type);
            this.bubbles = !!init.bubbles;
            this.cancelable = !!init.cancelable;
            this.composed = !!init.composed;
            this.isTrusted = false;
            this.target = this.currentTarget = null;
            this.eventPhase = 0;
            eventState.set(this, {path:null, stopped:false, immediate:false, passive:false, canceled:false});
        }
        composedPath() { return eventState.get(this).path?.slice() ?? []; }
        get defaultPrevented() { return eventState.get(this).canceled; }
        get returnValue() { return !this.defaultPrevented; }
        set returnValue(value) { if (!value) this.preventDefault(); }
        get cancelBubble() { return eventState.get(this).stopped; }
        set cancelBubble(value) { if (value) this.stopPropagation(); }
        preventDefault() {
            const state = eventState.get(this);
            if (this.cancelable && !state.passive) state.canceled = true;
        }
        stopPropagation() { eventState.get(this).stopped = true; }
        stopImmediatePropagation() {
            this.stopPropagation();
            eventState.get(this).immediate = true;
        }
    }
    for (const target of [Event, Event.prototype])
        for (const [key, value] of Object.entries({NONE:0, CAPTURING_PHASE:1, AT_TARGET:2, BUBBLING_PHASE:3}))
            Object.defineProperty(target, key, {value, enumerable:true});
    class KeyboardEvent extends Event {
        constructor(type, init = {}) {
            super(type, init);
            this.key = init.key ?? "";
            this.code = init.code ?? "";
            this.shiftKey = !!init.shiftKey;
            this.altKey = this.ctrlKey = this.metaKey = this.repeat = false;
            this.keyCode = this.which = init.keyCode ?? 0;
        }
    }
    const handlerNames = ["onclick", "oninput", "onchange", "onsubmit", "onfocus", "onblur",
        "onfocusin", "onfocusout", "onkeydown", "onkeypress", "onkeyup", "onbeforeinput"];
    const listeners = new WeakMap();
    function captures(options) {
        return typeof options === "boolean" ? options : !!options?.capture;
    }
    function notify(current, event, capture, phase, state) {
        event.eventPhase = phase;
        event.currentTarget = current;
        // Each phase takes a new snapshot. Removals still affect this snapshot.
        const list = listeners.get(current === globalThis ? windowEvents : current).get(event.type);
        const pending = list ? [...list] : [];
        if (!capture) {
            const name = "on" + event.type;
            let handler = current[name];
            if (javascript && handler === undefined && current instanceof Element &&
                handlerNames.includes(name)) {
                const source = current.getAttribute(name);
                // Compile in the page's global scope, outside the host closure.
                if (source) handler = new Function("event", source);
            }
            if (typeof handler === "function" && handler.call(current, event) === false)
                event.preventDefault();
        }
        for (const entry of pending) {
            if (state.immediate) break;
            if (entry.capture !== capture || !list.has(entry)) continue;
            if (entry.once) list.delete(entry);
            state.passive = entry.passive;
            const fn = entry.fn;
            if (typeof fn === "function") fn.call(current, event);
            else fn.handleEvent(event);
            state.passive = false;
        }
    }
    class EventTarget {
        constructor() { listeners.set(this, new Map()); }
        addEventListener(type, fn, options) {
            if (fn == null) return;
            type = String(type);
            const map = listeners.get(this), capture = captures(options);
            if (!map.has(type)) map.set(type, new Set());
            const list = map.get(type);
            for (const entry of list)
                if (entry.fn === fn && entry.capture === capture) return;
            list.add({fn, capture, once:!!options?.once, passive:!!options?.passive});
        }
        removeEventListener(type, fn, options) {
            const list = listeners.get(this).get(String(type)), capture = captures(options);
            for (const entry of list ?? [])
                if (entry.fn === fn && entry.capture === capture) list.delete(entry);
        }
        dispatchEvent(event) {
            const state = eventState.get(event);
            if (!state) throw new TypeError("expected Event");
            if (state.path) throw new Error("event already being dispatched");
            event.target = this === windowEvents ? globalThis : this;
            // Capture the route before any listener can detach or move its target.
            const path = state.path = [event.target];
            try {
                for (let current = this; current instanceof Node;) {
                    if (current === document) {
                        path.push(globalThis);
                        break;
                    }
                    current = current.parentNode;
                    if (current) path.push(current);
                }
                for (let i = path.length - 1; i >= 0 && !state.stopped; --i)
                    notify(path[i], event, true, i ? 1 : 2, state);
                for (let i = 0; i < path.length && !state.stopped && (!i || event.bubbles); ++i)
                    notify(path[i], event, false, i ? 3 : 2, state);
                return !event.defaultPrevented;
            } finally {
                event.currentTarget = null;
                event.eventPhase = 0;
                state.path = null;
                state.stopped = state.immediate = state.passive = false;
            }
        }
    }
    const nodes = new Map(), selections = new WeakMap(), edited = new WeakMap();
    function textField(el) {
        return el.tagName === "TEXTAREA" || (el.tagName === "INPUT" &&
            ["","text","tel","search","password","url","email"].includes(el.type.toLowerCase()));
    }
    function range(el) {
        return selections.get(el) ?? {start:0, end:0, direction:"none"};
    }
    function setRange(el, start, end, direction) {
        if (!textField(el)) throw Error("not a text field");
        const length = el.value.length;
        const clamp = n => Math.min(length, Math.max(0, Math.trunc(Number(n)) || 0));
        end = clamp(end);
        start = Math.min(end, clamp(start));
        if (direction !== "forward" && direction !== "backward") direction = "none";
        const before = range(el);
        if (start === before.start && end === before.end && direction === before.direction) return;
        invoke("selectionChanged", el.index);
        selections.set(el, {start, end, direction});
    }
    function node(handle) {
        const [index, kind] = Array.isArray(handle) ? handle : [handle, 1];
        if (index == null) return null;
        if (!nodes.has(index)) {
            const Wrapper = kind === 3 ? Text : kind === 8 ? Comment : Element;
            nodes.set(index, new Wrapper(index));
        }
        return nodes.get(index);
    }
    class Node extends EventTarget {
        constructor(index) { super(); this.index = index; }
        get baseURI() { return invoke("baseURI"); }
        get ownerDocument() { return this === document ? null : document; }
        get isConnected() { return this === document || invoke("connected", this.index); }
        get parentElement() { return this === document ? null : node(invoke("parent", this.index)); }
        get parentNode() { return this.parentElement || (this !== document && this.isConnected ? document : null); }
        get nextSibling() { return this === document ? null : node(invoke("nextSibling", this.index)); }
        contains(other) {
            for (let n = other; n; n = n.parentNode) if (n === this) return true;
            return false;
        }
    }
    class CharacterData extends Node {
        get data() { return invoke("data", this.index); }
        set data(value) { invoke("setData", this.index, value ?? ""); }
        get textContent() { return this.data; }
        set textContent(value) { this.data = value; }
        get nodeValue() { return this.data; }
        set nodeValue(value) { this.data = value; }
        remove() { invoke("remove", this.index); }
    }
    class Text extends CharacterData {
        get nodeType() { return 3; }
        get nodeName() { return "#text"; }
    }
    class Comment extends CharacterData {
        get nodeType() { return 8; }
        get nodeName() { return "#comment"; }
    }
    class Parent extends Node {
        querySelector(css) { return node(invoke("query", this.index, css)); }
        querySelectorAll(css) { return invoke("all", this.index, css).map(node); }
        getElementsByTagName(tag) { return invoke("byTag", this.index, tag).map(node); }
        getElementsByClassName(classes) { return invoke("byClass", this.index, classes).map(node); }
    }
    class TokenList {
        constructor(element) { this.element = element; }
        tokens() { return new Set(this.element.className.split(/\s+/).filter(Boolean)); }
        contains(token) { return this.tokens().has(token); }
        add(...values) {
            const tokens = this.tokens();
            for (const value of values) tokens.add(value);
            this.element.className = [...tokens].join(" ");
        }
        remove(...values) {
            const tokens = this.tokens();
            for (const value of values) tokens.delete(value);
            this.element.className = [...tokens].join(" ");
        }
        toggle(token, force = !this.contains(token)) {
            if (force) this.add(token); else this.remove(token);
            return !!force;
        }
        [Symbol.iterator]() { return this.tokens().values(); }
    }
    // Inline declarations only. There is no layout or computed-style engine.
    function inlineStyle(element) {
        const property = name => name.replace(/[A-Z]/g, c => "-" + c.toLowerCase());
        function declarations() {
            const entries = new Map();
            for (const rule of (element.getAttribute("style") || "").split(";")) {
                const sep = rule.indexOf(":");
                if (sep > 0) entries.set(rule.slice(0, sep).trim(), rule.slice(sep + 1).trim());
            }
            return entries;
        }
        const api = {
            get cssText() { return element.getAttribute("style") || ""; },
            set cssText(value) { element.setAttribute("style", value); },
            getPropertyValue(name) { return declarations().get(name) || ""; },
            setProperty(name, value) {
                const entries = declarations();
                if (value === "" || value == null) entries.delete(name);
                else entries.set(name, String(value));
                this.cssText = [...entries].map(([k,v]) => k + ": " + v + ";").join(" ");
            },
            removeProperty(name) {
                const old = this.getPropertyValue(name);
                this.setProperty(name, "");
                return old;
            }
        };
        return new Proxy(api, {
            get(obj, key) {
                if (key in obj || typeof key !== "string") return obj[key];
                return obj.getPropertyValue(property(key));
            },
            set(obj, key, value) {
                if (key === "cssText") obj.cssText = value;
                else obj.setProperty(property(key), value);
                return true;
            }
        });
    }
    class Element extends Parent {
        // The engine has no layout viewport. A scroll request cannot move
        // an element or generate a scroll event.
        scrollIntoView() {}
        scroll() {}
        scrollTo() {}
        scrollBy() {}
        get scrollTop() { return 0; }
        set scrollTop(value) {}
        get scrollLeft() { return 0; }
        set scrollLeft(value) {}
        get href() { return invoke("href", this.index); }
        set href(value) { this.setAttribute("href", value); }
        get src() { return invoke("src", this.index); }
        set src(value) { this.setAttribute("src", value); }
        get action() { return invoke("action", this.index); }
        set action(value) { this.setAttribute("action", value); }
        get style() { return inlineStyle(this); }
        set style(value) { this.setAttribute("style",value); }
        get localName() { return invoke("tag", this.index); }
        get tagName() { return this.localName.toUpperCase(); }
        get nodeName() { return this.tagName; }
        get nodeType() { return 1; }
        get namespaceURI() { return invoke("namespace", this.index); }
        get attributes() { return invoke("attributes", this.index).map(([name, value]) => ({name, value})); }
        get childNodes() { return invoke("childNodes", this.index).map(node); }
        get firstChild() { return node(invoke("firstChild", this.index)); }
        get classList() { return new TokenList(this); }
        get dataset() {
            const element = this;
            const attr = key => "data-" + key.replace(/[A-Z]/g, c => "-" + c.toLowerCase());
            return new Proxy(Object.create(null), {
                get(_, key) {
                    return typeof key === "string" ? element.getAttribute(attr(key)) ?? undefined : undefined;
                },
                set(_, key, value) {
                    if (/-[a-z]/.test(key)) throw new SyntaxError("invalid dataset key");
                    element.setAttribute(attr(key), String(value));
                    return true;
                },
                has(_, key) { return typeof key === "string" && element.hasAttribute(attr(key)); },
                deleteProperty(_, key) { element.removeAttribute(attr(key)); return true; }
            });
        }
        matches(css) { return invoke("matches", this.index, css); }
        closest(css) {
            for (let p = this; p; p = p.parentElement) if (p.matches(css)) return p;
            return null;
        }
        get children() { return invoke("children", this.index).map(node); }
        get firstElementChild() { return this.children[0] || null; }
        get lastElementChild() { return this.children.at(-1) || null; }
        get textContent() { return invoke("text", this.index); }
        set textContent(value) { invoke("setText", this.index, value ?? ""); }
        get innerText() { return this.textContent; }
        set innerText(value) { this.textContent = value; }
        get innerHTML() { return invoke("html", this.index); }
        set innerHTML(value) { invoke("setHtml", this.index, value); }
        getAttribute(key) { return invoke("attr", this.index, String(key).toLowerCase()); }
        hasAttribute(key) { return this.getAttribute(key) !== null; }
        setAttribute(key, value) { invoke("set", this.index, String(key).toLowerCase(), value); }
        removeAttribute(key) { invoke("unset", this.index, String(key).toLowerCase()); }
        appendChild(child) { invoke("append", this.index, child.index); return child; }
        insertBefore(child, before) {
            if (before == null) return this.appendChild(child);
            invoke("before", this.index, child.index, before.index);
            return child;
        }
        removeChild(child) {
            if (child.parentElement !== this) throw new Error("not a child");
            child.remove();
            return child;
        }
        focus() { moveFocus(this); }
        blur() { if (document.activeElement === this) moveFocus(null); }
        append(...children) { for (const child of children) this.appendChild(child); }
        prepend(...children) { for (const child of children.reverse()) invoke("prepend", this.index, child.index); }
        insertAdjacentHTML(position, html) { invoke("adjacent", this.index, String(position).toLowerCase(), html); }
        remove() { invoke("remove", this.index); }
        get options() { if (this.tagName === "SELECT") return invoke("options", this.index, "all").map(node); }
        get selectedOptions() { if (this.tagName === "SELECT") return invoke("options", this.index, "selected").map(node); }
        get selectedIndex() { if (this.tagName === "SELECT") return invoke("options", this.index, "index") ?? -1; }
        set selectedIndex(index) { if (this.tagName === "SELECT") invoke("selectIndex", this.index, Number(index)); }
        get selected() { if (this.tagName === "OPTION") return invoke("selected", this.index); }
        set selected(value) { if (this.tagName === "OPTION") invoke("setSelected", this.index, !!value); }
        get defaultSelected() { if (this.tagName === "OPTION") return this.hasAttribute("selected"); }
        set defaultSelected(value) {
            if (this.tagName !== "OPTION") return;
            if (value) this.setAttribute("selected", ""); else this.removeAttribute("selected");
        }
        get value() {
            if (this.tagName === "SELECT") return invoke("options", this.index, "value");
            if (this.tagName === "OPTION") return invoke("optionValue", this.index);
            const value = this.getAttribute("value");
            if (value != null) return value;
            if (this.tagName === "INPUT" && ["checkbox","radio"].includes(this.type.toLowerCase())) return "on";
            if (this.tagName === "TEXTAREA") return this.textContent;
            return "";
        }
        set value(v) {
            if (this.tagName === "SELECT") invoke("selectValue", this.index, v);
            else {
                const value = String(v), changed = textField(this) && value !== this.value;
                this.setAttribute("value", value);
                if (changed) selections.set(this, {start:value.length, end:value.length, direction:"none"});
            }
        }
        get selectionStart() { return textField(this) ? range(this).start : null; }
        set selectionStart(n) { setRange(this, n, Math.max(n, this.selectionEnd), this.selectionDirection); }
        get selectionEnd() { return textField(this) ? range(this).end : null; }
        set selectionEnd(n) { setRange(this, this.selectionStart, n, this.selectionDirection); }
        get selectionDirection() { return textField(this) ? range(this).direction : null; }
        set selectionDirection(v) { setRange(this, this.selectionStart, this.selectionEnd, v); }
        setSelectionRange(start, end, direction) { setRange(this, start, end, direction); }
        select() {
            if (!textField(this)) return;
            setRange(this, 0, this.value.length);
            this.dispatchEvent(new Event("select", {bubbles:true}));
        }
        get form() { return node(invoke("form", this.index)); }
        get checked() { return invoke("checked", this.index); }
        set checked(value) { invoke("setChecked", this.index, !!value); }
        click() {
            if (invoke("fieldDisabled", this.index)) return;
            const start = submissions;
            const type = this.type.toLowerCase();
            const choice = this.tagName === "INPUT" && ["checkbox","radio"].includes(type);
            const checked = choice && this.checked;
            const previous = choice && type === "radio" && node(invoke("checkedPeer", this.index));
            const changed = choice && (type === "checkbox" || !checked);
            // Click listeners observe the proposed state. Cancellation restores it.
            if (changed) this.checked = !checked;
            if (!this.dispatchEvent(new Event("click", {bubbles:true, cancelable:true}))) {
                if (changed) {
                    this.checked = checked;
                    if (previous && previous.isConnected) previous.checked = true;
                }
                return;
            }
            if (!this.isConnected) return;
            if (this.tagName === "A" && this.hasAttribute("href")) {
                const url = invoke("resolveURL", -1, this.getAttribute("href"));
                if (url.includes("#") && sameDocument(url)) changeFragment(url);
                else navigation = {url};
            }
            // A handler can already have submitted, including via requestSubmit().
            if (isSubmit(this) && !navigation && submissions === start && !invoke("fieldDisabled", this.index))
                this.form?.requestSubmit(this);
            if (changed) emitInput(this);
        }
        requestSubmit(submitter = null) {
            if (submitting.has(this)) return;
            submissions++;
            submitting.add(this);
            const event = new Event("submit", {bubbles:true, cancelable:true});
            event.submitter = submitter;
            try {
                if (this.dispatchEvent(event) && this.isConnected) this.submit(submitter);
            } finally { submitting.delete(this); }
        }
        submit(submitter) {
            const params = new URLSearchParams();
            const normalize = s => s.replace(/\r\n?|\n/g, "\r\n");
            for (const [key, value] of new FormData(this, submitter))
                params.append(normalize(key), normalize(value));
            const body = params.toString();
            const action = invoke("resolveURL", -1, this.getAttribute("action") || address.href);
            const post = this.getAttribute("method")?.toLowerCase() === "post";
            navigation = {url:post ? action : action.split(/[?#]/)[0] + "?" + body,
                          post, body:post ? body : "", content_type:"application/x-www-form-urlencoded", form:true};
        }
    }
    // Check the actual namespace and tag without a host round trip every
    // time a handle is wrapped. These interfaces describe existing nodes,
    // not embedded browsing contexts or graphical rendering.
    class HTMLElement extends Element {
        static [Symbol.hasInstance](node) {
            return node instanceof Element && node.namespaceURI === "http://www.w3.org/1999/xhtml";
        }
    }
    class HTMLIFrameElement extends HTMLElement {
        static [Symbol.hasInstance](node) {
            return node instanceof HTMLElement && node.localName === "iframe";
        }
    }
    class SVGElement extends Element {
        static [Symbol.hasInstance](node) {
            return node instanceof Element && node.namespaceURI === "http://www.w3.org/2000/svg";
        }
    }
    class MathMLElement extends Element {
        static [Symbol.hasInstance](node) {
            return node instanceof Element && node.namespaceURI === "http://www.w3.org/1998/Math/MathML";
        }
    }
    // Libraries detect native events with e.g. "onclick" in element.
    for (const name of handlerNames)
        Object.defineProperty(Element.prototype, name, {value:undefined, writable:true, configurable:true});
    // String entries only. Preserve duplicate fields and their document order.
    class Pairs {
        constructor() { this.pairs = []; }
        append(key, value) { this.pairs.push([String(key), String(value)]); }
        get(key) { return this.pairs.find(p => p[0] === String(key))?.[1] ?? null; }
        getAll(key) { return this.pairs.filter(p => p[0] === String(key)).map(p => p[1]); }
        has(key) { return this.get(key) !== null; }
        delete(key) { this.pairs = this.pairs.filter(p => p[0] !== String(key)); }
        set(key, value) {
            key = String(key);
            value = String(value);
            const first = this.pairs.findIndex(p => p[0] === key);
            this.pairs = this.pairs.filter(p => p[0] !== key);
            this.pairs.splice(first < 0 ? this.pairs.length : first, 0, [key, value]);
        }
        *entries() { for (const [k, v] of this.pairs) yield [k, v]; }
        *keys() { for (const [k] of this.pairs) yield k; }
        *values() { for (const [, v] of this.pairs) yield v; }
        [Symbol.iterator]() { return this.entries(); }
        forEach(fn, that) { for (const [k, v] of this.pairs) fn.call(that, v, k, this); }
    }
    class FormData extends Pairs {
        constructor(form, submitter) {
            super();
            if (form === undefined) return;
            if (form.tagName !== "FORM") throw new TypeError("expected a form");
            for (const field of invoke("fields", form.index).map(node)) {
                const type = field.type.toLowerCase();
                if (invoke("fieldDisabled", field.index) || !field.name || ["file","reset","button","image"].includes(type)) continue;
                if ((field.tagName === "BUTTON" || type === "submit") && field !== submitter) continue;
                if ((type === "checkbox" || type === "radio") && !field.checked) continue;
                if (field.tagName === "SELECT") {
                    for (const index of invoke("options", field.index, "enabled"))
                        this.append(field.name, node(index).value);
                } else this.append(field.name, field.value);
            }
        }
    }
    const urls = new WeakMap(), owners = new WeakMap();
    function urlOperation(op, input, value) {
        try { return invoke(op, -1, input, value); }
        catch (error) { throw new TypeError(error.message); }
    }
    // Keep one URLSearchParams object alive across href/search changes. A
    // rejected write must leave both views of the URL in their previous state.
    function syncParams(params) {
        const state = owners.get(params);
        if (!state) return;
        try {
            if (params.size > 4096) throw new TypeError("query size limit exceeded");
            state.fields = urlOperation("setURL", state.fields.href, stringify(["search", params.toString()]));
        } catch (error) {
            params.pairs = invoke("parseQuery", -1, state.fields.search.slice(1));
            throw error;
        }
    }
    class URLSearchParams extends Pairs {
        constructor(input = "") {
            super();
            if (typeof input === "string")
                this.pairs = invoke("parseQuery", -1, input.replace(/^\?/, ""));
            else if (input != null) {
                for (const pair of input[Symbol.iterator] ? input : Object.entries(input)) {
                    const parts = Array.from(pair);
                    if (parts.length !== 2) throw new TypeError("expected a key and value");
                    this.append(...parts);
                }
            }
        }
        get size() { return this.pairs.length; }
        append(key, value) { super.append(key, value); syncParams(this); }
        set(key, value) { super.set(key, value); syncParams(this); }
        has(key, value) {
            return value === undefined ? super.has(key) : this.getAll(key).includes(String(value));
        }
        delete(key, value) {
            if (value === undefined) super.delete(key);
            else {
                key = String(key);
                value = String(value);
                this.pairs = this.pairs.filter(([k, v]) => k !== key || v !== value);
            }
            syncParams(this);
        }
        sort() {
            this.pairs.sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0);
            syncParams(this);
        }
        toString() {
            const encode = s => encodeURIComponent(s).replace(/%20/g, "+")
                .replace(/[!'()~]/g, c => "%" + c.charCodeAt(0).toString(16).toUpperCase());
            return this.pairs.map(([k, v]) => encode(k) + "=" + encode(v)).join("&");
        }
    }
    class URL {
        constructor(input, base) {
            if (!arguments.length) throw new TypeError("expected URL");
            input = String(input);
            if (base !== undefined) {
                base = String(base);
                if (!base) throw new TypeError("invalid base URL");
            }
            const fields = urlOperation("parseURL", input, base ?? "");
            urls.set(this, {fields, params: null});
        }
        static parse(input, base) {
            if (!arguments.length) throw new TypeError("expected URL");
            try { return new URL(input, base); }
            catch { return null; }
        }
        static canParse(...args) { return URL.parse(...args) !== null; }
        get origin() { return urls.get(this).fields.origin; }
        get searchParams() {
            const state = urls.get(this);
            if (!state.params) {
                state.params = new URLSearchParams(state.fields.search);
                owners.set(state.params, state);
            }
            return state.params;
        }
        toString() { return this.href; }
        toJSON() { return this.href; }
    }
    for (const key of ["href","protocol","username","password","host","hostname","port","pathname","search","hash"]) {
        Object.defineProperty(URL.prototype, key, {
            enumerable: true, configurable: true,
            get() { return urls.get(this).fields[key]; },
            set(value) {
                const state = urls.get(this);
                const change = stringify([key, String(value)]);
                const fields = urlOperation("setURL", state.fields.href, change);
                if (state.params && fields.search !== state.fields.search)
                    state.params.pairs = invoke("parseQuery", -1, fields.search.slice(1));
                state.fields = fields;
            }
        });
    }
    for (const prop of ["id", "alt", "name", "type", "className", "lang", "dir", "title"]) {
        const attr = prop === "className" ? "class" : prop;
        Object.defineProperty(Element.prototype, prop, {
            get() { return this.getAttribute(attr) ?? ""; },
            set(v) { this.setAttribute(attr, v); }
        });
    }
    for (const attr of ["disabled", "hidden", "multiple", "required"]) {
        Object.defineProperty(Element.prototype, attr, {
            get() { return this.hasAttribute(attr); },
            set(v) { if (v) this.setAttribute(attr,""); else this.removeAttribute(attr); }
        });
    }
    class Document extends Parent {
        get defaultView() { return globalThis; }
        get nodeType() { return 9; }
        get nodeName() { return "#document"; }
        get activeElement() { return node(invoke("active")) || this.body; }
        get cookie() { return invoke("getCookie"); }
        set cookie(value) { invoke("setCookie", -1, value); }
        createElement(name) { return node(invoke("create", -1, name)); }
        createElementNS(namespace, name) {
            if (namespace !== "http://www.w3.org/1999/xhtml") throw new Error("unsupported element namespace");
            return this.createElement(name);
        }
        createTextNode(text) { return node(invoke("createText", -1, String(text))); }
        getElementById(id) { return node(invoke("byId", -1, id)); }
        get body() { return this.querySelector("body"); }
        get head() { return this.querySelector("head"); }
        get documentElement() { return this.querySelector("html"); }
        get dir() { return this.documentElement.dir; }
        set dir(value) { this.documentElement.dir = value; }
        get forms() { return this.querySelectorAll("form"); }
        get title() { return this.querySelector("title")?.textContent || ""; }
        set title(v) { (this.querySelector("title") || this.head.appendChild(this.createElement("title"))).textContent = v; }
    }
    const document = new Document(-1);
    // This headless engine exposes image elements as DOM data only.
    function Image(width, height) {
        const image = document.createElement("img");
        if (width !== undefined) image.setAttribute("width", width);
        if (height !== undefined) image.setAttribute("height", height);
        return image;
    }
    document.readyState = "loading";
    Object.defineProperty(document, "URL", {get: () => address.href});
    Object.defineProperty(document, "documentURI", {get: () => address.href});
    document.referrer = "";
    const submitting = new Set();
    let submissions = 0;
    const windowEvents = new EventTarget();
    function storage(index) {
        return {
            getItem(key) { return invoke("getItem", index, key); },
            setItem(key, value) { invoke("setItem", index, key, value); },
            removeItem(key) { invoke("removeItem", index, key); },
            clear() { invoke("clear", index); },
            get length() { return invoke("length", index); }
        };
    }

    let next = 0, navigation = null, tasks = [];
    const pending = new Map();
    function enqueue(task, callback) {
        if (pending.size >= 128 || tasks.length >= 128) throw new Error("task limit exceeded");
        task.id = ++next;
        pending.set(next, callback);
        tasks.push(task);
        return next;
    }
    function setTimeout(fn, delay, ...args) {
        if (typeof fn !== "function") throw new TypeError("expected function");
        return enqueue({delay:Math.min(2147483647,Math.max(0,Math.trunc(Number(delay) || 0)))}, () => fn(...args));
    }
    function fetch(url, options = {}) {
        return new Promise((resolve, reject) => {
            const method = String(options.method || "GET").toUpperCase();
            if (!["GET","POST"].includes(method)) throw new TypeError("unsupported method");
            if (options.body instanceof FormData) throw new TypeError("multipart forms unavailable");
            const encoding = options.body instanceof URLSearchParams ? "application/x-www-form-urlencoded" : "";
            const request = {url:invoke("resolveURL", -1, url), post:method === "POST", body:String(options.body ?? ""),
                content_type:String(options.headers?.["Content-Type"] || options.headers?.["content-type"] || encoding)};
            enqueue({request}, result => {
                if (result.error) return reject(new TypeError(result.error));
                const {url, status, body} = result;
                resolve({url, status, ok:status >= 200 && status < 300,
                    text:async () => body, json:async () => parse(body)});
            });
        });
    }
    class XMLHttpRequest extends EventTarget {
        constructor() { super(); this.readyState = 0; this.status = 0; this.responseText = ""; this.headers = {}; }
        open(method, url, async = true) {
            if (!async) throw new Error("synchronous XHR unavailable");
            this.method = method; this.url = invoke("resolveURL", -1, url); this.readyState = 1;
            this.dispatchEvent(new Event("readystatechange"));
        }
        setRequestHeader(key, value) { this.headers[key] = value; }
        send(body) {
            fetch(this.url,{method:this.method, headers:this.headers, body}).then(async response => {
                this.responseText = await response.text();
                this.response = this.responseType === "json" ? parse(this.responseText) : this.responseText;
                this.status = response.status;
                this.finish("load");
            }, () => this.finish("error"));
        }
        finish(event) {
            this.readyState = 4;
            for (const name of ["readystatechange", event, "loadend"]) this.dispatchEvent(new Event(name));
        }
    }
    function emitInput(el) {
        for (const name of ["input","change"]) el.dispatchEvent(new Event(name, {bubbles:true}));
    }
    function moveFocus(next) {
        const old = node(invoke("active"));
        if (old === next || (next && !invoke("focusable", next.index))) return;
        function notify(el, type, relatedTarget, bubbles = false) {
            const event = new Event(type, {bubbles});
            event.relatedTarget = relatedTarget;
            el.dispatchEvent(event);
        }
        if (old) {
            invoke("focus", old.index, false);
            if (edited.has(old)) {
                const original = edited.get(old);
                edited.delete(old);
                if (old.value !== original) notify(old, "change", null, true);
            }
            notify(old, "blur", next);
            notify(old, "focusout", next, true);
        }
        // A blur handler may have moved focus or removed the destination.
        if (!next || invoke("active") != null || !invoke("focusable", next.index)) return;
        invoke("focus", next.index, true);
        notify(next, "focus", old);
        if (document.activeElement === next) notify(next, "focusin", old, true);
    }
    function isSubmit(el) {
        const type = el.type.toLowerCase();
        return (el.tagName === "BUTTON" && !["button", "reset"].includes(type)) ||
            (el.tagName === "INPUT" && type === "submit");
    }
    const blockingTypes = new Set(["", "text", "search", "url", "tel", "email", "password",
        "date", "month", "week", "time", "datetime-local", "number"]);
    function implicitSubmit(el) {
        const form = el.form;
        if (!form) return;
        const fields = invoke("fields", form.index).map(node);
        // A disabled first submitter blocks the action, including any later button.
        const first = fields.find(isSubmit);
        if (first) first.click();
        else if (fields.filter(f => f.tagName === "INPUT" && blockingTypes.has(f.type.toLowerCase())).length <= 1)
            form.requestSubmit();
    }
    // Selection offsets are UTF-16 units. A single delete at a normal
    // caret removes a whole code point, including a surrogate pair.
    function stepCaret(value, at, delta) {
        let i = Math.max(0, Math.min(value.length, at + delta));
        if (i > 0 && i < value.length && value.charCodeAt(i) >= 0xdc00 &&
            value.charCodeAt(i) <= 0xdfff && value.charCodeAt(i-1) >= 0xd800 &&
            value.charCodeAt(i-1) <= 0xdbff) i += delta;
        return i;
    }
    function editSelection(el, data, inputType, current) {
        const writable = () => current() && el.isConnected && !el.hasAttribute("readonly") &&
            !invoke("fieldDisabled", el.index) && textField(el);
        if (!writable()) return;
        const before = Object.assign(new Event("beforeinput", {bubbles:true, cancelable:true}), {inputType, data});
        if (!el.dispatchEvent(before) || !writable()) return;
        const value = el.value;
        let {start, end} = range(el);
        if (start === end) {
            if (inputType === "deleteContentBackward") start = stepCaret(value, start, -1);
            if (inputType === "deleteContentForward") end = stepCaret(value, end, 1);
        }
        let replacement = data ?? "";
        if (inputType === "insertLineBreak") replacement = "\n";
        if (el.tagName === "INPUT") replacement = replacement.replace(/[\r\n]/g, "");
        else replacement = replacement.replace(/\r\n?/g, "\n");
        const maximum = el.getAttribute("maxlength");
        if (maximum != null && /^\d+$/.test(maximum)) {
            const room = Math.max(0, Number(maximum) - value.length + end - start);
            if (replacement.length > room) {
                replacement = replacement.slice(0, room);
                if (/[\uD800-\uDBFF]$/.test(replacement)) replacement = replacement.slice(0,-1);
            }
        }
        if (start === end && replacement === "") return;
        const next = value.slice(0,start) + replacement + value.slice(end);
        if (next.length > 65536) throw Error("field length limit exceeded");
        if (!edited.has(el)) edited.set(el, value);
        el.value = next;
        setRange(el, start + replacement.length, start + replacement.length);
        el.dispatchEvent(Object.assign(new Event("input", {bubbles:true}), {inputType, data}));
    }
    function interact(el, action, text) {
        if (!el.isConnected || !invoke("focusable", el.index)) return "control cannot be focused";
        if (action === "blur") { el.blur(); return ""; }
        if (action !== "focus" && !textField(el)) return "expected a text field";
        el.focus();
        const origin = submissions;
        const current = () => document.activeElement === el && !navigation && submissions === origin;
        if (!current()) return "control lost focus before dispatch";
        if (action === "focus") return "";
        if (action === "select_text") { el.select(); return ""; }
        if (el.hasAttribute("readonly")) return "control is read-only";
        if (action === "insert_text") {
            editSelection(el, text, "insertText", current);
            return "";
        }
        const erase = action === "backspace" || action === "delete";
        const keys = erase ? [action === "backspace" ? "Backspace" : "Delete"] : text;
        for (const key of keys) {
            if (!current()) return "control lost focus while typing";
            const code = erase ? key : /^[a-z]$/i.test(key) ? "Key" + key.toUpperCase() :
                /^[0-9]$/.test(key) ? "Digit" + key : key === " " ? "Space" : "";
            const keyCode = erase ? (key === "Backspace" ? 8 : 46) : key.toUpperCase().charCodeAt(0);
            const fire = (target, type) => target.dispatchEvent(new KeyboardEvent(type, {
                key, code, shiftKey:/^[A-Z]$/.test(key), bubbles:true, cancelable:true,
                keyCode:type === "keypress" ? key.charCodeAt(0) : keyCode
            }));
            if (fire(el, "keydown") && current() && (erase || fire(el, "keypress")) && current()) {
                editSelection(el, erase ? null : key, !erase ? "insertText" :
                    key === "Backspace" ? "deleteContentBackward" : "deleteContentForward", current);
            }
            fire(document.activeElement || document, "keyup");
        }
        return "";
    }
    const keyCodes = {Tab:9, Enter:13, Escape:27, Space:32, ArrowLeft:37, ArrowUp:38, ArrowRight:39, ArrowDown:40};
    function press(el, gesture) {
        const shiftKey = gesture === "Shift+Tab";
        const code = shiftKey ? "Tab" : gesture;
        const key = code === "Space" ? " " : code;
        const dispatch = (target, type) => target.dispatchEvent(new KeyboardEvent(type, {
            key, code, shiftKey, keyCode:keyCodes[code], bubbles:true, cancelable:true
        }));
        const start = submissions;
        const current = () => document.activeElement === el && !navigation && submissions === start;
        const down = dispatch(el, "keydown");
        const type = el.type.toLowerCase();
        const button = el.tagName === "BUTTON" || (el.tagName === "INPUT" && ["button","submit","reset"].includes(type));
        const radio = el.tagName === "INPUT" && type === "radio";
        const checkbox = el.tagName === "INPUT" && type === "checkbox";
        if (down && current()) {
            if (key === "Tab" || (radio && key.startsWith("Arrow"))) {
                const next = node(invoke("step", el.index, gesture));
                if (next && next !== el) {
                    next.focus();
                    if (key !== "Tab" && document.activeElement === next && !next.checked) next.click();
                }
            } else if (textField(el) && (key === "ArrowLeft" || key === "ArrowRight")) {
                const {start, end} = range(el);
                const left = key === "ArrowLeft";
                const pos = start === end ? stepCaret(el.value, start, left ? -1 : 1) : left ? start : end;
                setRange(el, pos, pos);
            } else if ((key === "Enter" || key === " ") && dispatch(el, "keypress") && current()) {
                const line = key === "Enter";
                const text = el.tagName === "TEXTAREA" || (el.tagName === "INPUT" && blockingTypes.has(type));
                if (text && !el.hasAttribute("readonly")) {
                    const inputType = line ? "insertLineBreak" : "insertText";
                    const data = line ? null : " ";
                    if (line && el.tagName === "INPUT") {
                        const before = Object.assign(new Event("beforeinput", {bubbles:true, cancelable:true}), {inputType, data});
                        if (el.dispatchEvent(before) && current()) implicitSubmit(el);
                    } else editSelection(el, data, inputType, current);
                } else if (line && (button || el.tagName === "A")) el.click();
                else if (line && (radio || checkbox || text)) implicitSubmit(el);
            }
        }
        const up = dispatch(document.activeElement || document, "keyup");
        if (down && up && key === " " && current() && (button || checkbox || (radio && !el.checked)))
            el.click();
    }
    // The journal lives in the DOM. Keep one stable Location object in JS
    // and replace its backing fields only after a successful history write.
    const sameDocument = url => url.split("#")[0] === address.href.split("#")[0];
    const readState = () => {
        const state = invoke("historyState");
        return state === null ? null : parse(state);
    };
    function moved(next) {
        if (!next) return;
        const oldURL = address.href, newURL = next.href;
        address = next;
        windowEvents.dispatchEvent(Object.assign(new Event("popstate"), {state:readState()}));
        if (oldURL.split("#")[1] !== newURL.split("#")[1])
            windowEvents.dispatchEvent(Object.assign(new Event("hashchange"), {oldURL, newURL}));
    }
    function changeFragment(url, replace = false) {
        moved(invoke(replace ? "replaceFragment" : "fragment", -1, url));
    }
    function changeState(op, state, url) {
        const value = stringify(state === undefined ? null : state, (_, v) => {
            // JSON omits undefined object properties and preserves array slots as null.
            if (["function","symbol"].includes(typeof v) ||
                (typeof v === "number" && !Number.isFinite(v)))
                throw new TypeError("expected JSON history state");
            return v;
        });
        address = invoke(op, -1, url == null ? "" : String(url), value);
    }
    function traverse(delta) {
        if (Number.isInteger(delta) && delta !== 0 && Math.abs(delta) < 50)
            moved(invoke("traverse", delta));
    }
    const history = {
        get length() { return invoke("historyLength"); },
        get state() { return readState(); },
        pushState(state, unused, url) { changeState("pushState", state, url); },
        replaceState(state, unused, url) { changeState("replaceState", state, url); },
        back() { traverse(-1); },
        forward() { traverse(1); },
        go(delta) { traverse(Number(delta)); }
    };
    const location = {
        toString() { return address.href; },
        get href() { return address.href; },
        set href(url) { changeFragment(String(url)); },
        get hash() { return address.hash; },
        set hash(value) {
            const hash = String(value);
            changeFragment(address.href.split("#")[0] + (hash && !hash.startsWith("#") ? "#" : "") + hash);
        },
        assign(url) { changeFragment(String(url)); },
        replace(url) { changeFragment(String(url), true); }
    };
    for (const key of ["host","hostname","origin","pathname","port","protocol","search"])
        Object.defineProperty(location, key, {get:() => address[key], enumerable:true});
    for (const object of [globalThis, document])
        Object.defineProperty(object, "location", {get:() => location, set:url => changeFragment(String(url))});
    for (const key of ["onpopstate","onhashchange"])
        Object.defineProperty(globalThis, key, { get:() => windowEvents[key], set:fn => { windowEvents[key] = fn; } });
    // SPA routers may reset the scroll position on Back and Forward.
    for (const key of ["scrollX","scrollY","pageXOffset","pageYOffset"])
        Object.defineProperty(globalThis, key, {get:() => 0, configurable:true});
    Object.assign(globalThis, {
        window:globalThis, self:globalThis, document, history, Node, Element, Text, Comment, Event, EventTarget, KeyboardEvent, Image,
        Document, HTMLElement, HTMLIFrameElement, SVGElement, MathMLElement,
        navigator:Object.freeze({language, languages:Object.freeze([language]), userAgent:"DashDOM"}),
        addEventListener:windowEvents.addEventListener.bind(windowEvents),
        removeEventListener:windowEvents.removeEventListener.bind(windowEvents),
        dispatchEvent:windowEvents.dispatchEvent.bind(windowEvents),
        scroll(){}, scrollTo(){}, scrollBy(){},
        localStorage:storage(0), sessionStorage:storage(1), fetch, XMLHttpRequest, FormData, URL, URLSearchParams,
        setTimeout, clearTimeout:id => pending.delete(id),
        console:{log(){},warn(){},error(){},info(){},debug(){}}
    });
    return message => {
        const event = parse(message);
        if (event.type === "ready") {
            document.readyState = "interactive";
            document.dispatchEvent(new Event("DOMContentLoaded", {bubbles:true}));
            document.readyState = "complete";
            windowEvents.dispatchEvent(new Event("load"));
        } else if (event.type === "traverse") {
            traverse(event.delta);
        } else if (event.type === "fragment") {
            changeFragment(event.url);
        } else if (event.type === "task") {
            const callback = pending.get(event.id);
            pending.delete(event.id);
            callback?.(event);
        } else if (event.type === "interact") {
            return interact(node(event.index), event.action, event.text);
        } else if (event.type === "fill" || event.type === "select" || event.type === "click" || event.type === "press") {
            const el = node(event.index);
            if (!el.isConnected) return "element reference is stale";
            if (el.disabled) return "control is disabled";
            if (event.type === "fill") {
                if (!["INPUT","TEXTAREA","SELECT"].includes(el.tagName) ||
                    el.hasAttribute("readonly") || (el.tagName === "INPUT" &&
                    ["file","button","submit","checkbox","radio","hidden"].includes(el.type.toLowerCase())))
                    return "expected an editable field";
                if (el.tagName === "SELECT" && !invoke("canSelect", el.index, event.value))
                    return "select option unavailable";
            }
            if (invoke("focusable", el.index)) {
                el.focus();
                if (document.activeElement !== el) return "control lost focus before dispatch";
            } else if (event.type === "press") return "control cannot be focused";
            if (event.type === "click") el.click();
            else if (event.type === "press") press(el, event.key);
            else {
                if (el.hasAttribute("readonly") || !el.isConnected || invoke("fieldDisabled", el.index))
                    return "field changed before dispatch";
                if (el.tagName === "SELECT") {
                    const values = event.type === "select" ? event.values : [event.value];
                    const changed = invoke("select", el.index, stringify(values));
                    if (!changed && event.type === "select") return "";
                } else {
                    edited.delete(el);
                    el.value = event.value;
                    if (textField(el)) setRange(el, el.value.length, el.value.length);
                }
                emitInput(el);
            }
        } else if (event.type === "flush") {
            const output = stringify({tasks,navigation});
            tasks = [];
            navigation = null;
            return output;
        }
        return "";
    };
}
