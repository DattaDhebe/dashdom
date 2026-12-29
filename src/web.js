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
            if (entry.once) removeListener(list, entry);
            state.passive = entry.passive;
            const fn = entry.fn;
            if (typeof fn === "function") fn.call(current, event);
            else fn.handleEvent(event);
            state.passive = false;
        }
    }
    function removeListener(list, entry) {
        list.delete(entry);
        entry.signal?.algorithms.delete(entry.remove);
    }
    class EventTarget {
        constructor() { listeners.set(this, new Map()); }
        addEventListener(type, fn, options) {
            if (fn == null) return;
            type = String(type);
            const map = listeners.get(this), capture = captures(options);
            const signal = signalState(options?.signal);
            if (signal?.reason !== undefined) return;
            if (!map.has(type)) map.set(type, new Set());
            const list = map.get(type);
            for (const entry of list)
                if (entry.fn === fn && entry.capture === capture) return;
            const entry = {fn, capture, once:!!options?.once, passive:!!options?.passive, signal};
            list.add(entry);
            if (signal) {
                entry.remove = () => list.delete(entry);
                signal.algorithms.add(entry.remove);
            }
        }
        removeEventListener(type, fn, options) {
            const list = listeners.get(this).get(String(type)), capture = captures(options);
            for (const entry of list ?? [])
                if (entry.fn === fn && entry.capture === capture) removeListener(list, entry);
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
    class DOMException extends Error {
        constructor(message = "", name = "Error") {
            super(String(message));
            this.name = String(name);
        }
        get code() {
            return this.name === "HierarchyRequestError" ? 3 : this.name === "NotFoundError" ? 8 :
                this.name === "InvalidStateError" ? 11 : this.name === "AbortError" ? 20 :
                this.name === "TimeoutError" ? 23 : 0;
        }
    }
    for (const target of [DOMException, DOMException.prototype])
        for (const [key, value] of Object.entries({HIERARCHY_REQUEST_ERR:3, NOT_FOUND_ERR:8,
            INVALID_STATE_ERR:11, ABORT_ERR:20, TIMEOUT_ERR:23}))
            Object.defineProperty(target, key, {value, enumerable:true});

    // Cancellation runs before the abort event, independent of application
    // listeners (including stopImmediatePropagation and synthetic events).
    const signals = new WeakMap(), controllers = new WeakMap();
    function signalState(signal) {
        if (signal == null) return null;
        const state = signals.get(signal);
        if (!state) throw new TypeError("expected AbortSignal");
        return state;
    }
    function abortSignal(signal, reason) {
        const source = signals.get(signal);
        if (source.reason !== undefined) return;
        if (reason === undefined) reason = new DOMException("The operation was aborted.", "AbortError");
        const affected = [signal, ...source.dependents];
        for (const target of affected) {
            const state = signals.get(target);
            state.reason = reason;
            for (const parent of state.sources) parent.dependents.delete(target);
            state.sources.clear();
        }
        for (const target of affected) {
            const state = signals.get(target);
            for (const run of state.algorithms) run(reason);
            state.algorithms.clear();
            target.dispatchEvent(new Event("abort"));
        }
    }
    class AbortSignal extends EventTarget {
        constructor(key) {
            if (key !== signals) throw new TypeError("Illegal constructor");
            super();
            signals.set(this, {reason:undefined, algorithms:new Set(), sources:new Set(), dependents:new Set()});
            this.onabort = null;
        }
        get aborted() { return signals.get(this).reason !== undefined; }
        get reason() { return signals.get(this).reason; }
        throwIfAborted() {
            const {reason} = signals.get(this);
            if (reason !== undefined) throw reason;
        }
        static abort(reason) {
            const signal = new AbortSignal(signals);
            abortSignal(signal, reason);
            return signal;
        }
        static timeout(milliseconds) {
            const delay = Math.trunc(+milliseconds);
            if (!Number.isSafeInteger(delay) || delay < 0) throw new TypeError("invalid timeout");
            const signal = new AbortSignal(signals);
            enqueue({delay}, () => abortSignal(signal, new DOMException("The operation timed out.", "TimeoutError")));
            return signal;
        }
        static any(inputs) {
            const states = [];
            for (const input of inputs) {
                const state = signalState(input);
                if (!state) throw new TypeError("expected AbortSignal");
                states.push(state);
            }
            const aborted = states.find(state => state.reason !== undefined);
            if (aborted) return AbortSignal.abort(aborted.reason);
            const signal = new AbortSignal(signals), {sources} = signals.get(signal);
            for (const state of states) {
                if (state.sources.size) {
                    for (const parent of state.sources) sources.add(parent);
                } else sources.add(state);
            }
            for (const parent of sources) parent.dependents.add(signal);
            return signal;
        }
    }
    class AbortController {
        constructor() { controllers.set(this, new AbortSignal(signals)); }
        get signal() { return controllers.get(this); }
        abort(reason) { abortSignal(controllers.get(this), reason); }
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
        invoke("selectionChanged", el[nodeId]);
        selections.set(el, {start, end, direction});
    }
    // A host handle is stable even when an option's public index changes.
    const nodeId = Symbol("nodeId"), localNames = new WeakMap();
    function node(handle) {
        const [index, kind] = Array.isArray(handle) ? handle : [handle, 1];
        if (index == null) return null;
        if (!nodes.has(index)) {
            const tag = kind === 1 ? invoke("tag", index) : null;
            if (kind === 11) return new DocumentFragment(nodeId, index);
            const Wrapper = kind === 3 ? Text : kind === 8 ? Comment :
                tag === "template" ? HTMLTemplateElement :
                tag === "select" ? HTMLSelectElement : tag === "option" ? HTMLOptionElement : Element;
            const wrapper = new Wrapper(index);
            if (tag) localNames.set(wrapper, tag);
            nodes.set(index, wrapper);
        }
        return nodes.get(index);
    }
    class Node extends EventTarget {
        constructor(index) { super(); this[nodeId] = index; }
        get baseURI() { return invoke("baseURI"); }
        get ownerDocument() { return this === document ? null : document; }
        get isConnected() { return this === document || invoke("connected", this[nodeId]); }
        get parentNode() {
            if (this === document) return null;
            return node(invoke("parent", this[nodeId])) || (this.isConnected ? document : null);
        }
        get parentElement() {
            const parent = this.parentNode;
            return parent instanceof Element ? parent : null;
        }
        getRootNode() {
            let root = this, parent;
            while ((parent = root.parentNode)) root = parent;
            return root;
        }
        cloneNode(deep = false) {
            if (this === document) throw new DOMException("Cannot clone document", "NotSupportedError");
            return node(invoke("clone", childHandle(this), !!deep));
        }
        get nextSibling() { return this === document ? null : node(invoke("nextSibling", this[nodeId])); }
        get previousSibling() { return this === document ? null : node(invoke("previousSibling", this[nodeId])); }
        contains(other) {
            for (let n = other; n; n = n.parentNode) if (n === this) return true;
            return false;
        }
    }
    for (const [key, value] of Object.entries({
        ELEMENT_NODE: 1, TEXT_NODE: 3, COMMENT_NODE: 8, DOCUMENT_NODE: 9, DOCUMENT_FRAGMENT_NODE: 11
    })) {
        for (const target of [Node, Node.prototype])
            Object.defineProperty(target, key, {value, enumerable:true});
    }
    class CharacterData extends Node {
        get data() { return invoke("data", this[nodeId]); }
        set data(value) { invoke("setData", this[nodeId], value ?? ""); }
        get textContent() { return this.data; }
        set textContent(value) { this.data = value; }
        get nodeValue() { return this.data; }
        set nodeValue(value) { this.data = value; }
        remove() { invoke("remove", this[nodeId]); }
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
        querySelector(css) { return node(invoke("query", this[nodeId], css)); }
        querySelectorAll(css) { return invoke("all", this[nodeId], css).map(node); }
        getElementsByTagName(tag) { return invoke("byTag", this[nodeId], tag).map(node); }
        getElementsByClassName(classes) { return invoke("byClass", this[nodeId], classes).map(node); }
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
    function childHandle(child) {
        if (child === document) throw new DOMException("Invalid child", "HierarchyRequestError");
        if (!(child instanceof Node) || nodes.get(child[nodeId]) !== child)
            throw new TypeError("Expected a node");
        return child[nodeId];
    }
    function insertNodes(parent, operation, key, value) {
        try {
            invoke(operation, parent[nodeId], key, value);
        } catch (error) {
            if (error.message === "invalid hierarchy")
                throw new DOMException(error.message, "HierarchyRequestError");
            if (error.message === "not a child")
                throw new DOMException(error.message, "NotFoundError");
            throw error;
        }
    }
    function editChildren(parent, operation, children) {
        if (children.length > 4096) throw new RangeError("too many children");
        // Complete string conversion before creating text nodes. A later
        // failed conversion must not change the page revision or its tree.
        const converted = children.map(child => child instanceof Node ? child : `${child}`);
        const handles = converted.map(child => typeof child === "string"
            ? document.createTextNode(child)[nodeId] : childHandle(child));
        insertNodes(parent, "editChildren", operation, stringify(handles));
    }
    class Container extends Parent {
        get childNodes() { return invoke("childNodes", this[nodeId]).map(node); }
        get firstChild() { return node(invoke("firstChild", this[nodeId])); }
        get lastChild() { return node(invoke("lastChild", this[nodeId])); }
        get children() { return invoke("children", this[nodeId]).map(node); }
        get firstElementChild() { return this.children[0] || null; }
        get lastElementChild() { return this.children.at(-1) || null; }
        get textContent() { return invoke("text", this[nodeId]); }
        set textContent(value) { invoke("setText", this[nodeId], value ?? ""); }
        appendChild(child) { insertNodes(this, "append", childHandle(child)); return child; }
        insertBefore(child, before) {
            if (before == null) return this.appendChild(child);
            insertNodes(this, "before", childHandle(child), childHandle(before));
            return child;
        }
        removeChild(child) {
            if (!(child instanceof Node)) throw new TypeError("Expected a node");
            if (child.parentNode !== this) throw new DOMException("not a child", "NotFoundError");
            child.remove();
            return child;
        }
        append(...children) { editChildren(this, "append", children); }
        prepend(...children) { editChildren(this, "prepend", children); }
        replaceChildren(...children) { editChildren(this, "replace", children); }
        get childElementCount() { return this.children.length; }
        hasChildNodes() { return this.firstChild !== null; }
        replaceChild(child, old) {
            insertNodes(this, "replaceChild", childHandle(child), childHandle(old));
            return old;
        }
    }
    class DocumentFragment extends Container {
        constructor(token, index) {
            super(token === nodeId ? index : invoke("createFragment")[0]);
            nodes.set(this[nodeId], this);
        }
        get nodeType() { return 11; }
        get nodeName() { return "#document-fragment"; }
        getElementById(id) { return node(invoke("byId", this[nodeId], id)); }
    }
    class Element extends Container {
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
        get href() { return invoke("href", this[nodeId]); }
        set href(value) { this.setAttribute("href", value); }
        get src() { return invoke("src", this[nodeId]); }
        set src(value) { this.setAttribute("src", value); }
        get action() { return invoke("action", this[nodeId]); }
        set action(value) { this.setAttribute("action", value); }
        get style() { return inlineStyle(this); }
        set style(value) { this.setAttribute("style",value); }
        get localName() { return localNames.get(this) ?? invoke("tag", this[nodeId]); }
        get tagName() { return this.localName.toUpperCase(); }
        get nodeName() { return this.tagName; }
        get nodeType() { return 1; }
        get namespaceURI() { return invoke("namespace", this[nodeId]); }
        get attributes() { return invoke("attributes", this[nodeId]).map(([name, value]) => ({name, value})); }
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
        matches(css) { return invoke("matches", this[nodeId], css); }
        closest(css) {
            for (let p = this; p; p = p.parentElement) if (p.matches(css)) return p;
            return null;
        }
        get innerText() { return this.textContent; }
        set innerText(value) { this.textContent = value; }
        get outerHTML() { return invoke("outerHtml", this[nodeId]); }
        get innerHTML() { return invoke("html", this[nodeId]); }
        set innerHTML(value) { invoke("setHtml", this[nodeId], value); }
        getAttribute(key) { return invoke("attr", this[nodeId], String(key).toLowerCase()); }
        hasAttribute(key) { return this.getAttribute(key) !== null; }
        setAttribute(key, value) { invoke("set", this[nodeId], String(key).toLowerCase(), value); }
        removeAttribute(key) { invoke("unset", this[nodeId], String(key).toLowerCase()); }
        focus() { moveFocus(this); }
        blur() { if (document.activeElement === this) moveFocus(null); }
        insertAdjacentHTML(position, html) { invoke("adjacent", this[nodeId], String(position).toLowerCase(), html); }
        remove() { invoke("remove", this[nodeId]); }
        get selectedOptions() { if (this.tagName === "SELECT") return invoke("options", this[nodeId], "selected").map(node); }
        get selectedIndex() { if (this.tagName === "SELECT") return invoke("options", this[nodeId], "index") ?? -1; }
        set selectedIndex(index) { if (this.tagName === "SELECT") invoke("selectIndex", this[nodeId], Number(index)); }
        get selected() { if (this.tagName === "OPTION") return invoke("selected", this[nodeId]); }
        set selected(value) { if (this.tagName === "OPTION") invoke("setSelected", this[nodeId], !!value); }
        get defaultSelected() { if (this.tagName === "OPTION") return this.hasAttribute("selected"); }
        set defaultSelected(value) {
            if (this.tagName !== "OPTION") return;
            if (value) this.setAttribute("selected", ""); else this.removeAttribute("selected");
        }
        get value() {
            if (this.tagName === "SELECT") return invoke("options", this[nodeId], "value");
            if (this.tagName === "OPTION") return invoke("optionValue", this[nodeId]);
            const value = this.getAttribute("value");
            if (value != null) return value;
            if (this.tagName === "INPUT" && ["checkbox","radio"].includes(this.type.toLowerCase())) return "on";
            if (this.tagName === "TEXTAREA") return this.textContent;
            return "";
        }
        set value(v) {
            if (this.tagName === "SELECT") invoke("selectValue", this[nodeId], v);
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
        get form() { return node(invoke("form", this[nodeId])); }
        get checked() { return invoke("checked", this[nodeId]); }
        set checked(value) { invoke("setChecked", this[nodeId], !!value); }
        click() {
            if (invoke("fieldDisabled", this[nodeId])) return;
            const start = submissions;
            const type = this.type.toLowerCase();
            const choice = this.tagName === "INPUT" && ["checkbox","radio"].includes(type);
            const checked = choice && this.checked;
            const previous = choice && type === "radio" && node(invoke("checkedPeer", this[nodeId]));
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
            if (isSubmit(this) && !navigation && submissions === start && !invoke("fieldDisabled", this[nodeId]))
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
    class HTMLTemplateElement extends HTMLElement {
        static [Symbol.hasInstance](node) {
            return node instanceof HTMLElement && node.localName === "template";
        }
        get content() { return node(invoke("content", this[nodeId])); }
    }
    class HTMLIFrameElement extends HTMLElement {
        static [Symbol.hasInstance](node) {
            return node instanceof HTMLElement && node.localName === "iframe";
        }
    }
    class HTMLOptionElement extends HTMLElement {
        static [Symbol.hasInstance](value) {
            return value instanceof HTMLElement && value.localName === "option";
        }
        get index() {
            const select = this.closest("select");
            return select ? Math.max(0, select.options.indexOf(this)) : 0;
        }
        get text() { return this.textContent.replace(/[\t\n\f\r ]+/g, " ").replace(/^ | $/g, ""); }
        set text(value) { this.textContent = String(value); }
        get label() { return this.getAttribute("label") || this.text; }
        set label(value) { this.setAttribute("label", value); }
    }
    function Option(text = "", value, defaultSelected = false, selected = false) {
        if (!new.target) throw new TypeError("Option requires new");
        const option = document.createElement("option");
        if (text !== "") option.text = text;
        if (value !== undefined) option.value = value;
        if (defaultSelected) option.defaultSelected = true;
        if (!!selected !== !!defaultSelected) option.selected = !!selected;
        return option;
    }
    Option.prototype = HTMLOptionElement.prototype;
    const optionCollections = new WeakMap();
    function optionNodes(select) {
        return invoke("options", select[nodeId], "all").map(node);
    }
    function optionCollection(select) {
        // Resolve indices against the live tree. Iterators take one bounded
        // snapshot instead of doing a host round trip for each option.
        const methods = {
            add: (item, before) => select.add(item, before),
            remove: (index = 0) => select.remove(index),
            item: index => select.item(index),
            namedItem: name => select.namedItem(name),
            get length() { return select.length; },
            set length(value) { select.length = value; },
            get selectedIndex() { return select.selectedIndex; },
            set selectedIndex(value) { select.selectedIndex = value; }
        };
        return new Proxy(methods, {
            get(obj, key) {
                if (key in obj) return obj[key];
                const values = optionNodes(select);
                const value = values[key];
                return typeof value === "function" ? value.bind(values) : value;
            }
        });
    }
    function selectFallback(select) {
        if (select.multiple || Number(select.getAttribute("size")) > 1 || select.selectedIndex >= 0) return;
        const first = optionNodes(select).find(opt => !opt.disabled && !opt.closest("optgroup[disabled]"));
        if (first) first.selected = true;
    }
    class HTMLSelectElement extends HTMLElement {
        static [Symbol.hasInstance](value) {
            return value instanceof HTMLElement && value.localName === "select";
        }
        get options() {
            if (!optionCollections.has(this)) optionCollections.set(this, optionCollection(this));
            return optionCollections.get(this);
        }
        get length() { return optionNodes(this).length; }
        set length(value) {
            const length = Number(value) >>> 0;
            if (length > 4096) throw new RangeError("select option limit exceeded");
            const options = optionNodes(this);
            for (let i = options.length - 1; i >= length; --i) options[i].remove();
            for (let i = options.length; i < length; ++i) this.appendChild(document.createElement("option"));
            selectFallback(this);
        }
        item(index) { return optionNodes(this)[Number(index) >>> 0] ?? null; }
        namedItem(name) {
            name = String(name);
            return name && optionNodes(this).find(opt => opt.id === name || opt.getAttribute("name") === name) || null;
        }
        add(item, before = null) {
            if (!(item instanceof HTMLElement) || !["option", "optgroup"].includes(item.localName))
                throw new TypeError("expected an option or optgroup");
            if (before !== null && !(before instanceof Element)) before = this.item(Number(before) | 0);
            if (before && (before === this || !this.contains(before))) throw new Error("not a child of this select");
            if (before === item) return;
            const chosen = item.selected;
            if (before) before.parentElement.insertBefore(item, before);
            else this.appendChild(item);
            if (chosen && !this.multiple) item.selected = true;
            selectFallback(this);
        }
        remove(index) {
            if (arguments.length === 0) return super.remove();
            const item = this.item(Number(index) | 0);
            if (item) {
                item.remove();
                selectFallback(this);
            }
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
            for (const field of invoke("fields", form[nodeId]).map(node)) {
                const type = field.type.toLowerCase();
                if (invoke("fieldDisabled", field[nodeId]) || !field.name || ["file","reset","button","image"].includes(type)) continue;
                if ((field.tagName === "BUTTON" || type === "submit") && field !== submitter) continue;
                if ((type === "checkbox" || type === "radio") && !field.checked) continue;
                if (field.tagName === "SELECT") {
                    for (const index of invoke("options", field[nodeId], "enabled"))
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
        createDocumentFragment() { return new DocumentFragment(); }
        createComment(text) { return node(invoke("createComment", -1, String(text))); }
        importNode(source, deep = false) { return Node.prototype.cloneNode.call(source, deep); }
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

    let next = 0, navigation = null, tasks = [], aborted = [];
    const pending = new Map();
    function enqueue(task, callback, timer = false) {
        if (pending.size >= 128 || tasks.length >= 128) throw new Error("task limit exceeded");
        task.id = ++next;
        pending.set(next, {callback, timer});
        tasks.push(task);
        return next;
    }
    function cancelTask(id) {
        if (pending.delete(id)) aborted.push(id);
    }
    function setTimeout(fn, delay, ...args) {
        if (typeof fn !== "function") throw new TypeError("expected function");
        delay = Math.min(2147483647,Math.max(0,Math.trunc(Number(delay) || 0)));
        return enqueue({delay,cancellable:true}, () => fn(...args), true);
    }
    function clearTimeout(id) {
        id = Number(id);
        if (pending.get(id)?.timer) cancelTask(id);
    }
    function fetch(url, options = {}) {
        return requestResource(url, options ?? {}, false);
    }
    function requestResource(url, options, xhr) {
        return new Promise((resolve, reject) => {
            const method = String(options.method || "GET").toUpperCase();
            if (!["GET","POST"].includes(method)) throw new TypeError("unsupported method");
            if (options.body instanceof FormData) throw new TypeError("multipart forms unavailable");
            const encoding = options.body instanceof URLSearchParams ? "application/x-www-form-urlencoded" : "";
            const request = {url:invoke("resolveURL", -1, url), post:method === "POST", body:String(options.body ?? ""),
                content_type:String(options.headers?.["Content-Type"] || options.headers?.["content-type"] || encoding)};
            const signal = signalState(options.signal);
            if (signal?.reason !== undefined) return reject(signal.reason);
            const cancel = reason => {
                cancelTask(id);
                reject(reason);
            };
            const id = enqueue({request, xhr, cancellable:!!signal}, result => {
                signal?.algorithms.delete(cancel);
                if (result.error) return reject(new TypeError(result.error));
                const {url, status, body} = result;
                if (xhr) return resolve({status, body});
                const read = () => {
                    if (signal?.reason !== undefined) throw signal.reason;
                    return body;
                };
                resolve({url, status, ok:status >= 200 && status < 300,
                    text:async () => read(), json:async () => parse(read())});
            });
            signal?.algorithms.add(cancel);
        });
    }
    // Reopening an XHR silently cancels its previous send. Its queued promise
    // handlers must not report a stale error or overwrite the new response.
    const xhrRequests = new WeakMap();
    function resetRequest(xhr) {
        const controller = xhrRequests.get(xhr);
        xhrRequests.delete(xhr);
        controller?.abort();
        xhr.status = 0;
        xhr.response = null;
        xhr.responseText = "";
    }
    class XMLHttpRequest extends EventTarget {
        constructor() { super(); this.readyState = 0; this.headers = {}; resetRequest(this); }
        open(method, url, async = true) {
            if (!async) throw new Error("synchronous XHR unavailable");
            const target = invoke("resolveURL", -1, url);
            resetRequest(this);
            this.method = method; this.url = target; this.headers = {}; this.readyState = 1;
            this.dispatchEvent(new Event("readystatechange"));
        }
        setRequestHeader(key, value) { this.headers[key] = value; }
        send(body) {
            if (this.readyState !== 1 || xhrRequests.has(this))
                throw new DOMException("Request is not ready to send.", "InvalidStateError");
            const controller = new AbortController();
            xhrRequests.set(this, controller);
            const options = {method:this.method, headers:this.headers, body, signal:controller.signal};
            requestResource(this.url, options, true).then(response => {
                if (xhrRequests.get(this) !== controller) return;
                xhrRequests.delete(this);
                this.responseText = response.body;
                this.response = response.body;
                if (this.responseType === "json") {
                    try { this.response = parse(response.body); } catch { this.response = null; }
                }
                this.status = response.status;
                this.finish("load");
            }, () => {
                if (xhrRequests.get(this) !== controller) return;
                xhrRequests.delete(this);
                this.finish("error");
            });
        }
        abort() {
            if (xhrRequests.has(this)) {
                resetRequest(this);
                this.finish("abort");
            }
            if (this.readyState === 4) {
                resetRequest(this);
                this.readyState = 0;
            }
        }
        finish(event) {
            this.readyState = 4;
            for (const name of ["readystatechange", event, "loadend"]) this.dispatchEvent(new Event(name));
        }
    }
    for (const target of [XMLHttpRequest, XMLHttpRequest.prototype])
        for (const [key, value] of Object.entries({UNSENT:0, OPENED:1, HEADERS_RECEIVED:2, LOADING:3, DONE:4}))
            Object.defineProperty(target, key, {value, enumerable:true});
    function emitInput(el) {
        for (const name of ["input","change"]) el.dispatchEvent(new Event(name, {bubbles:true}));
    }
    function moveFocus(next) {
        const old = node(invoke("active"));
        if (old === next || (next && !invoke("focusable", next[nodeId]))) return;
        function notify(el, type, relatedTarget, bubbles = false) {
            const event = new Event(type, {bubbles});
            event.relatedTarget = relatedTarget;
            el.dispatchEvent(event);
        }
        if (old) {
            invoke("focus", old[nodeId], false);
            if (edited.has(old)) {
                const original = edited.get(old);
                edited.delete(old);
                if (old.value !== original) notify(old, "change", null, true);
            }
            notify(old, "blur", next);
            notify(old, "focusout", next, true);
        }
        // A blur handler may have moved focus or removed the destination.
        if (!next || invoke("active") != null || !invoke("focusable", next[nodeId])) return;
        invoke("focus", next[nodeId], true);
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
        const fields = invoke("fields", form[nodeId]).map(node);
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
            !invoke("fieldDisabled", el[nodeId]) && textField(el);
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
        if (!el.isConnected || !invoke("focusable", el[nodeId])) return "control cannot be focused";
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
                const next = node(invoke("step", el[nodeId], gesture));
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
        AbortController, AbortSignal, DOMException,
        Document, DocumentFragment, HTMLElement, HTMLTemplateElement, HTMLIFrameElement, HTMLSelectElement, HTMLOptionElement, Option, SVGElement, MathMLElement,
        navigator:Object.freeze({language, languages:Object.freeze([language]), userAgent:"DashDOM"}),
        addEventListener:windowEvents.addEventListener.bind(windowEvents),
        removeEventListener:windowEvents.removeEventListener.bind(windowEvents),
        dispatchEvent:windowEvents.dispatchEvent.bind(windowEvents),
        scroll(){}, scrollTo(){}, scrollBy(){},
        localStorage:storage(0), sessionStorage:storage(1), fetch, XMLHttpRequest, FormData, URL, URLSearchParams,
        setTimeout, clearTimeout,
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
            const task = pending.get(event.id);
            pending.delete(event.id);
            task?.callback(event);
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
                if (el.tagName === "SELECT" && !invoke("canSelect", el[nodeId], event.value))
                    return "select option unavailable";
            }
            if (invoke("focusable", el[nodeId])) {
                el.focus();
                if (document.activeElement !== el) return "control lost focus before dispatch";
            } else if (event.type === "press") return "control cannot be focused";
            if (event.type === "click") el.click();
            else if (event.type === "press") press(el, event.key);
            else {
                if (el.hasAttribute("readonly") || !el.isConnected || invoke("fieldDisabled", el[nodeId]))
                    return "field changed before dispatch";
                if (el.tagName === "SELECT") {
                    const values = event.type === "select" ? event.values : [event.value];
                    const changed = invoke("select", el[nodeId], stringify(values));
                    if (!changed && event.type === "select") return "";
                } else {
                    edited.delete(el);
                    el.value = event.value;
                    if (textField(el)) setRange(el, el.value.length, el.value.length);
                }
                emitInput(el);
            }
        } else if (event.type === "flush") {
            const output = stringify({tasks,navigation,aborted});
            tasks = [];
            aborted = [];
            navigation = null;
            return output;
        }
        return "";
    };
}
