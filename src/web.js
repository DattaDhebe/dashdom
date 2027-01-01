// Installed once per page. The host function and pending work stay private
// to this closure. Host calls carry data, never interpolated source code.
(host, locationJSON, language, javascript, observing, recordConsole, recordException) => {
    "use strict";
    const parse = JSON.parse, stringify = JSON.stringify, hasOwn = Object.hasOwn;
    // Keep host refusals and quota errors fatal when they propagate through
    // a module's top-level await. A page can still catch its own rejection.
    const refusals = recordException && new WeakSet();
    const rememberRefusal = refusals && WeakSet.prototype.add.bind(refusals);
    const isRefusal = refusals && WeakSet.prototype.has.bind(refusals);
    function refusal(error) {
        if (rememberRefusal) rememberRefusal(error);
        return error;
    }
    let address = parse(locationJSON);
    const mutationTargets = new Map(), customDefinitions = new Map();
    let frameSeen = false, rangeAPI, channelAPI;
    const mutationOps = new Set(["set", "unset", "setFieldValue", "setData", "setText", "setHtml",
        "remove", "adjacent", "append", "before", "replaceChild", "editChildren"]);
    function invoke(op, index = -1, key = "", value = "", splice) {
        key = String(key);
        value = String(value);
        const commit = mutationTargets.size && (mutationOps.has(op) || op === "frameWrite" && value !== "close")
            && planMutation(op, index, key, value);
        const react = customDefinitions.size && mutationOps.has(op) && planReactions(op, index, key, value);
        const parsedFrames = (op === "adjacent" || op === "setHtml") && /<iframe[\s/>]/i.test(op === "adjacent" ? value : key);
        const frames = (frameSeen && mutationOps.has(op) || parsedFrames) &&
            inlineFrames.plan(op, index, key, value, parsedFrames);
        const adjust = rangeAPI && (mutationOps.has(op) || op === "frameWrite") &&
            rangeAPI.plan(op, index, key, value, splice);
        if (op === "frameWrite" && mutationTargets.size && (value === "write" || value === "finish"))
            value += "Observed";
        const reply = parse(host(op, index, key, value));
        if ("error" in reply) throw refusal(new Error(reply.error));
        if (adjust) adjust();
        if (op === "frameWrite" && reply.result?.[2]) frameRecords(reply.result[2]);
        if (commit) commit();
        if (hasOwn(reply, "slots")) {
            pendingSlots ??= new Set();
            for (const id of reply.slots) pendingSlots.add(id);
            queueDelivery();
        }
        if (frames) frames();
        if (react) react();
        return reply.result;
    }

    const eventState = new WeakMap();
    const rejectObservation = () => host("observationRejected", -1, "", "");
    let observedClick = null;
    const shadowRoots = new WeakMap(), shadowData = new WeakMap();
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
        composedPath() {
            const {path, index} = eventState.get(this);
            if (!path) return [];
            const visible = [];
            // A closed root hides its inner route from outside listeners.
            // Light children entering via a slot remain visible outside it.
            for (let i = path.length - 1; i >= 0; --i) {
                const {closedStart, current} = path[i];
                if (closedStart != null && (index < closedStart || index > i)) i = closedStart;
                else visible.push(current);
            }
            return visible.reverse();
        }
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
    function defineConstants(type, values) {
        for (const key of Object.keys(values)) {
            const descriptor = {value:values[key], enumerable:true};
            Object.defineProperty(type, key, descriptor);
            Object.defineProperty(type.prototype, key, descriptor);
        }
    }
    defineConstants(Event, {NONE:0, CAPTURING_PHASE:1, AT_TARGET:2, BUBBLING_PHASE:3});
    class CustomEvent extends Event {
        constructor(type, init = {}) {
            super(type, init);
            this.detail = init.detail === undefined ? null : init.detail;
        }
    }
    class PageTransitionEvent extends Event {
        constructor(type, init = {}) {
            super(type, init);
            this.persisted = !!init.persisted;
        }
    }
    class KeyboardEvent extends Event {
        constructor(type, init = {}) {
            super(type, init);
            this.key = init.key ?? "";
            this.code = init.code ?? "";
            this.shiftKey = !!init.shiftKey;
            this.altKey = !!init.altKey;
            this.ctrlKey = !!init.ctrlKey;
            this.metaKey = !!init.metaKey;
            this.repeat = !!init.repeat;
            this.isComposing = !!init.isComposing;
            this.location = Number(init.location) >>> 0;
            this.keyCode = this.which = init.keyCode ?? 0;
        }
        getModifierState(key) {
            switch (key) {
                case "Control": return this.ctrlKey;
                case "Shift": return this.shiftKey;
                case "Alt": return this.altKey;
                case "Meta": return this.metaKey;
                default: return false;
            }
        }
    }
    class SubmitEvent extends Event {
        constructor(type, init = {}) {
            super(type, init);
            this.submitter = init.submitter ?? null;
        }
    }
    class FormDataEvent extends Event {
        constructor(type, init = {}) {
            super(type, init);
            if (!(init.formData instanceof FormData)) throw new TypeError("expected form data");
            this.formData = init.formData;
        }
    }
    const handlerNames = ["onclick", "oninput", "onchange", "onsubmit", "onreset", "oninvalid", "onformdata", "onfocus", "onblur",
        "onfocusin", "onfocusout", "onkeydown", "onkeypress", "onkeyup", "onbeforeinput",
        "oncancel", "onclose", "onbeforetoggle", "ontoggle"];
    const listeners = new WeakMap();
    // Keep listener recovery local to browser-generated notifications. Never
    // inspect a page-defined error name, message or stack in this path.
    let readinessEvent = null, slotEvent = null;
    const prototypeOf = Object.getPrototypeOf;
    const ordinaryError = Set.prototype.has.bind(new Set([Error.prototype, TypeError.prototype,
        ReferenceError.prototype, SyntaxError.prototype, RangeError.prototype,
        URIError.prototype, EvalError.prototype]));
    function listenerFailed(event, error) {
        // A timer may dispatch a synthetic event. Its listener's exception
        // must not become a recoverable timer error as it bubbles out.
        if (inScheduledCallback && error && typeof error === "object") refusal(error);
        if (event === slotEvent && error && ordinaryError(prototypeOf(error)) && !isRefusal?.(error)) return;
        if (event !== readinessEvent || !recordException || !error ||
            !ordinaryError(prototypeOf(error)) || !recordException(error)) throw error;
    }
    function captures(options) {
        return typeof options === "boolean" ? options : !!options?.capture;
    }
    function notify(current, event, capture, phase, state) {
        event.eventPhase = phase;
        event.currentTarget = current;
        // Each phase takes a new snapshot. Removals still affect this snapshot.
        const list = listeners.get(current === globalThis ? windowEvents : current).get(event.type);
        const pending = list ? [...list] : [];
        // MessagePort handlers use the listener list to keep registration order.
        if (!capture && !(event.type === "message" && channelAPI?.isPort(current))) {
            const name = "on" + event.type;
            let handler = current[name];
            if (javascript && handler === undefined && current instanceof Element &&
                handlerNames.includes(name) && current.ownerDocument === document) {
                const source = current.getAttribute(name);
                // Compile in the page's global scope, outside the host closure.
                if (source) handler = new Function("event", source);
            }
            if (typeof handler === "function") {
                let result;
                try { result = handler.call(current, event); }
                catch (error) { listenerFailed(event, error); }
                if (result === false) event.preventDefault();
            }
        }
        for (const entry of pending) {
            if (state.immediate) break;
            if (entry.capture !== capture || !list.has(entry)) continue;
            if (entry.once) removeListener(list, entry);
            state.passive = entry.passive;
            const fn = entry.fn;
            try {
                if (typeof fn === "function") fn.call(current, event);
                else fn.handleEvent(event);
            } catch (error) {
                listenerFailed(event, error);
            } finally {
                state.passive = false;
            }
        }
    }
    function removeListener(list, entry) {
        list.delete(entry);
        entry.signal?.algorithms.delete(entry.remove);
    }
    // Focus transitions use the same retargeting as their destination.
    // A move between two descendants of one shadow tree ends at that root.
    function relatedIn(related, tree) {
        const views = new Map();
        while (related) {
            const root = related.getRootNode();
            views.set(root, related);
            related = shadowData.get(root)?.host;
        }
        while (tree && !views.has(tree)) tree = shadowData.get(tree)?.host.getRootNode();
        return views.get(tree) || null;
    }
    function eventPath(start, event, state) {
        const slots = [], path = state.path;
        let target = start, related = state.related;
        if (related) related = relatedIn(related, start.getRootNode());
        for (let current = start; current;) {
            if (target === related) break;
            const entry = {current, target, related};
            path.push(entry);
            if (!(current instanceof Node)) break;
            if (current instanceof Document) {
                current = event.type === "load" ? null : current.defaultView;
            } else if (shadowData.has(current)) {
                const {host, mode} = shadowData.get(current);
                const viaSlot = slots.pop();
                if (mode === "closed") entry.closedStart = viaSlot ?? 0;
                if (viaSlot === undefined) {
                    if (!event.composed) break;
                    target = host;
                }
                current = host;
                if (state.related) related = relatedIn(state.related, host.getRootNode());
            } else {
                const parent = current.parentNode, slot = findSlot(current, parent, false);
                if (slot) {
                    slots.push(path.length);
                    if (state.related) related = relatedIn(state.related, slot.getRootNode());
                }
                current = slot || parent;
            }
        }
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
            if (observing && event.type === "click" && event !== observedClick) rejectObservation();
            if (state.path) throw new Error("event already being dispatched");
            event.target = this === windowEvents ? globalThis : this;
            const path = state.path = [];
            function deliver(index, capture) {
                const {current, target, related} = path[index];
                state.index = index;
                event.target = state.documentLoad || target;
                if (state.related) event.relatedTarget = related;
                notify(current, event, capture, current === target ? 2 : capture ? 1 : 3, state);
            }
            try {
                // Capture the route before any listener can detach or move its target.
                eventPath(event.target, event, state);
                for (let i = path.length - 1; i >= 0 && !state.stopped; --i)
                    deliver(i, true);
                for (let i = 0; i < path.length && !state.stopped; ++i)
                    if (event.bubbles || path[i].current === path[i].target) deliver(i, false);
                return !event.defaultPrevented;
            } finally {
                const end = path.at(-1);
                const clear = shadowData.has(end?.current);
                event.target = state.documentLoad || (clear ? null : end?.target ?? null);
                state.documentLoad = false;
                if (state.related) event.relatedTarget = state.related = clear ? null : end?.related ?? null;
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
            return this.name === "IndexSizeError" ? 1 : this.name === "WrongDocumentError" ? 4 :
                this.name === "InvalidNodeTypeError" ? 24 : this.name === "HierarchyRequestError" ? 3 : this.name === "NotFoundError" ? 8 :
                this.name === "NotSupportedError" ? 9 : this.name === "InvalidStateError" ? 11 : this.name === "AbortError" ? 20 :
                this.name === "NoModificationAllowedError" ? 7 :
                this.name === "QuotaExceededError" ? 22 : this.name === "TimeoutError" ? 23 : 0;
        }
    }
    defineConstants(DOMException, {INDEX_SIZE_ERR:1, HIERARCHY_REQUEST_ERR:3, WRONG_DOCUMENT_ERR:4,
        INVALID_NODE_TYPE_ERR:24, NOT_FOUND_ERR:8,
        NO_MODIFICATION_ALLOWED_ERR:7, NOT_SUPPORTED_ERR:9, INVALID_STATE_ERR:11,
        ABORT_ERR:20, QUOTA_EXCEEDED_ERR:22, TIMEOUT_ERR:23});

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
    const nodeId = Symbol("nodeId"), wrapping = {}, localNames = new WeakMap(), foreignNamespaces = new WeakMap();
    function node(handle) {
        const [index, kind] = Array.isArray(handle) ? handle : [handle, 1];
        if (index == null) return null;
        if (!nodes.has(index)) {
            const info = kind === 1 ? invoke("tagInfo", index) : null;
            const declared = Array.isArray(info) && info.length === 3;
            const tag = declared ? info[0] : typeof info === "string" ? info : null;
            if (kind === 11) {
                // A custom child can upgrade and ask for its root before
                // any page code has touched the host, even for closed roots.
                const host = invoke("shadowHost", index);
                return host == null ? new DocumentFragment(nodeId, index) : shadowRoots.get(node(host));
            }
            const Wrapper = kind === 3 ? Text : kind === 8 ? Comment : kind === 10 ? DocumentType :
                info?.[1] === "http://www.w3.org/2000/svg" ? SVGElement :
                info?.[1] === "http://www.w3.org/1998/Math/MathML" ? MathMLElement :
                tag === "template" ? HTMLTemplateElement : tag === "slot" ? HTMLSlotElement :
                tag === "script" ? HTMLScriptElement : tag === "style" ? HTMLStyleElement :
                tag === "audio" ? HTMLAudioElement : tag === "video" ? HTMLVideoElement :
                tag === "iframe" ? HTMLIFrameElement :
                tag === "dialog" ? HTMLDialogElement :
                tag === "a" ? HTMLAnchorElement : tag === "area" ? HTMLAreaElement :
                tag === "select" ? HTMLSelectElement : tag === "option" ? HTMLOptionElement : Element;
            const wrapper = new Wrapper(index, wrapping);
            if (tag === "iframe") frameSeen = true;
            if (tag) localNames.set(wrapper, tag);
            else if (info) {
                localNames.set(wrapper, info[0]);
                foreignNamespaces.set(wrapper, info[1]);
            }
            nodes.set(index, wrapper);
            if (declared) new ShadowRoot(shadowData, info[1], wrapper, info[2], true);
        }
        return nodes.get(index);
    }
    // DOM isConnected also includes documents with no browsing context.
    // Keep active-page actions tied to the native document root.
    function onActivePage(element) { return invoke("connected", element[nodeId]); }
    function positionHandle(value) {
        if (value === document) return -1;
        if (!(value instanceof Node) || nodes.get(value[nodeId]) !== value)
            throw new TypeError("Expected a node");
        return value[nodeId];
    }
    class Node extends EventTarget {
        constructor(index) { super(); this[nodeId] = index; }
        get baseURI() { return invoke("baseURI", this[nodeId]); }
        get ownerDocument() {
            if (this instanceof Document) return null;
            return hasAuxiliary ? nodes.get(invoke("owner", this[nodeId])) ?? document : document;
        }
        get isConnected() { return this === document || invoke("connected", this[nodeId], "any"); }
        get parentNode() {
            if (this instanceof Document || shadowData.has(this)) return null;
            return node(invoke("parent", this[nodeId])) || (this.isConnected ? document : null);
        }
        get parentElement() {
            const parent = this.parentNode;
            return parent instanceof Element ? parent : null;
        }
        getRootNode(options) {
            const composed = !!options?.composed;
            let root = this, parent;
            while ((parent = root.parentNode || (composed && shadowData.get(root)?.host))) root = parent;
            return root;
        }
        cloneNode(deep = false) {
            if (this instanceof Document) throw new DOMException("Cannot clone document", "NotSupportedError");
            if (shadowData.has(this)) throw new DOMException("Cannot clone shadow root", "NotSupportedError");
            const clone = node(invoke("clone", childHandle(this), !!deep));
            if (codeUnits.size) copyData(this, clone, deep);
            if (clone.ownerDocument === document) upgradeTree(clone);
            return clone;
        }
        get nextSibling() { return this === document ? null : node(invoke("nextSibling", this[nodeId])); }
        get previousSibling() { return this === document ? null : node(invoke("previousSibling", this[nodeId])); }
        compareDocumentPosition(other) {
            return invoke("compareDocumentPosition", positionHandle(this), positionHandle(other));
        }
        contains(other) {
            for (let n = other; n; n = n.parentNode) if (n === this) return true;
            return false;
        }
    }
    defineConstants(Node, {
        ELEMENT_NODE: 1, TEXT_NODE: 3, COMMENT_NODE: 8, DOCUMENT_NODE: 9, DOCUMENT_TYPE_NODE: 10, DOCUMENT_FRAGMENT_NODE: 11,
        DOCUMENT_POSITION_DISCONNECTED: 1, DOCUMENT_POSITION_PRECEDING: 2,
        DOCUMENT_POSITION_FOLLOWING: 4, DOCUMENT_POSITION_CONTAINS: 8,
        DOCUMENT_POSITION_CONTAINED_BY: 16, DOCUMENT_POSITION_IMPLEMENTATION_SPECIFIC: 32
    });
    // Rust DOM strings contain Unicode scalar values. A split can leave a
    // high surrogate at the end of one Text and a low one at the start of
    // its sibling. Preserve the exact JS value only for affected nodes.
    const codeUnits = new Map();
    const scalarString = Function.prototype.call.bind(String.prototype.toWellFormed);
    function makeData(doc, op, source) {
        const value = String(source), scalar = scalarString(value);
        const result = node(invoke(op, doc[nodeId], scalar));
        if (value !== scalar) codeUnits.set(result, value);
        return result;
    }
    function storeData(target, value, splice) {
        const scalar = scalarString(value);
        invoke("setData", target[nodeId], scalar, "", splice);
        if (value !== scalar) codeUnits.set(target, value);
        else codeUnits.delete(target);
    }
    function copyData(original, clone, deep) {
        const pending = [[original, clone]];
        while (pending.length) {
            const [from, to] = pending.pop();
            if (codeUnits.has(from)) codeUnits.set(to, codeUnits.get(from));
            if (!deep || from instanceof CharacterData) continue;
            const a = from instanceof HTMLTemplateElement ? from.content.childNodes : from.childNodes;
            const b = to instanceof HTMLTemplateElement ? to.content.childNodes : to.childNodes;
            for (let i = 0; i < a.length; i++) pending.push([a[i], b[i]]);
        }
    }
    function checkOffset(text, index) {
        if (index > text.length) throw new DOMException("Invalid offset", "IndexSizeError");
    }
    function spliceText(target, at, count, replacement, split) {
        const old = target.data;
        checkOffset(old, at);
        count = Math.min(count, old.length - at);
        const data = old.slice(0, at) + replacement + old.slice(at + count);
        storeData(target, data, {at, count, size:replacement.length, ...split});
    }
    class CharacterData extends Node {
        get length() { return this.data.length; }
        substringData(offset, count) {
            if (arguments.length < 2) throw new TypeError("Expected an offset and count");
            const i = offset >>> 0, n = count >>> 0, data = this.data;
            checkOffset(data, i);
            return data.slice(i, i + n);
        }
        appendData(data) {
            if (!arguments.length) throw new TypeError("Expected data");
            const text = `${data}`;
            spliceText(this, this.length, 0, text);
        }
        insertData(offset, data) {
            if (arguments.length < 2) throw new TypeError("Expected offset, data");
            spliceText(this, offset >>> 0, 0, `${data}`);
        }
        deleteData(offset, count) {
            if (arguments.length < 2) throw new TypeError("Expected offset, count");
            spliceText(this, offset >>> 0, count >>> 0, "");
        }
        replaceData(offset, count, data) {
            if (arguments.length < 3) throw new TypeError("Expected offset, count, data");
            spliceText(this, offset >>> 0, count >>> 0, `${data}`);
        }
        get previousElementSibling() { return node(invoke("previousElementSibling", this[nodeId])); }
        get nextElementSibling() { return node(invoke("nextElementSibling", this[nodeId])); }
        get data() { return codeUnits.get(this) ?? invoke("data", this[nodeId]); }
        set data(value) { storeData(this, String(value ?? "")); }
        get textContent() { return this.data; }
        set textContent(value) { this.data = value; }
        get nodeValue() { return this.data; }
        set nodeValue(value) { this.data = value; }
        remove() { invoke("remove", this[nodeId]); }
    }
    class Text extends CharacterData {
        constructor(data = "", token) {
            if (token === wrapping) super(data);
            else return document.createTextNode(data);
        }
        splitText(offset) {
            if (!arguments.length) throw new TypeError("Expected an offset");
            const at = offset >>> 0, data = this.data;
            checkOffset(data, at);
            const tail = this.ownerDocument.createTextNode(data.slice(at)), parent = this.parentNode;
            if (parent) parent.insertBefore(tail, this.nextSibling);
            const after = parent?.childNodes.indexOf(tail);
            spliceText(this, at, data.length - at, "", {tail, parent, after});
            return tail;
        }
        get assignedSlot() { return findSlot(this, this.parentNode, true); }
        get nodeType() { return 3; }
        get nodeName() { return "#text"; }
    }
    class Comment extends CharacterData {
        constructor(data = "", token) {
            if (token === wrapping) super(data);
            else return document.createComment(data);
        }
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
        constructor(element, attribute = "class") { this.element = element; this.attribute = attribute; }
        get value() { return this.element.getAttribute(this.attribute) ?? ""; }
        set value(text) { this.element.setAttribute(this.attribute, text); }
        toString() { return this.value; }
        tokens() { return new Set(this.value.split(/\s+/).filter(Boolean)); }
        contains(token) { return this.tokens().has(token); }
        add(...values) {
            const tokens = this.tokens();
            for (const value of values) tokens.add(value);
            this.value = [...tokens].join(" ");
        }
        remove(...values) {
            const tokens = this.tokens();
            for (const value of values) tokens.delete(value);
            this.value = [...tokens].join(" ");
        }
        toggle(token, force = !this.contains(token)) {
            if (force) this.add(token); else this.remove(token);
            return !!force;
        }
        [Symbol.iterator]() { return this.tokens().values(); }
    }
    // Inline declarations only. Reading style never fetches a stylesheet.
    const importantSuffix = /!\s*important$/i;
    function inlineDeclarations(element) {
        const entries = new Map();
        for (const rule of (element.getAttribute("style") || "").split(";")) {
            const sep = rule.indexOf(":");
            if (sep <= 0) continue;
            const name = rule.slice(0, sep).trim(), value = rule.slice(sep + 1).trim();
            if (!importantSuffix.test(value) && importantSuffix.test(entries.get(name) || "")) continue;
            entries.set(name, value);
        }
        return entries;
    }
    function inlineStyle(element) {
        const property = name => name.replace(/[A-Z]/g, c => "-" + c.toLowerCase());
        const api = {
            get cssText() { return element.getAttribute("style") || ""; },
            set cssText(value) { element.setAttribute("style", value); },
            getPropertyValue(name) {
                return (inlineDeclarations(element).get(name) || "").replace(importantSuffix, "").trimEnd();
            },
            getPropertyPriority(name) {
                return importantSuffix.test(inlineDeclarations(element).get(name) || "") ? "important" : "";
            },
            setProperty(name, value, priority = "") {
                const entries = inlineDeclarations(element);
                if (value === "" || value == null) entries.delete(name);
                else {
                    const flag = String(priority ?? "").toLowerCase();
                    if (flag && flag !== "important") return;
                    entries.set(name, String(value) + (flag ? " !important" : ""));
                }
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
    // Resolve the non-geometric subset on demand so a retained style view
    // follows edits, reparenting and detachment. Never return a writable style.
    function defaultDisplay(element) {
        const name = element.localName;
        if (element.hasAttribute("hidden") || /^(head|script|style|template|title|meta|link)$/.test(name) ||
            (name === "input" && element.type.toLowerCase() === "hidden")) return "none";
        if (/^(html|body|main|header|footer|article|section|aside|nav|p|pre|div|form|ul|ol|h[1-6]|figure|blockquote|details)$/.test(name))
            return "block";
        if (/^(input|button|select|textarea)$/.test(name)) return "inline-block";
        return name === "li" ? "list-item" : name === "table" ? "table" : "inline";
    }
    function serializeColor(value) {
        if (value === "transparent") return "rgba(0, 0, 0, 0)";
        if (value === "black") return "rgb(0, 0, 0)";
        if (value === "white") return "rgb(255, 255, 255)";
        if (!/^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(value)) return value;
        const hex = value.length === 4 ? value.slice(1).replace(/./g, "$&$&") : value.slice(1);
        return "rgb(" + hex.match(/../g).map(v => parseInt(v, 16)).join(", ") + ")";
    }
    function resolvedStyle(element, property) {
        const custom = property.startsWith("--");
        const name = custom ? property : property.toLowerCase();
        const inherits = custom || /^(color|visibility|direction|font-size|font-family|font-weight|line-height|text-align|white-space|cursor)$/.test(name);
        if (!onActivePage(element)) return "";
        for (let current = element; current;) {
            const inline = inlineDeclarations(current).get(name);
            let value = (inline || "").replace(importantSuffix, "").trimEnd();
            if (custom && current.localName === "html") {
                const rule = invoke("rootStyle", current[nodeId], name);
                if (rule && (inline === undefined || (rule[1] && !importantSuffix.test(inline)))) value = rule[0];
            }
            if (custom && inline !== undefined && !value) return "";
            if (custom && /^(inherit|initial|unset|revert|revert-layer)$/i.test(value))
                value = value.toLowerCase().replace(/^revert(-layer)?$/, "unset");
            if (name === "direction" && !value && /^(ltr|rtl)$/i.test(current.dir)) value = current.dir.toLowerCase();
            if (value === "inherit" || (inherits && (!value || value === "unset"))) {
                const parent = current.parentNode;
                current = findSlot(current, parent, false) ||
                    (parent instanceof Element ? parent : shadowData.get(parent)?.host);
                continue;
            }
            if (value && value !== "initial" && value !== "unset") {
                return name === "color" || name === "background-color" ? serializeColor(value) : value;
            }
            if (name === "display" && !value) return defaultDisplay(current);
            break;
        }
        switch (name) {
            case "display": return "inline";
            case "color": return "rgb(0, 0, 0)";
            case "background-color": return "rgba(0, 0, 0, 0)";
            case "visibility": case "overflow": case "overflow-x": case "overflow-y": return "visible";
            case "position": return "static";
            case "direction": return "ltr";
            case "opacity": return "1";
            case "font-size": return "16px";
            case "font-weight": return "400";
            case "line-height": case "white-space": return "normal";
            case "pointer-events": case "cursor": case "z-index": return "auto";
            default: return "";
        }
    }
    function getComputedStyle(element, pseudo) {
        if (!(element instanceof Element)) throw new TypeError("Expected an element");
        const readOnly = () => { throw new DOMException("Read-only style", "NoModificationAllowedError"); };
        const style = {
            get cssText() { return ""; },
            getPropertyValue(name) { return pseudo ? "" : resolvedStyle(element, String(name)); },
            getPropertyPriority() { return ""; },
            removeProperty:readOnly, setProperty:readOnly
        };
        return new Proxy(style, {
            get(target, key) {
                if (key in target || typeof key !== "string") return target[key];
                return target.getPropertyValue(key.replace(/[A-Z]/g, letter => "-" + letter.toLowerCase()));
            },
            set:readOnly
        });
    }
    function childHandle(child) {
        if (child instanceof Document) throw new DOMException("Invalid child", "HierarchyRequestError");
        return positionHandle(child);
    }

    // Registrations and records belong to this page. Native edits still run
    // synchronously. The existing job queue delivers only successful edits.
    const observerStates = new WeakMap(), pendingObservers = new Set();
    let registrations = 0, childListeners = 0, deliveryQueued = false;
    let queuedRecords = 0, queuedNodes = 0, queuedText = 0;
    function mutationList(nodes) {
        Object.defineProperty(nodes, "item", {value(i) { return this[i >>> 0] ?? null; }});
        return Object.freeze(nodes);
    }
    const emptyNodes = mutationList([]);
    class MutationRecord {
        constructor(token, fields) {
            if (token !== observerStates) throw new TypeError("Illegal constructor");
            Object.assign(this, {addedNodes:emptyNodes, removedNodes:emptyNodes,
                previousSibling:null, nextSibling:null, attributeName:null, attributeNamespace:null,
                oldValue:null}, fields);
            Object.freeze(this);
        }
    }
    function takeMutationRecords(state) {
        const records = state.records;
        state.records = [];
        queuedRecords -= records.length;
        for (const record of records) {
            queuedNodes -= record.addedNodes.length + record.removedNodes.length;
            queuedText -= record.oldValue?.length ?? 0;
        }
        return records;
    }
    let pendingSlots = null;
    function queueDelivery() {
        if (deliveryQueued) return;
        deliveryQueued = true;
        queueMicrotask(deliverMutations);
    }
    function deliverMutations() {
        deliveryQueued = false;
        // Snapshot both queues before callbacks. A callback's edits must
        // schedule their own notification even if they touch the same slot.
        const slots = pendingSlots;
        pendingSlots = null;
        const batch = [...pendingObservers];
        pendingObservers.clear();
        for (const state of batch) {
            const records = takeMutationRecords(state);
            if (records.length) {
                // An ordinary callback error must not suppress other observers.
                try { state.callback.call(state.observer, records, state.observer); }
                catch (error) { if (error?.name === "InternalError") throw error; }
            }
        }
        if (slots) for (const id of slots) {
            const slot = node(id);
            slotEvent = new Event("slotchange", {bubbles:true});
            try { EventTarget.prototype.dispatchEvent.call(slot, slotEvent); }
            finally { slotEvent = null; }
        }
    }
    class MutationObserver {
        constructor(callback) {
            if (typeof callback !== "function") throw new TypeError("Expected a callback");
            observerStates.set(this, {observer:this, callback, records:[]});
        }
        observe(target, options = {}) {
            const state = observerStates.get(this);
            if (!state) throw new TypeError("Invalid observer");
            const id = positionHandle(target);
            const {childList, subtree, attributeOldValue, characterDataOldValue, attributeFilter,
                attributes = attributeOldValue !== undefined || attributeFilter !== undefined,
                characterData = characterDataOldValue !== undefined} = options;
            if (!(childList || attributes || characterData) ||
                (!attributes && (attributeOldValue || attributeFilter !== undefined)) ||
                (!characterData && characterDataOldValue)) throw new TypeError("Invalid observation options");
            let filter = null;
            if (attributeFilter !== undefined) {
                if (!attributeFilter || typeof attributeFilter !== "object")
                    throw new TypeError("Expected an attribute name list");
                filter = new Set();
                let count = 0;
                for (const entry of attributeFilter) {
                    const name = String(entry);
                    if (++count > 64 || name.length > 256) throw new RangeError("attribute filter limit exceeded");
                    filter.add(name);
                }
            }
            const listeners = mutationTargets.get(id) || new Map();
            if (!listeners.has(state)) {
                if (registrations >= 128) throw new RangeError("mutation registration limit exceeded");
                registrations++;
            }
            if (listeners.get(state)?.childList) childListeners--;
            if (childList) childListeners++;
            listeners.set(state, {childList:!!childList, subtree:!!subtree, attributes:!!attributes,
                characterData:!!characterData, attributeOldValue:!!attributeOldValue,
                characterDataOldValue:!!characterDataOldValue, filter});
            mutationTargets.set(id, listeners);
        }
        disconnect() {
            const state = observerStates.get(this);
            for (const [id, listeners] of mutationTargets) {
                if (listeners.get(state)?.childList) childListeners--;
                if (listeners.delete(state)) registrations--;
                if (!listeners.size) mutationTargets.delete(id);
            }
            pendingObservers.delete(state);
            takeMutationRecords(state);
        }
        takeRecords() { return takeMutationRecords(observerStates.get(this)); }
    }
    function interested(target, type, name) {
        const matches = new Map();
        if (!target || target === document) return matches;
        const index = target[nodeId];
        for (const id of invoke("mutationPath", index)) {
            const listeners = mutationTargets.get(id);
            if (!listeners) continue;
            for (const [state, options] of listeners) {
                if (!options[type] || (index !== id && !options.subtree)) continue;
                if (type === "attributes" && options.filter && !options.filter.has(name)) continue;
                const old = type === "attributes" ? options.attributeOldValue :
                    type === "characterData" && options.characterDataOldValue;
                matches.set(state, matches.get(state) || old);
            }
        }
        return matches;
    }
    function prepareRecords(changes) {
        const additions = [];
        let count = queuedRecords, refs = queuedNodes, text = queuedText;
        for (const {matches, fields, old} of changes) {
            for (const [state, wantsOld] of matches) {
                const oldValue = wantsOld ? old : null;
                refs += (fields.addedNodes?.length ?? 0) + (fields.removedNodes?.length ?? 0);
                text += oldValue?.length ?? 0;
                if (++count > 1024 || refs > 8192 || text > 262144)
                    throw new RangeError("mutation queue limit exceeded");
                additions.push([state, new MutationRecord(observerStates, {...fields, oldValue})]);
            }
        }
        return () => {
            for (const [state, record] of additions) {
                state.records.push(record);
                pendingObservers.add(state);
            }
            queuedRecords = count;
            queuedNodes = refs;
            queuedText = text;
            if (additions.length) queueDelivery();
        };
    }
    function mutationChildren(parent) { return invoke("mutationChildren", parent[nodeId]).map(node); }
    function frameRecords(records) {
        const changes = [];
        for (const [index, op, data] of records) {
            const text = op === "text";
            const child = text ? null : node(data);
            const target = text ? node([index, 3]) : child.parentNode;
            const type = text ? "characterData" : "childList";
            const matches = interested(target, type);
            if (!matches.size) continue;
            if (text) changes.push({matches, old:data, fields:{target, type}});
            else {
                changes.push({matches, fields:{target, type, addedNodes:mutationList([child]),
                    removedNodes:emptyNodes, previousSibling:child.previousSibling, nextSibling:null}});
            }
        }
        if (changes.length) prepareRecords(changes)();
    }
    function planMutation(op, index, key, value) {
        let target = nodes.get(index);
        if (!target) return;
        if (op === "setFieldValue") {
            if (!invoke("reflectsValue", index)) return;
            key = "value";
            op = "set";
        }
        if (op === "set" || op === "unset" || op === "setData") {
            const type = op === "setData" ? "characterData" : "attributes";
            const attributeName = type === "attributes" ? key : null;
            const matches = interested(target, type, attributeName);
            if (!matches.size) return;
            if (op === "unset" && !invoke("mutationOld", index, key, "exists")) return;
            let old = null;
            if ([...matches.values()].some(Boolean)) {
                old = invoke("mutationOld", index, attributeName || "");
                if (op === "setData" && codeUnits.has(target)) old = codeUnits.get(target);
            }
            return prepareRecords([{matches, old, fields:{target, type, attributeName}}]);
        }
        if (!childListeners) return;
        const changes = [];
        let planned = queuedRecords;
        function change(parent, matches, added, removed, previousSibling = null, nextSibling = null) {
            if (!matches.size || !(added.length || removed.length)) return;
            planned += matches.size;
            if (planned > 1024) throw new RangeError("mutation queue limit exceeded");
            changes.push({matches, fields:{target:parent, type:"childList", previousSibling, nextSibling,
                addedNodes:mutationList(added), removedNodes:mutationList(removed)}});
        }
        if (op === "remove") {
            const parent = target.parentNode;
            if (!parent) return;
            change(parent, interested(parent, "childList"), [], [target], target.previousSibling, target.nextSibling);
            return prepareRecords(changes);
        }
        if (op === "setText" || op === "setHtml" || op === "adjacent" || op === "frameWrite") {
            if (op === "setHtml" && target instanceof HTMLTemplateElement) target = target.content;
            const anchor = target;
            if (op === "adjacent" && (key === "beforebegin" || key === "afterend")) target = anchor.parentNode;
            const matches = interested(target, "childList");
            if (!matches.size) return;
            const removed = op === "adjacent" ? [] : mutationChildren(target);
            let prev = null, next = null;
            if (op === "adjacent") {
                if (key === "afterbegin") next = target.firstChild;
                if (key === "beforeend") prev = target.lastChild;
                if (key === "beforebegin") { prev = anchor.previousSibling; next = anchor; }
                if (key === "afterend") { prev = anchor; next = anchor.nextSibling; }
            }
            return () => {
                const all = mutationChildren(target);
                if (op === "frameWrite") {
                    const before = new Set(removed), after = new Set(all);
                    change(target, matches, all.filter(n => !before.has(n)), removed.filter(n => !after.has(n)));
                } else {
                    change(target, matches, all.slice(prev ? all.indexOf(prev) + 1 : 0,
                        next ? all.indexOf(next) : all.length), removed, prev, next);
                }
                prepareRecords(changes)();
            };
        }
        const action = op === "editChildren" ? key : op;
        const incoming = (op === "editChildren" ? parse(value) : [Number(key)]).map(id => nodes.get(id));
        const anchor = action === "before" || action === "replaceChild" ? nodes.get(Number(value)) : null;
        const matches = interested(target, "childList");
        if (anchor && incoming[0] === anchor) {
            const prev = anchor.previousSibling, next = anchor.nextSibling;
            change(target, matches, [], [anchor], prev, next);
            change(target, matches, [anchor], [], prev, next);
            return prepareRecords(changes);
        }
        const moved = new Set(), fragments = new Set();
        for (const child of incoming) {
            if (child instanceof DocumentFragment) {
                if (fragments.has(child)) continue;
                fragments.add(child);
                const members = mutationChildren(child).filter(member => !moved.has(member));
                change(child, interested(child, "childList"), [], members);
                for (const member of members) moved.add(member);
            } else if (moved.delete(child)) {
                moved.add(child);
            } else {
                const parent = child.parentNode;
                if (parent && !(action === "replace" && parent === target && incoming.length === 1)) {
                    let prev = child.previousSibling, next = child.nextSibling;
                    while (prev && moved.has(prev)) prev = prev.previousSibling;
                    while (next && moved.has(next)) next = next.nextSibling;
                    change(parent, interested(parent, "childList"), [], [child], prev, next);
                }
                moved.add(child);
            }
            if (moved.size > 4096) throw new RangeError("mutation child limit exceeded");
        }
        if (matches.size) {
            const removed = action === "replaceChild" ? [anchor] : action === "replace" ?
                mutationChildren(target).filter(n => incoming.length === 1 || !moved.has(n)) : [];
            let prev = action === "append" ? target.lastChild : anchor?.previousSibling;
            let next = action === "prepend" ? target.firstChild :
                action === "before" ? anchor : anchor?.nextSibling;
            while (prev && moved.has(prev)) prev = prev.previousSibling;
            while (next && moved.has(next)) next = next.nextSibling;
            change(target, matches, [...moved], removed, prev, next);
        }
        return prepareRecords(changes);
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
        // Inserting a subtree or fragment can connect any number of
        // previously detached scripts. Parser and innerHTML nodes are inert.
        if (detachedScripts.size)
            for (const script of detachedScripts) prepareScript(script);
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
        get textContent() {
            const value = invoke("text", this[nodeId]);
            if (!codeUnits.size || !value.includes("\uFFFD")) return value;
            const parts = [], pending = this.childNodes.reverse();
            while (pending.length) {
                const n = pending.pop();
                if (n instanceof Text) parts.push(n.data);
                else if (n instanceof Element) {
                    const children = n.childNodes;
                    for (let i = children.length - 1; i >= 0; i--) pending.push(children[i]);
                }
            }
            return parts.join("");
        }
        set textContent(value) {
            const text = String(value ?? ""), scalar = scalarString(text);
            invoke("setText", this[nodeId], scalar);
            if (text !== scalar && this.firstChild instanceof Text) codeUnits.set(this.firstChild, text);
        }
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
    function activeIn(tree) {
        for (let active = node(invoke("active")); active;) {
            const root = active.getRootNode();
            if (root === tree) return active;
            active = shadowData.get(root)?.host;
        }
        return null;
    }
    class ShadowRoot extends DocumentFragment {
        constructor(token, index, host, mode, declarative = false) {
            if (token !== shadowData) throw new TypeError("Illegal constructor");
            super(nodeId, index);
            shadowData.set(this, {host, mode, declarative});
            shadowRoots.set(host, this);
        }
        get host() { return shadowData.get(this).host; }
        get mode() { return shadowData.get(this).mode; }
        get slotAssignment() { return "named"; }
        get activeElement() { return activeIn(this); }
        get innerHTML() { return invoke("html", this[nodeId]); }
        set innerHTML(value) { invoke("setHtml", this[nodeId], value === null ? "" : value); }
    }
    const reservedNames = new Set(["annotation-xml", "color-profile", "font-face", "font-face-src",
        "font-face-uri", "font-face-format", "font-face-name", "missing-glyph"]);
    function attributeName(element, key) {
        return foreignNamespaces.has(element) ? String(key) : String(key).toLowerCase();
    }
    class Element extends Container {
        get previousElementSibling() { return node(invoke("previousElementSibling", this[nodeId])); }
        get nextElementSibling() { return node(invoke("nextElementSibling", this[nodeId])); }
        attachShadow(options) {
            const mode = String(options?.mode);
            if (mode !== "open" && mode !== "closed") throw new TypeError("Expected open or closed mode");
            const assignment = options.slotAssignment === undefined ? "named" : String(options.slotAssignment);
            if (assignment !== "named" && assignment !== "manual") throw new TypeError("Invalid slot assignment");
            if (assignment !== "named" || options.delegatesFocus || options.clonable || options.serializable)
                throw new DOMException("Unsupported shadow options", "NotSupportedError");
            const existing = shadowRoots.get(this);
            if (existing) {
                const data = shadowData.get(existing);
                if (!data.declarative || data.mode !== mode)
                    throw new DOMException("Cannot attach shadow root", "NotSupportedError");
                // Claim the parsed tree once. Commit through the normal edit
                // path so observer records and disconnect callbacks survive.
                data.declarative = false;
                try { invoke("setText", existing[nodeId], ""); }
                catch (error) { data.declarative = true; throw error; }
                return existing;
            }
            const id = invoke("attachShadow", childHandle(this));
            if (id == null) throw new DOMException("Cannot attach shadow root", "NotSupportedError");
            return new ShadowRoot(shadowData, id, this, mode);
        }
        get shadowRoot() {
            const root = shadowRoots.get(this);
            return shadowData.get(root)?.mode === "open" ? root : null;
        }
        get assignedSlot() { return findSlot(this, this.parentNode, true); }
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
        get tagName() { return foreignNamespaces.has(this) ? this.localName : this.localName.toUpperCase(); }
        get nodeName() { return this.tagName; }
        get nodeType() { return 1; }
        get namespaceURI() { return foreignNamespaces.get(this) ?? "http://www.w3.org/1999/xhtml"; }
        get attributes() { return invoke("attributes", this[nodeId]).map(([name, value]) => ({name, value})); }
        hasAttributes() { return invoke("hasAttributes", this[nodeId]); }
        getAttributeNames() { return invoke("attributeNames", this[nodeId]); }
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
        getAttribute(key) { return invoke("attr", this[nodeId], attributeName(this, key)); }
        hasAttribute(key) { return this.getAttribute(key) !== null; }
        setAttribute(key, value) { invoke("set", this[nodeId], attributeName(this, key), value); }
        removeAttribute(key) { invoke("unset", this[nodeId], attributeName(this, key)); }
        focus() { moveFocus(this); }
        blur() { if (activeIn(this.getRootNode()) === this) moveFocus(null); }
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
        get defaultValue() {
            return this.tagName === "TEXTAREA" ? this.textContent : this.getAttribute("value") ?? "";
        }
        set defaultValue(value) {
            if (this.tagName === "TEXTAREA") this.textContent = String(value);
            else this.setAttribute("value", value);
        }
        get value() {
            if (this.tagName === "SELECT") return invoke("options", this[nodeId], "value");
            if (this.tagName === "OPTION") return invoke("optionValue", this[nodeId]);
            const value = this.tagName === "INPUT" || this.tagName === "TEXTAREA" ?
                invoke("fieldValue", this[nodeId]) : this.getAttribute("value");
            if (value && this.tagName === "INPUT") {
                const type = this.type.toLowerCase();
                if (type === "number" && !Number.isFinite(numeric(value))) return "";
                if (type === "email" || type === "url") return value.replace(/[\n\r]/g, "").trim();
            }
            if (value != null) return value;
            if (this.tagName === "INPUT" && ["checkbox","radio"].includes(this.type.toLowerCase())) return "on";
            if (this.tagName === "TEXTAREA") return this.textContent;
            return "";
        }
        set value(v) {
            if (this.tagName === "SELECT") invoke("selectValue", this[nodeId], v);
            else {
                const value = String(v), changed = textField(this) && value !== this.value;
                if (this.tagName === "INPUT" || this.tagName === "TEXTAREA")
                    invoke("setFieldValue", this[nodeId], value);
                else this.setAttribute("value", value);
                editedByUser.delete(this);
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
        get willValidate() { return candidate(this); }
        get validity() {
            if (!validityStates.has(this)) validityStates.set(this, new ValidityState(validityFields, this));
            return validityStates.get(this);
        }
        get validationMessage() {
            if (!candidate(this)) return "";
            if (validationMessages.has(this)) return validationMessages.get(this);
            const issues = validity(this);
            return messages[Object.keys(messages).find(key => issues[key])] || "";
        }
        setCustomValidity(message) {
            message = String(message);
            if ((validationMessages.get(this) || "") === message) return;
            invoke("customValidity", this[nodeId], message);
            if (message) validationMessages.set(this, message);
            else validationMessages.delete(this);
        }
        checkValidity() { return validate(this, false); }
        reportValidity() { return validate(this, true); }
        get checked() { return invoke("checked", this[nodeId]); }
        set checked(value) { invoke("setChecked", this[nodeId], !!value); }
        click() {
            if (observing) { rejectObservation(); return; }
            if (invoke("fieldDisabled", this[nodeId])) return;
            const start = submissions;
            const type = this.type.toLowerCase();
            const choice = this.tagName === "INPUT" && ["checkbox","radio"].includes(type);
            const checked = choice && this.checked;
            const previous = choice && type === "radio" && node(invoke("checkedPeer", this[nodeId]));
            const changed = choice && (type === "checkbox" || !checked);
            // Click listeners observe the proposed state. Cancellation restores it.
            if (changed) this.checked = !checked;
            if (!this.dispatchEvent(new Event("click", {bubbles:true, cancelable:true, composed:true}))) {
                if (changed) {
                    this.checked = checked;
                    if (previous && previous.isConnected && previous.ownerDocument === this.ownerDocument)
                        previous.checked = true;
                }
                return;
            }
            const primary = onActivePage(this);
            if (!primary && !(this.isConnected && documentInfo.get(this.ownerDocument)?.slot)) return;
            if (this.tagName === "LABEL" && !activatingLabels.has(this) && submissions === start && !navigation) {
                // Resolve the current association after the cancellable label
                // event. A handler may remove the control or change "for".
                const field = labelControl(this);
                if (field && !invoke("fieldDisabled", field[nodeId])) {
                    activatingLabels.add(this);
                    try {
                        if (primary) field.focus();
                        if (field.isConnected && field.ownerDocument === this.ownerDocument &&
                            labelControl(this) === field) field.click();
                    } finally { activatingLabels.delete(this); }
                }
            }
            if (!primary) {
                if (changed) emitInput(this);
                return;
            }
            if (this.tagName === "A" && this.hasAttribute("href")) {
                if (activation && this.getAttribute("target")?.toLowerCase() === "_blank") {
                    if (activation.control === this) openWindow(this.getAttribute("href"));
                    return;
                }
                const url = invoke("resolveURL", -1, this.getAttribute("href"));
                if (url.includes("#") && sameDocument(url)) changeFragment(url);
                else navigation = {url};
            }
            // A handler can already have submitted, including via requestSubmit().
            if (isSubmit(this) && !navigation && submissions === start && !invoke("fieldDisabled", this[nodeId]))
                this.form?.requestSubmit(this);
            if ((this.tagName === "BUTTON" || this.tagName === "INPUT") &&
                this.type.toLowerCase() === "reset" && !invoke("fieldDisabled", this[nodeId]))
                this.form?.reset();
            if (changed) emitInput(this);
        }
        reset() {
            if (this.tagName !== "FORM" || resetting.has(this)) return;
            resetting.add(this);
            try {
                if (!this.dispatchEvent(new Event("reset", {bubbles:true, cancelable:true}))) return;
                for (const index of invoke("resetForm", this[nodeId])) {
                    const field = nodes.get(index);
                    if (!field) continue;
                    selections.delete(field);
                    edited.delete(field);
                    editedByUser.delete(field);
                }
            } finally { resetting.delete(this); }
        }
        requestSubmit(submitter = null) {
            checkSubmitter(this, submitter);
            if (submitting.has(this) || constructingForms.has(this) || !onActivePage(this)) return;
            const attempt = ++submissions;
            submitting.add(this);
            try {
                if (!this.noValidate && !submitter?.formNoValidate && !validate(this, true)) return;
                const event = new SubmitEvent("submit", {bubbles:true, cancelable:true, submitter});
                if (this.dispatchEvent(event) && submissions === attempt) submitForm(this, submitter);
            } finally { submitting.delete(this); }
        }
        // Direct submit bypasses interactive validation and the submit event.
        submit() { submissions++; submitForm(this, null); }
        get method() { return formMethod(this.getAttribute("method")); }
        set method(value) { this.setAttribute("method", value); }
        get formMethod() { return this.hasAttribute("formmethod") ? formMethod(this.getAttribute("formmethod")) : ""; }
        set formMethod(value) { this.setAttribute("formmethod", value); }
        get formAction() { return invoke("resolveURL", -1, this.getAttribute("formaction") || address.href); }
        set formAction(value) { this.setAttribute("formaction", value); }
    }
    // Check the actual namespace and tag without a host round trip every
    // time a handle is wrapped. These interfaces describe existing nodes,
    // not embedded browsing contexts or graphical rendering.
    // A definition belongs to one document. Keep the original wrapper
    // when upgrading so existing listeners, references and shadow roots
    // survive a definition registered after the page was parsed.
    const constructors = new Map(), customState = new WeakMap(), waiting = new Map();
    const customName = name => name.length <= 128 &&
        /^[a-z][a-z0-9_.-]*-[a-z0-9_.-]*$/.test(name) && !reservedNames.has(name);
    let registering = false;
    function customError(error) {
        if (error?.name === "InternalError") throw error;
        windowEvents.dispatchEvent(new Event("error", {cancelable:true}));
    }
    function reaction(element, callback, ...args) {
        if (!callback) return;
        try { Reflect.apply(callback, element, args); }
        catch (error) { customError(error); }
    }
    function upgradeElement(element) {
        if (customState.has(element) || foreignNamespaces.has(element)) return;
        const definition = customDefinitions.get(localNames.get(element));
        if (!definition) return;
        const id = element[nodeId];
        const initial = definition.observed.size ? invoke("attributes", id)
            .filter(([name]) => definition.observed.has(name)) : [];
        const connected = invoke("connected", id);
        // A failed constructor must never run a second time on the same node.
        customState.set(element, null);
        const entry = {element, constructed:false};
        definition.stack.push(entry);
        try {
            const result = Reflect.construct(definition.ctor, []);
            if (!entry.constructed || result !== element) throw new TypeError("Invalid custom element");
        } catch (error) {
            customError(error);
            return;
        } finally {
            definition.stack.pop();
        }
        customState.set(element, definition);
        for (const [name, value] of initial)
            reaction(element, definition.attributeChangedCallback, name, null, value, null);
        if (connected) reaction(element, definition.connectedCallback);
    }
    function candidates(id, children = false, name = "") {
        return invoke("customCandidates", id, children ? "children" : "", name).map(node);
    }
    function upgradeTree(root, name = "") {
        if (!customDefinitions.size) return;
        const id = root === document ? -1 : childHandle(root);
        for (const element of candidates(id, false, name)) upgradeElement(element);
    }
    class CustomElementRegistry {
        constructor(token) {
            if (token !== customDefinitions) throw new TypeError("Illegal constructor");
        }
        define(name, ctor, options) {
            name = String(name);
            if (!customName(name)) throw new DOMException("Invalid custom element name", "SyntaxError");
            if (typeof ctor !== "function" || !ctor.prototype) throw new TypeError("Expected constructor");
            if (registering || options?.extends !== undefined || customDefinitions.has(name) ||
                    constructors.has(ctor))
                throw new DOMException("Unsupported or duplicate definition", "NotSupportedError");
            if (customDefinitions.size >= 256) throw new RangeError("custom element definition limit exceeded");
            const definition = {name, ctor, stack:[], observed:new Set()};
            registering = true;
            try {
                const proto = ctor.prototype;
                for (const key of ["connectedCallback", "disconnectedCallback", "attributeChangedCallback"]) {
                    const fn = proto[key];
                    if (fn !== undefined && typeof fn !== "function") throw new TypeError("Invalid lifecycle callback");
                    definition[key] = fn;
                }
                if (definition.attributeChangedCallback) {
                    const attributes = ctor.observedAttributes;
                    if (attributes !== undefined) {
                        let count = 0;
                        for (const attribute of attributes) {
                            const key = String(attribute);
                            if (++count > 64 || key.length > 128)
                                throw new RangeError("observed attribute limit exceeded");
                            definition.observed.add(key);
                        }
                    }
                }
            } finally { registering = false; }
            const existing = candidates(-1, false, name);
            customDefinitions.set(name, definition);
            constructors.set(ctor, definition);
            // Queue existing whenDefined handlers before promise jobs created
            // by upgrade reactions. The reactions themselves run synchronously.
            if (waiting.has(name)) {
                waiting.get(name).resolve(ctor);
                waiting.delete(name);
            }
            for (const element of existing) upgradeElement(element);
        }
        get(name) { return customDefinitions.get(String(name))?.ctor; }
        getName(ctor) { return constructors.get(ctor)?.name ?? null; }
        whenDefined(name) {
            try { name = String(name); } catch (error) { return Promise.reject(error); }
            if (!customName(name)) return Promise.reject(new DOMException("Invalid custom element name", "SyntaxError"));
            if (customDefinitions.has(name)) return Promise.resolve(customDefinitions.get(name).ctor);
            if (!waiting.has(name)) {
                if (waiting.size >= 256) return Promise.reject(new RangeError("pending definition limit exceeded"));
                let resolve;
                const promise = new Promise(fn => { resolve = fn; });
                waiting.set(name, {resolve, promise});
            }
            return waiting.get(name).promise;
        }
        upgrade(root) {
            if (root !== document) childHandle(root);
            upgradeTree(root);
        }
    }
    const customElements = new CustomElementRegistry(customDefinitions);

    // Capture only subtrees touched by this operation. Reactions run after
    // the native edit and observer bookkeeping both succeeded.
    function planReactions(op, index, key, value) {
        const target = nodes.get(index);
        if (!target || op === "setData" || op === "setFieldValue") return;
        if (op === "set" || op === "unset") {
            const def = customState.get(target);
            if (!def?.observed.has(key)) return;
            const previous = invoke("mutationOld", index, key);
            if (previous === null && op === "unset") return;
            return () => reaction(target, def.attributeChangedCallback, key, previous,
                op === "unset" ? null : value, null);
        }
        const removed = new Set(), added = new Set();
        function collect(id, children, incoming) {
            for (const element of candidates(id, children)) {
                if (customState.get(element) && onActivePage(element)) removed.add(element);
                if (incoming) added.add(element);
                if (removed.size > 4096 || added.size > 4096)
                    throw new RangeError("custom element candidate limit exceeded");
            }
        }
        let parsed = null;
        if (op === "adjacent") {
            const parent = (key === "beforebegin" || key === "afterend") ? target.parentNode : target;
            if (!parent || parent === document) return;
            const old = new Set(candidates(parent[nodeId], true));
            parsed = () => candidates(parent[nodeId], true).filter(child => !old.has(child));
        } else if (op === "setHtml" || op === "setText") {
            if (op === "setHtml" && target instanceof HTMLTemplateElement) return;
            collect(index, true, false);
            if (op === "setHtml") parsed = () => candidates(index, true);
        } else if (op === "remove") {
            collect(index, false, false);
        } else {
            if (op === "replaceChild") collect(Number(value), false, false);
            if (op === "editChildren" && key === "replace") collect(index, true, false);
            const incoming = op === "editChildren" ? parse(value) : [Number(key)];
            for (const id of new Set(incoming)) collect(id, false, true);
        }
        return () => {
            const created = parsed?.();
            for (const element of removed) reaction(element, customState.get(element).disconnectedCallback);
            for (const element of added) {
                if (!onActivePage(element)) continue;
                const def = customState.get(element);
                if (def) reaction(element, def.connectedCallback);
                else upgradeElement(element);
            }
            if (created && target.ownerDocument === document)
                for (const element of created) upgradeElement(element);
        };
    }

    class HTMLElement extends Element {
        constructor(index, token) {
            if (token === wrapping) {
                super(index);
                return;
            }
            const definition = constructors.get(new.target);
            if (!definition) throw new TypeError("Illegal constructor");
            const entry = definition.stack.at(-1);
            if (entry?.constructed) throw new TypeError("Element already constructed");
            const element = entry ? entry.element : node(invoke("create", -1, definition.name));
            if (entry) entry.constructed = true;
            else customState.set(element, definition);
            return Object.setPrototypeOf(element, new.target.prototype);
        }
        static [Symbol.hasInstance](node) {
            if (this !== HTMLElement) return Function.prototype[Symbol.hasInstance].call(this, node);
            return node instanceof Element && node.namespaceURI === "http://www.w3.org/1999/xhtml";
        }
    }
    // Audio and video expose a DOM, but playback is always denied. In
    // particular, play() must reach a page's promise rejection handler
    // without queuing a resource or pretending that playback succeeded.
    class HTMLMediaElement extends HTMLElement {
        #muted = invoke("attr", this[nodeId], "muted") !== null;
        #start = 0;
        get paused() { return true; }
        get ended() { return false; }
        get seeking() { return false; }
        get error() { return null; }
        get currentSrc() { return ""; }
        get networkState() { return 0; }
        get readyState() { return 0; }
        get duration() { return NaN; }
        get currentTime() { return this.#start; }
        set currentTime(value) {
            value = +value;
            if (!Number.isFinite(value)) throw new TypeError("Expected a finite time");
            this.#start = value;
        }
        get muted() { return this.#muted; }
        set muted(value) {
            const changed = this.muted !== !!value;
            this.#muted = !!value;
            if (changed) enqueue({delay:0}, () => this.dispatchEvent(new Event("volumechange")));
        }
        get preload() {
            const hint = this.getAttribute("preload")?.toLowerCase();
            if (hint === "" || hint === "auto") return "auto";
            return hint === "none" ? "none" : "metadata";
        }
        set preload(value) { this.setAttribute("preload", value); }
        canPlayType(type) {
            if (!arguments.length) throw new TypeError("Expected a media type");
            String(type);
            return "";
        }
        play() {
            return Promise.reject(new DOMException("Media playback is disabled.", "NotAllowedError"));
        }
        pause() {}
        load() {}
    }
    defineConstants(HTMLMediaElement, {
        NETWORK_EMPTY:0, NETWORK_IDLE:1, NETWORK_LOADING:2, NETWORK_NO_SOURCE:3,
        HAVE_NOTHING:0, HAVE_METADATA:1, HAVE_CURRENT_DATA:2, HAVE_FUTURE_DATA:3, HAVE_ENOUGH_DATA:4
    });
    class HTMLAudioElement extends HTMLMediaElement {}
    class HTMLVideoElement extends HTMLMediaElement {
        get videoWidth() { return 0; }
        get videoHeight() { return 0; }
    }
    for (const key of ["controls", "autoplay", "loop", "defaultMuted", "playsInline"]) {
        const type = key === "playsInline" ? HTMLVideoElement : HTMLMediaElement;
        const name = key === "defaultMuted" ? "muted" : key.toLowerCase();
        Object.defineProperty(type.prototype, key, {
            configurable:true, enumerable:true,
            get() { return this.hasAttribute(name); },
            set(value) { if (value) this.setAttribute(name, ""); else this.removeAttribute(name); }
        });
    }
    function Audio(src) {
        if (!new.target) throw new TypeError("Audio requires new");
        const audio = document.createElement("audio");
        audio.preload = "auto";
        if (src !== undefined) audio.src = src;
        return audio;
    }
    Audio.prototype = HTMLAudioElement.prototype;

    class HTMLTemplateElement extends HTMLElement {
        static [Symbol.hasInstance](node) {
            return node instanceof HTMLElement && node.localName === "template";
        }
        get content() { return node(invoke("content", this[nodeId])); }
    }
    // Resolve current direct children without reparenting. Only the first
    // slot with a matching name can receive a given child.
    function slotName(child) {
        return child instanceof Element ? child.slot : child instanceof Text ? "" : null;
    }
    function firstSlot(root, name) {
        return root.querySelectorAll("slot").find(slot => slot instanceof HTMLSlotElement && slot.name === name) || null;
    }
    function findSlot(child, parent, openOnly) {
        const root = shadowRoots.get(parent);
        if (!root || (openOnly && shadowData.get(root).mode !== "open")) return null;
        const name = slotName(child);
        return name === null ? null : firstSlot(root, name);
    }
    function assigned(slot, fallback) {
        const root = slot.getRootNode();
        if (!shadowData.has(root)) return [];
        const name = slot.name;
        if (firstSlot(root, name) === slot) {
            const children = root.host.childNodes.filter(child => slotName(child) === name);
            if (children.length) return children;
        }
        return fallback ? slot.childNodes.filter(child => slotName(child) !== null) : [];
    }
    class HTMLSlotElement extends HTMLElement {
        static [Symbol.hasInstance](node) {
            return node instanceof HTMLElement && node.localName === "slot";
        }
        assignedNodes(options) {
            if (!options?.flatten) return assigned(this, false);
            const result = [], pending = assigned(this, true).reverse();
            while (pending.length) {
                const child = pending.pop();
                if (child instanceof HTMLSlotElement && shadowData.has(child.getRootNode())) {
                    for (const item of assigned(child, true).reverse()) pending.push(item);
                } else result.push(child);
            }
            return result;
        }
        assignedElements(options) { return this.assignedNodes(options).filter(child => child instanceof Element); }
    }
    const freshScripts = new WeakSet(), detachedScripts = new Set();
    let loadingScripts = 0;
    function prepareScript(script) {
        // Keep the insertion scan empty for ordinary DOM edits. Only newly
        // created scripts with a source that are waiting to connect need it.
        if (!onActivePage(script) || script.closest("template")) {
            if (detachedScripts.size >= 64 && !detachedScripts.has(script))
                throw new RangeError("too many detached scripts");
            detachedScripts.add(script);
            return;
        }
        detachedScripts.delete(script);
        if (!script.hasAttribute("src")) return;
        const type = script.type.trim().toLowerCase();
        if (!["", "text/javascript", "application/javascript"].includes(type)) return;
        // Snapshot the source once. A move or later src mutation must not
        // schedule the same element twice, even before the first response.
        freshScripts.delete(script);
        if (script.noModule) return;
        const src = script.getAttribute("src").trim();
        let classic = "";
        if (src && !script.integrity) {
            try { classic = invoke("resolveURL", -1, src); }
            catch { /* Invalid URLs fail asynchronously like fetch errors. */ }
        }
        const id = enqueue({classic}, result => {
            --loadingScripts;
            if (observing && (result.error || result.scriptError)) rejectObservation();
            // A script that threw was still fetched. Report its exception to
            // the window without exposing the exception or page source.
            if (result.scriptError) windowEvents.dispatchEvent(new Event("error", {cancelable:true}));
            script.dispatchEvent(new Event(result.error ? "error" : "load"));
        });
        pending.get(id).script = script;
        ++loadingScripts;
    }
    class HTMLStyleElement extends HTMLElement {
        get media() { return this.getAttribute("media") ?? ""; }
        set media(value) { this.setAttribute("media", value); }
    }
    class HTMLScriptElement extends HTMLElement {
        static [Symbol.hasInstance](node) {
            return node instanceof HTMLElement && node.localName === "script";
        }
        get noModule() { return this.hasAttribute("nomodule"); }
        set noModule(value) {
            if (value) this.setAttribute("nomodule", "");
            else this.removeAttribute("nomodule");
        }
        get integrity() { return this.getAttribute("integrity") ?? ""; }
        set integrity(value) { this.setAttribute("integrity", value); }
        setAttribute(key, value) {
            key = String(key).toLowerCase();
            super.setAttribute(key, value);
            if (key === "src" && freshScripts.has(this)) prepareScript(this);
        }
        removeAttribute(key) {
            key = String(key).toLowerCase();
            super.removeAttribute(key);
            if (key === "src") detachedScripts.delete(this);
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
    for (const proto of [Element.prototype, ShadowRoot.prototype])
        Object.defineProperty(proto, "onslotchange", {value:null, writable:true, configurable:true});
    // String entries only. Preserve duplicate fields and their document order.
    const validationMessages = new WeakMap(), validityStates = new WeakMap(), validityFields = new WeakMap();
    const editedByUser = new WeakSet();
    const messages = {
        valueMissing:"Please fill out this field.",
        typeMismatch:"Please enter a valid value.",
        patternMismatch:"Please match the requested format.",
        tooLong:"Please shorten this text.",
        tooShort:"Please lengthen this text.",
        rangeUnderflow:"The value is below the minimum.",
        rangeOverflow:"The value is above the maximum.",
        stepMismatch:"Please enter a value matching the allowed step.",
        badInput:"Please enter a number."
    };
    function candidate(field) {
        const tag = field.tagName, type = field.type.toLowerCase();
        if (tag === "BUTTON" && !isSubmit(field)) return false;
        if (tag === "INPUT" && ["hidden", "button", "reset", "image"].includes(type)) return false;
        if ((tag === "INPUT" || tag === "TEXTAREA") && field.readOnly) return false;
        return ["BUTTON","INPUT","SELECT","TEXTAREA"].includes(tag) &&
            !invoke("fieldDisabled", field[nodeId]) && !field.closest("datalist");
    }
    function numeric(value) {
        if (!/^-?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(value)) return NaN;
        const number = Number(value);
        return Number.isFinite(number) ? number : NaN;
    }
    function numericIssues(field, value, issues) {
        const n = numeric(value), min = numeric(field.min), max = numeric(field.max);
        issues.rangeUnderflow = n < min;
        issues.rangeOverflow = n > max;
        if (field.step.toLowerCase() === "any") return;
        const initial = numeric(field.getAttribute("value"));
        const base = Number.isFinite(min) ? min : Number.isFinite(initial) ? initial : 0;
        const step = numeric(field.step), units = (n - base) / (step > 0 ? step : 1);
        // Decimal steps such as 0.1 cannot be represented exactly.
        issues.stepMismatch = Math.abs(units - Math.round(units)) > 1e-8;
    }
    const emailAddress = /^[a-z0-9.!#$%&'*+\/=?^_\x60{|}~-]+@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$/i;
    function textIssues(field, type, value, issues) {
        if (editedByUser.has(field)) {
            const min = field.getAttribute("minlength"), max = field.getAttribute("maxlength");
            issues.tooShort = /^\d+$/.test(min) && value.length < Number(min);
            issues.tooLong = /^\d+$/.test(max) && value.length > Number(max);
        }
        if (field.tagName !== "INPUT") return;
        const values = type === "email" && field.multiple ? value.split(",").map(v => v.trim()) : [value];
        if (type === "email") issues.typeMismatch = values.some(v => !emailAddress.test(v));
        if (type === "url") issues.typeMismatch = !URL.canParse(value);
        const pattern = field.getAttribute("pattern");
        if (pattern == null) return;
        if (pattern.length > 1024 || value.length > 8192) throw new RangeError("form pattern limit exceeded");
        let expression;
        try { expression = new RegExp("^(?:" + pattern + ")$", "u"); }
        catch { return; } // An invalid pattern imposes no constraint.
        issues.patternMismatch = values.some(v => !expression.test(v));
    }
    function validity(field) {
        const issues = {customError:validationMessages.has(field)};
        const tag = field.tagName, type = field.type.toLowerCase();
        if (tag === "INPUT" && type === "radio") {
            issues.valueMissing = invoke("radioMissing", field[nodeId]);
        } else if (tag === "SELECT") {
            issues.valueMissing = field.required && invoke("selectMissing", field[nodeId]);
        } else if (tag === "INPUT" && type === "checkbox") {
            issues.valueMissing = field.required && !field.checked;
        } else if (tag === "TEXTAREA" || (tag === "INPUT" && !["hidden","button","submit","reset","image","range","color"].includes(type))) {
            const value = field.value;
            issues.valueMissing = field.required && value === "" && candidate(field);
            if (value && tag === "INPUT" && type === "number") numericIssues(field, value, issues);
            else if (value && textField(field)) textIssues(field, type, value, issues);
        }
        issues.valid = !Object.values(issues).some(Boolean);
        return issues;
    }
    class ValidityState {
        constructor(token, field) {
            if (token !== validityFields) throw new TypeError("Illegal constructor");
            validityFields.set(this, field);
        }
    }
    // Keep one live ValidityState per control, including after form edits.
    for (const key of [...Object.keys(messages), "customError", "valid"])
        Object.defineProperty(ValidityState.prototype, key, {
            enumerable:true, get() { return !!validity(validityFields.get(this))[key]; }
        });
    function validate(subject, report) {
        const form = subject.tagName === "FORM";
        const fields = form ? invoke("fields", subject[nodeId]).map(node) : [subject];
        let valid = true, focus = null;
        for (const field of fields) {
            if ((form && field.form !== subject) || !candidate(field) || validity(field).valid) continue;
            valid = false;
            const unhandled = field.dispatchEvent(new Event("invalid", {cancelable:true}));
            if (report && unhandled && !focus && invoke("focusable", field[nodeId])) focus = field;
        }
        if (focus) focus.focus();
        return valid;
    }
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
    function checkSubmitter(form, submitter) {
        if (!(form instanceof HTMLElement) || form.tagName !== "FORM") throw new TypeError("expected a form");
        if (submitter == null) return;
        if (!(submitter instanceof HTMLElement) || !isSubmit(submitter)) throw new TypeError("expected a submit button");
        if (submitter.form !== form) throw new DOMException("Submitter belongs to another form", "NotFoundError");
    }
    function formMethod(raw) {
        const method = raw?.toLowerCase();
        return method === "post" || method === "dialog" ? method : "get";
    }
    function submitForm(form, submitter) {
        if (observing) { rejectObservation(); return; }
        if (!onActivePage(form) || constructingForms.has(form)) return;
        if ((submitter?.formMethod || form.method) === "dialog") {
            const dialog = form.closest("dialog");
            if (dialog instanceof HTMLDialogElement) dialog.close(submitter?.value);
            return;
        }
        const params = new URLSearchParams();
        const normalize = s => s.replace(/\r\n?|\n/g, "\r\n");
        for (const [key, value] of new FormData(form, submitter))
            params.append(normalize(key), normalize(value));
        const method = submitter?.formMethod || form.method;
        if (!onActivePage(form) || method === "dialog") return;
        const override = submitter?.getAttribute("formaction") ?? form.getAttribute("action");
        const action = invoke("resolveURL", -1, override || address.href);
        const post = method === "post", body = params.toString();
        const hash = action.includes("#") ? action.slice(action.indexOf("#")) : "";
        navigation = {url:post ? action : action.split(/[?#]/)[0] + "?" + body + hash,
                      post, body:post ? body : "", content_type:"application/x-www-form-urlencoded", form:true};
    }
    const constructingForms = new WeakSet();
    class FormData extends Pairs {
        constructor(form, submitter) {
            super();
            if (form === undefined) return;
            checkSubmitter(form, submitter);
            if (constructingForms.has(form)) throw new DOMException("Already constructing form data", "InvalidStateError");
            constructingForms.add(form);
            try {
                for (const field of invoke("fields", form[nodeId]).map(node)) {
                    const type = field.type.toLowerCase();
                    if (invoke("fieldDisabled", field[nodeId]) || field.closest("datalist")) continue;
                    if (field.tagName === "INPUT" && type === "image" && field === submitter) {
                        const prefix = field.name ? field.name + "." : "";
                        this.append(prefix + "x", "0");
                        this.append(prefix + "y", "0");
                        continue;
                    }
                    if (!field.name || ["file","reset","button","image"].includes(type)) continue;
                    if ((field.tagName === "BUTTON" || type === "submit") && field !== submitter) continue;
                    if ((type === "checkbox" || type === "radio") && !field.checked) continue;
                    if (field.tagName === "SELECT") {
                        for (const index of invoke("options", field[nodeId], "enabled"))
                            this.append(field.name, node(index).value);
                    } else this.append(field.name, field.value);
                }
                form.dispatchEvent(new FormDataEvent("formdata", {bubbles:true, formData:this}));
            } finally { constructingForms.delete(form); }
        }
    }
    const urls = new WeakMap(), owners = new WeakMap();
    function urlOperation(op, input, value) {
        try { return invoke(op, -1, input, value); }
        catch (error) { throw refusal(new TypeError(error.message)); }
    }
    // Keep one URLSearchParams object alive across href/search changes. A
    // rejected write must leave both views of the URL in their previous state.
    function syncParams(params) {
        const state = owners.get(params);
        if (!state) return;
        try {
            if (params.size > 4096) throw refusal(new TypeError("query size limit exceeded"));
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
        static createObjectURL(blob) { return blobs.create(blob); }
        static revokeObjectURL(url) {
            if (!arguments.length) throw new TypeError("expected an object URL");
            const text = `${url}`;
            try { blobs.revoke(invoke("resolveURL", -1, text)); }
            catch { /* Unparseable URLs have no entry. */ }
        }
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
    const urlParts = ["protocol","username","password","host","hostname","port","pathname","search","hash"];
    for (const key of ["href", ...urlParts]) {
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
    class HTMLAnchorElement extends HTMLElement {}
    class HTMLAreaElement extends HTMLElement {}
    // Hyperlinks share the URL parser but have no independent URL state.
    // Only a successful component write turns a relative href into an absolute one.
    for (const prototype of [HTMLAnchorElement.prototype, HTMLAreaElement.prototype]) {
        Object.defineProperties(prototype, {
            toString: {enumerable:true, configurable:true, writable:true,
                value() { return invoke("href", this[nodeId]); }},
            origin: {enumerable:true, configurable:true,
                get() { return invoke("href", this[nodeId], "fields")?.origin ?? ""; }}
        });
        for (const key of urlParts) {
            Object.defineProperty(prototype, key, {
                enumerable:true, configurable:true,
                get() {
                    const fields = invoke("href", this[nodeId], "fields");
                    return fields?.[key] ?? (key === "protocol" ? ":" : "");
                },
                set(value) {
                    const text = `${value}`;
                    const fields = invoke("href", this[nodeId], "fields");
                    if (!fields) return;
                    if ((key === "username" || key === "password" || key === "port") &&
                        (!fields.hostname || fields.protocol === "file:")) return;
                    // Opaque paths cannot be replaced and have no host.
                    if ((key === "host" || key === "hostname" || key === "pathname") &&
                        fields.href[fields.protocol.length] !== "/") return;
                    const next = urlOperation("setURL", fields.href, stringify([key, text]));
                    invoke("set", this[nodeId], "href", next.href);
                }
            });
        }
    }
    for (const prop of ["id", "alt", "name", "type", "className", "lang", "dir", "title", "slot", "min", "max", "step", "pattern"]) {
        const attr = prop === "className" ? "class" : prop;
        Object.defineProperty(Element.prototype, prop, {
            get() { return this.getAttribute(attr) ?? ""; },
            set(v) { this.setAttribute(attr, v); }
        });
    }
    for (const prop of ["disabled", "hidden", "multiple", "required", "readOnly", "noValidate", "formNoValidate"]) {
        const attr = prop.toLowerCase();
        Object.defineProperty(Element.prototype, prop, {
            get() { return this.hasAttribute(attr); },
            set(v) { if (v) this.setAttribute(attr,""); else this.removeAttribute(attr); }
        });
    }
    // The initial tree is already parsed. Keep a stable boundary before the
    // following sibling so repeated writes preserve order and node identity.
    // Each call is a complete fragment. Parsed script elements stay inert.
    let currentScriptId = null, parserBlocking = false, writePoint = null, headPoint = null;
    function writeFragment(parts, newline) {
        let html = "";
        for (const part of parts) html += `${part}`;
        if (newline) html += "\n";
        if (!parserBlocking || !html) return;
        if (!writePoint) {
            const script = node(currentScriptId);
            const parent = script.parentNode;
            if (!parent || !onActivePage(script)) return;
            if (localNames.get(parent) === "head") {
                // Body content written from the head precedes the original body.
                const body = document.body;
                if (!body) return;
                if (headPoint?.parent !== body) headPoint = {parent:body, next:body.firstChild};
                writePoint = headPoint;
            } else {
                writePoint = {parent, next:script.nextSibling};
            }
        }
        const {parent, next} = writePoint;
        if (next && next.parentNode === parent) invoke("adjacent", next[nodeId], "beforebegin", html);
        else invoke("adjacent", parent[nodeId], "beforeend", html);
    }
    // Detached documents share the page budget, but have no browsing context.
    // Register the document before creating any wrappers for its children.
    let hasAuxiliary = false;
    const documentInfo = new WeakMap();
    function parsedDocument(source, kind) {
        return wrapDocument(invoke("parseHTML", -1, source, kind));
    }
    function wrapDocument([index, url, mode]) {
        const doc = new Document(index, wrapping);
        documentInfo.set(doc, {__proto__:null, url, mode});
        nodes.set(index, doc);
        hasAuxiliary = true;
        return doc;
    }
    class DOMParser {
        parseFromString(source, type) {
            if (arguments.length < 2) throw new TypeError("Expected markup and a MIME type");
            const text = String(source), mime = String(type);
            if (mime === "text/html") return parsedDocument(text, "parse");
            if (["application/xhtml+xml", "application/xml", "text/xml", "image/svg+xml"].includes(mime))
                throw new DOMException("XML parsing is unsupported", "NotSupportedError");
            throw new TypeError("Unsupported MIME type");
        }
    }
    class DOMImplementation {
        constructor(token) {
            if (token !== wrapping) throw new TypeError("Illegal constructor");
        }
        createHTMLDocument(title) {
            const doc = parsedDocument("<!doctype html><html><head></head><body></body></html>", "blank");
            if (title !== undefined) doc.title = String(title);
            return doc;
        }
    }
    class DocumentType extends Node {
        get nodeType() { return 10; }
        get nodeName() { return this.name; }
        get name() { return invoke("doctype", this[nodeId])[0]; }
        get publicId() { return invoke("doctype", this[nodeId])[1]; }
        get systemId() { return invoke("doctype", this[nodeId])[2]; }
        get textContent() { return null; }
    }
    const {TreeWalker, NodeFilter, create:createWalker} = makeTraversal(positionHandle, DOMException);
    class Document extends Parent {
        constructor(index, token) {
            if (token !== wrapping) throw new DOMException("XML documents are unsupported", "NotSupportedError");
            super(index);
        }
        get implementation() { return documentInfo.get(this).implementation ??= new DOMImplementation(wrapping); }
        get URL() { return this === document ? address.href : documentInfo.get(this).url; }
        get documentURI() { return this.URL; }
        get location() { return documentInfo.get(this).view?.location ?? null; }
        get contentType() { return "text/html"; }
        get characterSet() { return "UTF-8"; }
        get charset() { return this.characterSet; }
        get referrer() { return ""; }
        get currentScript() { return this === document ? node(currentScriptId) : null; }
        open() {
            if (this === document && parserBlocking) return this;
            return inlineFrames.open(this);
        }
        close() { if (this !== document) inlineFrames.close(this); }
        write(...parts) {
            if (this === document) writeFragment(parts, false);
            else inlineFrames.write(this, parts, false);
        }
        writeln(...parts) {
            if (this === document) writeFragment(parts, true);
            else inlineFrames.write(this, parts, true);
        }
        get defaultView() { return this === document ? globalThis : documentInfo.get(this).view ?? null; }
        get compatMode() { return this === document ? invoke("compatMode") : documentInfo.get(this).mode; }
        // With no layout, a quirks-mode body has no independent scroll box.
        get scrollingElement() { return this.compatMode === "BackCompat" ? this.body : this.documentElement; }
        get readyState() { return this === document ? readiness : documentInfo.get(this).readiness ?? "complete"; }
        get visibilityState() { return this.hidden ? "hidden" : "visible"; }
        get hidden() { return this !== document && !documentInfo.get(this).view; }
        get prerendering() { return false; }
        get nodeType() { return 9; }
        get nodeName() { return "#document"; }
        get activeElement() { return activeIn(this) || this.body; }
        get cookie() { return this === document ? invoke("getCookie") : ""; }
        set cookie(value) { if (this === document) invoke("setCookie", -1, value); }
        createElement(name) {
            const element = node(invoke("create", this[nodeId], name));
            if (localNames.get(element) === "script") freshScripts.add(element);
            if (this === document && customDefinitions.size) upgradeElement(element);
            return element;
        }
        createElementNS(namespace, name) {
            if (namespace === "http://www.w3.org/1999/xhtml") return this.createElement(name);
            return node(invoke("createNS", this[nodeId], name, namespace));
        }
        createRange() { return rangeBindings().create(this); }
        getSelection() { return rangeBindings().selection(this); }
        createDocumentFragment() { return node(invoke("createFragment", this[nodeId])); }
        createTreeWalker(root, whatToShow = 0xffffffff, filter = null) {
            if (!documentInfo.has(this)) throw new TypeError("Expected a document");
            return createWalker(root, whatToShow, filter);
        }
        createComment(text) { return makeData(this, "createComment", text); }
        createTextNode(text) { return makeData(this, "createText", text); }
        importNode(source, deep = false) {
            if (source instanceof Document || shadowData.has(source) || source instanceof DocumentType)
                throw new DOMException("Unsupported import", "NotSupportedError");
            const copy = node(invoke("clone", childHandle(source), !!deep));
            if (codeUnits.size) copyData(source, copy, deep);
            if (hasAuxiliary) invoke("setOwner", copy[nodeId], this[nodeId]);
            if (this === document) upgradeTree(copy);
            return copy;
        }
        adoptNode(source) {
            if (source instanceof Document || source instanceof DocumentType)
                throw new DOMException("Unsupported adoption", "NotSupportedError");
            if (shadowData.has(source)) throw new DOMException("Cannot adopt a shadow root", "HierarchyRequestError");
            const id = childHandle(source);
            if (source.parentNode) invoke("remove", id);
            invoke("setOwner", id, this[nodeId]);
            return source;
        }
        get childNodes() { return invoke("documentChildren", this[nodeId]).map(node); }
        get children() { return this.childNodes.filter(child => child instanceof Element); }
        get firstChild() { return this.childNodes[0] ?? null; }
        get lastChild() { return this.childNodes.at(-1) ?? null; }
        get firstElementChild() { return this.children[0] ?? null; }
        get lastElementChild() { return this.children.at(-1) ?? null; }
        get childElementCount() { return this.children.length; }
        get doctype() { return this.childNodes.find(child => child.nodeType === 10) ?? null; }
        get textContent() { return null; }
        hasChildNodes() { return !!this.firstChild; }
        getElementById(id) { return node(invoke("byId", this[nodeId], id)); }
        get body() { return this.querySelector("body"); }
        get head() { return this.querySelector("head"); }
        get documentElement() { return this.querySelector("html"); }
        get dir() { return this.documentElement.dir; }
        set dir(value) { this.documentElement.dir = value; }
        get forms() { return this.querySelectorAll("form"); }
        get title() { return this.querySelector("title")?.textContent || ""; }
        set title(v) { (this.querySelector("title") || this.head.appendChild(this.createElement("title"))).textContent = v; }
    }
    const document = new Document(-1, wrapping);
    documentInfo.set(document, Object.create(null));
    let makeRanges, loadingRanges = false;
    function rangeBindings() {
        if (rangeAPI) return rangeAPI;
        if (loadingRanges) throw new TypeError("Recursive range initialization");
        loadingRanges = true;
        try {
            makeRanges ??= host.loadRanges();
            rangeAPI = makeRanges({
                document, node, nodes, positionHandle, invoke, parse, enqueue, Event, DOMException, Document,
                DocumentFragment, DocumentType, CharacterData, Text, Element, HTMLTemplateElement,
                defineConstants, shadowData
            });
            return rangeAPI;
        } finally {
            loadingRanges = false;
        }
    }
    for (const name of ["Range", "StaticRange", "AbstractRange", "Selection"]) {
        Object.defineProperty(globalThis, name, {
            configurable:true,
            get() { return rangeBindings()[name]; },
            set(value) { Object.defineProperty(this, name, {configurable:true, writable:true, value}); }
        });
    }
    const inlineFrames = makeInlineFrames({
        discardSelection:doc => rangeAPI?.discard(doc),
        HTMLElement, TokenList, Event, EventTarget, DOMException, nodeId, node, nodes, invoke, parse,
        wrapDocument, documentInfo, onActivePage, listeners, removeListener, eventState,
        enqueue, getComputedStyle, dispatchReadiness, handlerNames
    });
    const {HTMLIFrameElement} = inlineFrames;
    const HTMLDialogElement = makeDialog({
        HTMLElement, DOMException, Event, document, onActivePage, enqueue,
        installToggle: type => { globalThis.ToggleEvent = type; },
        canFocus: el => invoke("focusable", el[nodeId]),
        isModal: el => invoke("isModal", el[nodeId]),
        setModal: (el, active) => invoke("setModal", el[nodeId], active)
    });
    const CSS = {
        get [Symbol.toStringTag]() { return "CSS"; },
        escape(value) {
            if (!arguments.length) throw new TypeError("expected identifier");
            const id = `${value}`;
            if (id === "-") return "\\-";
            let out = "";
            for (let i = 0; i < id.length; ++i) {
                const ch = id[i], n = id.charCodeAt(i);
                const digit = n >= 48 && n <= 57;
                if (!n) out += "\ufffd";
                else if (n < 32 || n === 127 || (digit && (i === 0 || (i === 1 && id[0] === "-"))))
                    out += "\\" + n.toString(16) + " ";
                else if (n >= 128 || ch === "-" || ch === "_" || digit ||
                        (n >= 65 && n <= 90) || (n >= 97 && n <= 122)) out += ch;
                else out += "\\" + ch;
            }
            return out;
        }
    };
    // This headless engine exposes image elements as DOM data only.
    function Image(width, height) {
        const image = document.createElement("img");
        if (width !== undefined) image.setAttribute("width", width);
        if (height !== undefined) image.setAttribute("height", height);
        return image;
    }
    let readiness = "loading";
    function dispatchReadiness(target, event) {
        const previous = readinessEvent;
        readinessEvent = event;
        try { target.dispatchEvent(event); }
        finally { readinessEvent = previous; }
    }
    function setReadiness(state) {
        readiness = state;
        dispatchReadiness(document, new Event("readystatechange"));
    }
    const activatingLabels = new WeakSet();
    function labelControl(label) {
        const labelable = el => el && (el.tagName === "INPUT" && el.type.toLowerCase() !== "hidden" ||
            ["BUTTON", "METER", "OUTPUT", "PROGRESS", "SELECT", "TEXTAREA"].includes(el.tagName));
        if (label.hasAttribute("for")) {
            const target = label.getRootNode().getElementById?.(label.getAttribute("for"));
            return labelable(target) ? target : null;
        }
        return Array.from(label.querySelectorAll("input, button, meter, output, progress, select, textarea"))
            .find(labelable) ?? null;
    }
    const submitting = new Set(), resetting = new Set();
    let submissions = 0;
    const windowEvents = new EventTarget();
    // Native Stores owns the values and quotas. Keep only the receiver's
    // area here so named access sees the same data as the explicit methods.
    const storageAreas = new WeakMap();
    function storageArea(receiver, count = 0, required = 0) {
        if (!storageAreas.has(receiver)) throw new TypeError("Invalid Storage receiver");
        if (count < required) throw new TypeError("Missing Storage argument");
        return storageAreas.get(receiver);
    }
    function storeString(index, key, value) {
        try { invoke("setItem", index, key, value); }
        catch (error) {
            if (error.message !== "storage quota exceeded") throw error;
            throw new DOMException(error.message, "QuotaExceededError");
        }
    }
    class Storage {
        constructor() { throw new TypeError("Illegal constructor"); }
        get length() { return invoke("length", storageArea(this)); }
        key(index) {
            const area = storageArea(this, arguments.length, 1);
            return invoke("storageKeys", area, index >>> 0);
        }
        getItem(key) {
            const area = storageArea(this, arguments.length, 1);
            return invoke("getItem", area, `${key}`);
        }
        setItem(key, value) {
            const area = storageArea(this, arguments.length, 2);
            storeString(area, `${key}`, `${value}`);
        }
        removeItem(key) {
            const area = storageArea(this, arguments.length, 1);
            invoke("removeItem", area, `${key}`);
        }
        clear() { invoke("clear", storageArea(this)); }
    }
    Object.defineProperty(Storage.prototype, Symbol.toStringTag, {value:"Storage", configurable:true});
    for (const key of ["length", "key", "getItem", "setItem", "removeItem", "clear"])
        Object.defineProperty(Storage.prototype, key, {enumerable:true});
    function storage(index) {
        // Prototype members hide colliding storage keys. The stored strings
        // remain available through getItem and key, including "__proto__".
        const proxy = new Proxy(Object.create(Storage.prototype), {
            get(target, key, receiver) {
                if (typeof key !== "string" || Reflect.has(target, key))
                    return Reflect.get(target, key, receiver);
                return invoke("getItem", index, key) ?? undefined;
            },
            has(target, key) {
                return Reflect.has(target, key) ||
                    (typeof key === "string" && invoke("getItem", index, key) !== null);
            },
            set(target, key, value, receiver) {
                if (typeof key !== "string" || receiver !== proxy)
                    return Reflect.set(target, key, value, receiver);
                storeString(index, key, `${value}`);
                return true;
            },
            deleteProperty(target, key) {
                if (typeof key !== "string" || Reflect.has(target, key))
                    return Reflect.deleteProperty(target, key);
                invoke("removeItem", index, key);
                return true;
            },
            ownKeys(target) {
                return invoke("storageKeys", index).filter(key => !Reflect.has(target, key))
                    .concat(Reflect.ownKeys(target));
            },
            getOwnPropertyDescriptor(target, key) {
                if (typeof key !== "string" || Reflect.has(target, key))
                    return Reflect.getOwnPropertyDescriptor(target, key);
                const value = invoke("getItem", index, key);
                if (value !== null) return {value, writable:true, enumerable:true, configurable:true};
            },
            defineProperty(target, key, descriptor) {
                if (typeof key !== "string") return Reflect.defineProperty(target, key, descriptor);
                // A virtual entry cannot satisfy a non-configurable descriptor.
                if (descriptor.configurable === false || !("value" in descriptor)) return false;
                storeString(index, key, `${descriptor.value}`);
                return true;
            },
            preventExtensions() { return false; }
        });
        storageAreas.set(proxy, index);
        return proxy;
    }
    for (const [key, area] of [["localStorage", storage(0)], ["sessionStorage", storage(1)]]) {
        Object.defineProperty(globalThis, key, {get:() => area, enumerable:true, configurable:true});
    }

    let next = 0, navigation = null, tasks = [], aborted = [];
    // A host-authorized click can propose one new tab synchronously.
    // Neither side gets a script handle to the other document.
    let activation = null, popup = null;
    const dispatchObserved = Function.prototype.call.bind(EventTarget.prototype.dispatchEvent);
    function openWindow(url, target = "_blank", features = "") {
        if (observing) rejectObservation();
        if (!activation || activation.used) return null;
        activation.used = true;
        if (typeof url !== "string" || !url.trim() || url.length > 2048 ||
            typeof target !== "string" || target.toLowerCase() !== "_blank" ||
            !["", "noopener", "noreferrer"].includes(features)) return null;
        try { activation.url = invoke("resolveURL", -1, url); }
        catch { return null; }
        return null;
    }
    const pending = new Map();
    function enqueue(task, callback) {
        if (pending.size >= 128 || tasks.length >= 128) throw refusal(new Error("task limit exceeded"));
        task.id = ++next;
        pending.set(next, {callback, frame:task.frame === true});
        tasks.push(task);
        return next;
    }
    function cancelTask(id) {
        if (pending.delete(id)) aborted.push(id);
    }
    let inScheduledCallback = false, scheduledFailure = null;
    const applyCallback = Reflect.apply, pageWindow = globalThis;
    function runScheduled(fn, args, receiver) {
        if (!recordException) return applyCallback(fn, receiver, args);
        inScheduledCallback = true;
        try { return applyCallback(fn, receiver, args); }
        catch (error) {
            // Only an exception leaving this callback qualifies. Rust checks
            // its native brand and import provenance before inspecting it.
            scheduledFailure = error;
            throw error;
        } finally { inScheduledCallback = false; }
    }
    // A timer has one public handle. Each firing consumes a fresh task.
    // Keep the mapping while the callback runs so it can clear itself.
    let timers, timerLevel = 0;
    function startTimer(fn, delay, args, repeat) {
        if (typeof fn !== "function") throw new TypeError("expected function");
        delay = Math.max(0, +delay | 0);
        let handle, depth = timerLevel + 1;
        function arm() {
            const wait = depth > 6 && delay < 4 ? 4 : delay;
            return enqueue({delay:wait,cancellable:true}, fire);
        }
        function fire() {
            timerLevel = depth;
            if (!repeat) timers.delete(handle);
            try { runScheduled(fn, args, pageWindow); }
            finally {
                if (repeat && timers.has(handle)) {
                    ++depth;
                    timers.set(handle, arm());
                }
            }
        }
        handle = arm();
        (timers ??= new Map()).set(handle, handle);
        return handle;
    }
    function setTimeout(fn, delay = 0, ...args) {
        return startTimer(fn, delay, args, false);
    }
    function setInterval(fn, delay = 0, ...args) {
        return startTimer(fn, delay, args, true);
    }
    function clearTimeout(id) {
        id = +id | 0;
        const task = timers?.get(id);
        if (task !== undefined) {
            timers.delete(id);
            cancelTask(task);
        }
    }
    function clearInterval(id) { clearTimeout(id); }

    // Frame delivery uses the same private, monotonic clock as performance.
    const monotonicNow = host.now, timeOrigin = Date.now() - monotonicNow();
    class Performance extends EventTarget {
        constructor() { throw new TypeError("Illegal constructor"); }
        get timeOrigin() { return timeOrigin; }
        now() { return monotonicNow(); }
        toJSON() { return {timeOrigin}; }
    }
    const performance = Object.setPrototypeOf(new EventTarget(), Performance.prototype);
    function requestAnimationFrame(fn) {
        if (typeof fn !== "function") throw new TypeError("expected function");
        return enqueue({frame:true}, event => runScheduled(fn, [event.timestamp], pageWindow));
    }
    function cancelAnimationFrame(id) {
        id = +id >>> 0;
        if (pending.get(id)?.frame) cancelTask(id);
    }
    // At most three UTF-8 bytes per UTF-16 code unit, including lone
    // surrogates. A supplementary scalar consumes two units atomically.
    const maxEncodeUnits = 65536, Utf8Bytes = Uint8Array;
    const encoders = new WeakSet(), decoders = new WeakMap();
    function codecText(value) {
        if (typeof value === "symbol") throw new TypeError("expected text");
        const text = String(value);
        if (text.length > maxEncodeUnits) throw new RangeError("encoding input too large");
        return text;
    }
    function writeUtf8(text, output, capacity) {
        let read = 0, written = 0;
        while (read < text.length && written < capacity) {
            let point = text.codePointAt(read);
            if (point >= 0xd800 && point <= 0xdfff) point = 0xfffd;
            const width = point < 0x80 ? 1 : point < 0x800 ? 2 : point < 0x10000 ? 3 : 4;
            if (written + width > capacity) break;
            if (width === 1) {
                output[written++] = point;
            } else {
                if (width === 4) output[written++] = 0xf0 | (point >> 18);
                if (width >= 3) output[written++] = (width === 3 ? 0xe0 : 0x80) | ((point >> 12) & 63);
                output[written++] = (width === 2 ? 0xc0 : 0x80) | ((point >> 6) & 63);
                output[written++] = 0x80 | (point & 63);
            }
            read += width === 4 ? 2 : 1;
        }
        return {read, written};
    }
    function utf8Encode(value) {
        const text = codecText(value);
        const output = new Utf8Bytes(text.length * 3);
        const {written} = writeUtf8(text, output, output.length);
        return written === output.length ? output : output.slice(0, written);
    }

    // Use the actual windows of typed arrays and DataViews, even when a
    // page has added properties named byteLength, byteOffset or buffer.
    const typedArray = Object.getPrototypeOf(Utf8Bytes.prototype);
    const codecGetter = (proto, key) => Object.getOwnPropertyDescriptor(proto, key).get;
    const typedName = codecGetter(typedArray, Symbol.toStringTag);
    const bufferLength = codecGetter(ArrayBuffer.prototype, "byteLength");
    function viewFields(proto) {
        return {buffer:codecGetter(proto, "buffer"), offset:codecGetter(proto, "byteOffset"),
            size:codecGetter(proto, "byteLength")};
    }
    const typedFields = viewFields(typedArray), dataFields = viewFields(DataView.prototype);
    function inputBytes(input) {
        if (input === undefined) return new Utf8Bytes(0);
        if (!ArrayBuffer.isView(input)) return new Utf8Bytes(input, 0, bufferLength.call(input));
        const fields = typedName.call(input) === undefined ? dataFields : typedFields;
        return new Utf8Bytes(fields.buffer.call(input), fields.offset.call(input), fields.size.call(input));
    }
    function requireEncoder(target) {
        if (!encoders.has(target)) throw new TypeError("expected TextEncoder");
    }
    class TextEncoder {
        constructor() { encoders.add(this); }
        get [Symbol.toStringTag]() { return "TextEncoder"; }
        get encoding() { requireEncoder(this); return "utf-8"; }
        encode(input = "") {
            requireEncoder(this);
            return utf8Encode(input);
        }
        encodeInto(source, destination) {
            requireEncoder(this);
            const text = codecText(source);
            if (typedName.call(destination) !== "Uint8Array") throw new TypeError("expected Uint8Array");
            return writeUtf8(text, destination, typedFields.size.call(destination));
        }
    }

    function codecOptions(value) {
        if (value != null && typeof value !== "object" && typeof value !== "function")
            throw new TypeError("expected codec options");
        return value ?? {};
    }
    function decoderState(target) {
        const state = decoders.get(target);
        if (!state) throw new TypeError("expected TextDecoder");
        return state;
    }
    // Encoding labels allow only ASCII whitespace at their edges.
    const utf8Label = /^[\t\n\f\r ]*(utf-8|utf8|unicode-1-1-utf-8|unicode11utf8|unicode20utf8|x-unicode20utf8)[\t\n\f\r ]*$/i;
    class TextDecoder {
        constructor(label = "utf-8", options = {}) {
            if (!utf8Label.test(codecText(label)))
                throw new RangeError("only UTF-8 decoding is supported");
            options = codecOptions(options);
            decoders.set(this, {fatal:!!options.fatal, ignoreBOM:!!options.ignoreBOM});
        }
        get [Symbol.toStringTag]() { return "TextDecoder"; }
        get encoding() { decoderState(this); return "utf-8"; }
        get fatal() { return decoderState(this).fatal; }
        get ignoreBOM() { return decoderState(this).ignoreBOM; }
        decode(input = undefined, options = {}) {
            const state = decoderState(this);
            const bytes = inputBytes(input);
            const stream = !!codecOptions(options).stream;
            if (bytes.length > maxEncodeUnits * 3) throw new RangeError("decoding input too large");
            // Keep only an unfinished scalar and BOM status between calls.
            // Boundary bytes exclude overlong sequences, surrogates and values above U+10FFFF.
            let {need = 0, point = 0, low = 0x80, high = 0xbf, seen = false} = state.pending ?? {};
            state.pending = stream ? {seen} : null;
            const parts = [], points = [];
            for (let i = 0; i < bytes.length; ++i) {
                const byte = bytes[i];
                if (need) {
                    if (byte < low || byte > high) {
                        // A bad continuation ends the current subsequence.
                        // Decode that byte again as a possible leading byte.
                        --i;
                        need = 0;
                        point = -1;
                    } else {
                        point = (point << 6) | (byte & 63);
                        --need;
                    }
                    low = 0x80;
                    high = 0xbf;
                    if (need) continue;
                } else if (byte < 0x80) {
                    point = byte;
                } else if (byte >= 0xc2 && byte <= 0xf4) {
                    need = byte < 0xe0 ? 1 : byte < 0xf0 ? 2 : 3;
                    point = byte & (63 >> need);
                    if (byte === 0xe0) low = 0xa0;
                    if (byte === 0xed) high = 0x9f;
                    if (byte === 0xf0) low = 0x90;
                    if (byte === 0xf4) high = 0x8f;
                    continue;
                } else {
                    point = -1;
                }
                if (point < 0) {
                    if (state.fatal) throw new TypeError("invalid UTF-8");
                    point = 0xfffd;
                }
                if (!seen) {
                    seen = true;
                    if (!state.ignoreBOM && point === 0xfeff) continue;
                }
                points.push(point);
                if (points.length === 256) {
                    parts.push(String.fromCodePoint(...points));
                    points.length = 0;
                }
            }
            if (stream) {
                state.pending = {need, point, low, high, seen};
            } else if (need) {
                if (state.fatal) throw new TypeError("incomplete UTF-8");
                points.push(0xfffd);
            }
            parts.push(String.fromCodePoint(...points));
            return parts.join("");
        }
    }

    const resolved = Promise.resolve();
    function queueMicrotask(callback) {
        if (typeof callback !== "function") throw new TypeError("expected function");
        resolved.then(() => callback());
    }
    const clock = Date.now, idleCallbacks = new Set();
    class IdleDeadline {
        constructor(timedOut) {
            this.didTimeout = timedOut;
            this.end = clock() + (timedOut ? 0 : 50);
        }
        timeRemaining() { return Math.max(0, Math.min(50, this.end - clock())); }
    }
    function requestIdleCallback(callback, options) {
        if (typeof callback !== "function") throw new TypeError("expected function");
        // Without a rendering loop, the next free task turn is the first
        // opportunity to run idle work. Normal task and turn limits apply.
        const timeout = Number(options?.timeout) >>> 0;
        const start = clock();
        const id = enqueue({delay:0, cancellable:true}, () => {
            idleCallbacks.delete(id);
            runScheduled(callback, [new IdleDeadline(timeout > 0 && clock() - start >= timeout)]);
        });
        idleCallbacks.add(id);
        return id;
    }
    function cancelIdleCallback(id) {
        id = Number(id);
        if (idleCallbacks.delete(id)) cancelTask(id);
    }
    // Keep the existing string path for UTF-8 transport replies. Byte
    // views for binary replies and Blob slices never escape by reference.
    const headerLists = makeHeaders(refusal);
    const responses = new WeakMap(), streams = new WeakMap(), readers = new WeakMap();
    function decodeBody(body) {
        if (typeof body === "string")
            return body.startsWith("\uFEFF") ? body.slice(1) : body;
        try { return host.decodeBody(body); }
        catch (error) { throw refusal(error); }
    }
    function bodyState(body, signal = null) {
        return {body, signal, used:false, offset:0, reader:null, error:undefined};
    }
    function makeStream(state) {
        const stream = Object.create(ReadableStream.prototype);
        streams.set(stream, state);
        return stream;
    }
    const blobs = makeBlobs({host, origin:address.origin, stream:bytes => makeStream(bodyState(bytes)),
        decode:decodeBody, inputBytes, bufferLength, typedFields, Headers:headerLists.Headers, refusal, DOMException});
    function initResponse(target, meta, body, signal = null) {
        // A null stream means a response without a body. A consumed body
        // still exposes its original stream, even after releasing the text.
        // Stream data never references its own WeakMap key.
        const data = bodyState(body, signal);
        responses.set(target, {meta, data, stream:body === null ? null : undefined});
        return target;
    }
    function nullBody(status) {
        return status === 101 || status === 103 || status === 204 || status === 205 || status === 304;
    }
    function finishBody(state, error) {
        const reader = state.reader;
        if (reader && reader !== true && reader.reject) {
            state.signal?.algorithms.delete(reader.reject);
            if (error === undefined) reader.resolve();
            else reader.reject(error);
            reader.resolve = reader.reject = null;
        }
        state.body = state.signal = null;
        state.error = error;
    }
    function checkBody(state) {
        if (state.error !== undefined) throw state.error;
        if (state.signal?.reason !== undefined) {
            finishBody(state, state.signal.reason);
            throw state.error;
        }
    }
    function cancelBody(state) {
        state.used = true;
        checkBody(state);
        finishBody(state);
    }
    function activeReader(reader) {
        const {owner} = readers.get(reader);
        if (!owner) throw new TypeError("reader lock released");
        return owner;
    }
    class ReadableStream {
        constructor() { throw new TypeError("only buffered Response streams are available"); }
        get [Symbol.toStringTag]() { return "ReadableStream"; }
        get locked() { return streams.get(this).reader !== null; }
        values(options = undefined) {
            const preventCancel = !!codecOptions(options).preventCancel;
            // Acquire the lock immediately, even if return() runs before
            // the first next(). Serialize overlapping requests to the reader.
            let reader = new ReadableStreamDefaultReader(this);
            let tail = resolved;
            function enqueuePull(close, value) {
                const request = tail.then(async () => {
                    if (!reader) return {value, done:true};
                    if (close) {
                        try {
                            if (!preventCancel) await reader.cancel(value);
                        } finally {
                            reader.releaseLock();
                            reader = null;
                        }
                        return {value, done:true};
                    }
                    let result;
                    try { result = await reader.read(); }
                    finally {
                        if (!result || result.done) {
                            reader.releaseLock();
                            reader = null;
                        }
                    }
                    return result;
                });
                // A failed pull releases the lock. Later pulls still finish.
                tail = request.then(() => {}, () => {});
                return request;
            }
            return {
                next() { return enqueuePull(false, undefined); },
                return(value) { return enqueuePull(true, value); },
                [Symbol.asyncIterator]() { return this; },
                get [Symbol.toStringTag]() { return "ReadableStreamAsyncIterator"; }
            };
        }
        getReader(options) {
            if (options != null && typeof options !== "object" && typeof options !== "function")
                throw new TypeError("expected reader options");
            if (options?.mode !== undefined) throw new TypeError("only default readers are available");
            return new ReadableStreamDefaultReader(this);
        }
        async cancel() {
            const state = streams.get(this);
            if (state.reader) throw new TypeError("stream is locked");
            cancelBody(state);
        }
    }
    Object.defineProperty(ReadableStream.prototype, Symbol.asyncIterator,
        {value:ReadableStream.prototype.values, writable:true, configurable:true});
    class ReadableStreamDefaultReader {
        constructor(stream) {
            const owner = streams.get(stream);
            if (!owner || owner.reader) throw new TypeError("expected an unlocked Response stream");
            const reader = {owner, closed:null, resolve:null, reject:null};
            readers.set(this, reader);
            owner.reader = reader;
        }
        get [Symbol.toStringTag]() { return "ReadableStreamDefaultReader"; }
        get closed() {
            const reader = readers.get(this);
            if (!reader.closed) {
                reader.closed = new Promise((resolve, reject) => {
                    const {owner} = reader;
                    if (!owner) throw new TypeError("reader lock released");
                    if (owner.error !== undefined) throw owner.error;
                    if (owner.signal?.reason !== undefined) throw owner.signal.reason;
                    if (owner.body === null) return resolve();
                    reader.resolve = resolve;
                    reader.reject = reject;
                    owner.signal?.algorithms.add(reject);
                });
                // Lock release may reject this promise without a page handler.
                reader.closed.catch(() => {});
            }
            return reader.closed;
        }
        async read() {
            const state = activeReader(this);
            state.used = true;
            // Serial promise jobs advance one shared cursor. Releasing the
            // reader before a pending pull settles must leave the bytes intact.
            await resolved;
            activeReader(this);
            checkBody(state);
            const {body, offset} = state;
            if (body === null || offset === body.length) {
                finishBody(state);
                return {value:undefined, done:true};
            }
            // Encode at most 4096 code units per pull (12 KiB UTF-8). Keep
            // a trailing high surrogate with the next slice's low surrogate.
            let end = Math.min(offset + 4096, body.length);
            let value;
            try {
                if (typeof body === "string") {
                    const last = body.charCodeAt(end - 1);
                    if (end < body.length && last >= 0xd800 && last <= 0xdbff) end--;
                    value = utf8Encode(body.slice(offset, end));
                } else {
                    value = blobs.copy(blobs.view(body, offset, end - offset));
                }
            } catch (error) { finishBody(state, error); throw error; }
            state.offset = end;
            if (end === body.length) finishBody(state);
            return {value, done:false};
        }
        async cancel() { cancelBody(activeReader(this)); }
        releaseLock() {
            const reader = readers.get(this), state = reader.owner;
            if (!state) return;
            if (reader.reject) {
                state.signal?.algorithms.delete(reader.reject);
                reader.reject(new TypeError("reader lock released"));
                reader.resolve = reader.reject = null;
            }
            if (state.body === null || state.signal?.reason !== undefined) reader.closed = null;
            state.reader = reader.owner = null;
        }
    }
    function unread(target) {
        const state = responses.get(target);
        if (state.data.used || state.data.reader) throw new TypeError("response body locked or already used");
        return state;
    }
    function readResponse(target) {
        const {data:state, stream} = unread(target);
        if (stream === null) return "";
        // Whole-body consumers take an internal, permanent reader lock.
        state.used = true;
        state.reader = true;
        checkBody(state);
        const {body} = state;
        finishBody(state);
        return body;
    }
    function responseBytes(target) {
        const body = readResponse(target);
        return typeof body === "string" ? blobs.encode(body) : blobs.copy(body);
    }
    function localResponse(target, body, init, type) {
        if (init != null && typeof init !== "object" && typeof init !== "function")
            throw new TypeError("expected response options");
        const value = init?.status;
        const status = value === undefined ? 200 : (+value & 0xffff);
        if (status < 200 || status > 599) throw new RangeError("invalid response status");
        const reason = init?.statusText;
        const statusText = reason === undefined ? "" : headerLists.bytes(reason);
        if (/[\x00-\x08\x0a-\x1f\x7f]/.test(statusText)) throw new TypeError("invalid status text");
        if (body !== null) {
            if (nullBody(status)) throw new TypeError("status cannot have a body");
            const binary = typeof body === "object" && blobs.source(body);
            if (binary) {
                type = binary.type;
                body = binary.bytes;
            } else {
                if (body instanceof URLSearchParams) type = "application/x-www-form-urlencoded;charset=UTF-8";
                else if (body instanceof FormData || body instanceof ReadableStream)
                    throw new TypeError("unsupported response body");
                else if (!type) type = "text/plain;charset=UTF-8";
                body = `${body}`.replace(/[\uD800-\uDFFF]/gu, "\uFFFD");
            }
        }
        const headers = headerLists.local(init?.headers, type);
        return initResponse(target, {status, statusText, headers, type:"default", url:"", redirected:false}, body);
    }
    class Response {
        constructor(body = null, init = {}) {
            localResponse(this, body, init);
        }
        static json(value, init) {
            const body = stringify(value);
            if (body === undefined) throw new TypeError("expected a JSON value");
            return localResponse(Object.create(Response.prototype), body, init, "application/json");
        }
        get [Symbol.toStringTag]() { return "Response"; }
        get url() { return responses.get(this).meta.url; }
        get redirected() { return responses.get(this).meta.redirected; }
        get type() { return responses.get(this).meta.type; }
        get headers() { return responses.get(this).meta.headers; }
        get status() { return responses.get(this).meta.status; }
        get statusText() { return responses.get(this).meta.statusText; }
        get ok() {
            const {status} = responses.get(this).meta;
            return status >= 200 && status < 300;
        }
        get body() {
            const state = responses.get(this);
            if (state.stream === undefined) state.stream = makeStream(state.data);
            return state.stream;
        }
        get bodyUsed() { return responses.get(this).data.used; }
        clone() {
            const state = unread(this);
            if (state.stream) {
                // The original exposed stream is now locked by the split.
                // Both response objects pull from independent fresh cursors.
                streams.set(state.stream, {reader:true});
                state.stream = undefined;
            }
            const {meta, data} = state;
            return initResponse(Object.create(Response.prototype),
                {...meta, headers:headerLists.clone(meta.headers)}, data.body, data.signal);
        }
        async text() { return decodeBody(readResponse(this)); }
        async json() { return parse(decodeBody(readResponse(this))); }
        async bytes() { return responseBytes(this); }
        async arrayBuffer() { return typedFields.buffer.call(responseBytes(this)); }
        async blob() {
            const body = readResponse(this);
            const type = responses.get(this).meta.headers.get("content-type") ?? "";
            return blobs.wrap(typeof body === "string" ? blobs.encode(body) : body, type);
        }
    }
    function fetch(url, options = {}) {
        return requestResource(url, options ?? {}, false);
    }
    const portEvent = {};
    class MessageEvent extends Event {
        constructor(type, init = {}, delivery = null) {
            super(type, init);
            const ports = delivery === portEvent ? init.ports : Array.from(init.ports ?? []);
            if (ports.some(port => !channelAPI?.isPort(port)))
                throw new TypeError("expected message ports");
            Object.defineProperties(this, {
                data:{value:delivery === portEvent ? init.data : init.data ?? null, enumerable:true},
                origin:{value:String(init.origin ?? ""), enumerable:true},
                lastEventId:{value:String(init.lastEventId ?? ""), enumerable:true},
                source:{value:null, enumerable:true},
                ports:{value:Object.freeze(ports), enumerable:true}
            });
        }
    }
    const detachBuffer = Function.prototype.call.bind(ArrayBuffer.prototype.transfer);
    let loadingChannels = false;
    function channelBindings() {
        if (channelAPI) return channelAPI;
        if (loadingChannels) throw new TypeError("Recursive channel initialization");
        loadingChannels = true;
        try {
            channelAPI = host.loadChannels()({
                EventTarget, DOMException, enqueue, cancelTask, refusal, Blob:blobs.Blob,
                typedName, typedFields, dataFields, bufferLength, detachBuffer,
                message:(data, ports) => new MessageEvent("message", {data, ports}, portEvent)
            });
            return channelAPI;
        } finally {
            loadingChannels = false;
        }
    }
    for (const name of ["MessageChannel", "MessagePort", "structuredClone"]) {
        Object.defineProperty(globalThis, name, {
            configurable:true,
            get() { return channelBindings()[name]; },
            set(value) { Object.defineProperty(this, name, {configurable:true, writable:true, value}); }
        });
    }
    // One worker owns a cancellable host task until termination, failure or
    // a normal close. Message deliveries leave that task in the pending map.
    const workers = new WeakMap();
    let activeWorker = null;
    const copyRecord = makeCopyRecord(name => { throw new DOMException(name, name); });
    function workerRecord(worker) {
        const state = workers.get(worker);
        if (!state) throw new TypeError("expected Worker");
        return state;
    }
    class Worker extends EventTarget {
        constructor(url, options = {}) {
            super();
            if (!arguments.length) throw new TypeError("expected worker URL");
            if (observing) {
                rejectObservation();
                throw new DOMException("worker unavailable during observation", "NotSupportedError");
            }
            const {type = "classic", credentials = "same-origin"} = options ?? {};
            if (type !== "classic" || credentials !== "same-origin")
                throw new DOMException("expected a classic same-origin worker", "NotSupportedError");
            const name = String(options?.name ?? "");
            if (name.length > 256 || utf8Encode(name).length > 256)
                throw new DOMException("worker name too long", "QuotaExceededError");
            let resolved;
            try { resolved = invoke("resolveURL", -1, url); }
            catch { throw new DOMException("invalid worker URL", "SyntaxError"); }
            // A subclass setter can run page code, including new Worker().
            this.onmessage = this.onerror = null;
            // A refused object URL never occupies the executable worker
            // slot. Each constructor still gets its own cancellable error.
            if (resolved.startsWith("blob:") &&
                    !blobs.stageWorker(activeWorker === null ? next + 1 : 0, resolved)) {
                const state = {rejected:true};
                workers.set(this, state);
                state.id = enqueue({delay:0, cancellable:true}, () => {
                    state.rejected = false;
                    this.dispatchEvent(new Event("error", {cancelable:true}));
                });
                return;
            }
            if (activeWorker !== null)
                throw new DOMException("one worker per page", "QuotaExceededError");
            const state = {sent:0, received:0, rejected:false};
            workers.set(this, state);
            state.id = enqueue({request:{url:resolved}, worker:name, cancellable:true}, event => {
                if (state !== activeWorker) return;
                if (event.type === "workerMessage") {
                    if (++state.received <= 32 && typeof event.payload === "string" &&
                            event.payload.length <= 16384) {
                        const data = parse(event.payload);
                        this.dispatchEvent(new MessageEvent("message", {data}));
                        return;
                    }
                    cancelTask(state.id);
                }
                activeWorker = null;
                if (event.type !== "task" || event.error || event.status !== 200)
                    this.dispatchEvent(new Event("error", {cancelable:true}));
            });
            activeWorker = state;
        }
        get [Symbol.toStringTag]() { return "Worker"; }
        postMessage(value, options) {
            const state = workerRecord(this);
            if (state !== activeWorker) return;
            if (!arguments.length) throw new TypeError("expected a message");
            const payload = stringify(copyRecord(value, options));
            if (state !== activeWorker) return;
            if (state.sent >= 32 || tasks.length >= 128 || pending.size >= 128)
                throw new DOMException("worker message limit exceeded", "QuotaExceededError");
            ++state.sent;
            tasks.push({id:state.id, workerPost:payload});
        }
        terminate() {
            const state = workerRecord(this);
            if (state.rejected) {
                state.rejected = false;
                cancelTask(state.id);
            } else if (state === activeWorker) {
                activeWorker = null;
                cancelTask(state.id);
            }
        }
    }
    // A single stream can be active on a page. The transport waits for a
    // complete JS turn after each delivery, including close() in a microtask.
    const eventSources = new WeakMap();
    let activeSource = null;
    function streamRecord(source) {
        const state = eventSources.get(source);
        if (!state) throw new TypeError("expected EventSource");
        return state;
    }
    class EventSource extends EventTarget {
        constructor(url, init = {}) {
            super();
            if (!arguments.length) throw new TypeError("expected event stream URL");
            if (observing) rejectObservation();
            if (init?.withCredentials)
                throw new DOMException("credential mode unavailable", "NotSupportedError");
            let target;
            try { target = invoke("resolveURL", -1, url); }
            catch { throw new DOMException("invalid event stream URL", "SyntaxError"); }
            if (activeSource !== null)
                throw new DOMException("one event stream per page", "QuotaExceededError");
            const state = {url:target, ready:0};
            eventSources.set(this, state);
            this.onopen = this.onmessage = this.onerror = null;
            state.id = enqueue({request:{url:target}, eventSource:true, cancellable:true}, result => {
                if (state.ready === 2) return;
                if (result.type === "task") {
                    // EOF, deadline and failed requests all end this single
                    // attempt. Do not retry a GET in the background.
                    activeSource = null;
                    state.ready = 2;
                    this.dispatchEvent(new Event("error"));
                } else if (result.open === true) {
                    state.ready = 1;
                    this.dispatchEvent(new Event("open"));
                } else if (state.ready === 1) {
                    this.dispatchEvent(new MessageEvent(result.kind, result));
                }
            });
            activeSource = state.id;
        }
        get url() { return streamRecord(this).url; }
        get readyState() { return streamRecord(this).ready; }
        get withCredentials() { streamRecord(this); return false; }
        close() {
            const state = streamRecord(this);
            if (state.ready === 2) return;
            state.ready = 2;
            activeSource = null;
            cancelTask(state.id);
        }
    }
    defineConstants(EventSource, {CONNECTING:0, OPEN:1, CLOSED:2});
    function requestResource(url, options, xhr) {
        const promise = new Promise((resolve, reject) => {
            const method = String(options.method || "GET").toUpperCase();
            const responseType = xhr ? options.responseType : "";
            const binary = responseType === "blob" || responseType === "arraybuffer";
            const client = xhr ? (binary ? "xhrBytes" : "xhr") : "fetch";
            if (observing && (method !== "GET" || options.body != null))
                throw new TypeError("expected an anonymous GET");
            if (!["GET","POST"].includes(method)) throw new TypeError("unsupported method");
            if (options.body instanceof FormData) throw new TypeError("multipart forms unavailable");
            if (options.body instanceof blobs.Blob || options.body instanceof ArrayBuffer || ArrayBuffer.isView(options.body))
                throw new TypeError("binary uploads unavailable");
            const encoding = options.body instanceof URLSearchParams ? "application/x-www-form-urlencoded" : "";
            // Only Content-Type passes to the existing restricted POST transport.
            const fields = options.headers;
            const contentType = fields instanceof headerLists.Headers ? fields.get("content-type") :
                fields?.["Content-Type"] || fields?.["content-type"];
            const request = {url:invoke("resolveURL", -1, url), post:method === "POST", body:String(options.body ?? ""),
                content_type:String(contentType || encoding)};
            const signal = signalState(options.signal);
            if (signal?.reason !== undefined) return reject(signal.reason);
            let id;
            const cancel = reason => {
                if (observing) rejectObservation();
                cancelTask(id);
                reject(reason);
            };
            if (request.url.startsWith("blob:")) {
                if (!xhr && options.body != null) throw new TypeError("unexpected object URL request body");
                const url = request.url.split("#", 1)[0];
                const local = blobs.lookup(url, method, fields);
                // Capture the entry when the request starts. A subsequent
                // revoke affects future requests but leaves this read intact.
                const meta = {url, status:local.status, statusText:"OK", type:"basic", redirected:false,
                    headers:headerLists.received(local.headers)};
                id = enqueue({delay:0, cancellable:!!signal}, () => {
                    signal?.algorithms.delete(cancel);
                    try {
                        resolve(xhr ? {meta, body:binary ? local.bytes : decodeBody(local.bytes), responseType} :
                            initResponse(Object.create(Response.prototype), meta, local.bytes, signal));
                    } catch (error) { reject(error); }
                });
                signal?.algorithms.add(cancel);
                return;
            }
            id = enqueue({request, client, cancellable:!!signal}, (result, bytes) => {
                signal?.algorithms.delete(cancel);
                if (result.error) return reject(refusal(new TypeError(result.error)));
                const {url, status, body, info} = result;
                const meta = {url:url.split("#", 1)[0], status, type:"basic", redirected:info.redirected,
                    statusText:info.statusText, headers:headerLists.received(info.headers)};
                const content = bytes == null ? body : new Utf8Bytes(bytes);
                if (xhr) return resolve({meta, body:content, responseType});
                resolve(initResponse(Object.create(Response.prototype), meta, nullBody(status) ? null : content, signal));
            });
            signal?.algorithms.add(cancel);
        });
        if (observing) promise.catch(rejectObservation);
        return promise;
    }
    // Reopening an XHR silently cancels its previous send. Its queued promise
    // handlers must not report a stale error or overwrite the new response.
    const xhrRequests = new WeakMap(), xhrResponses = new WeakMap(), xhrText = new WeakMap();
    function resetRequest(xhr) {
        const controller = xhrRequests.get(xhr);
        xhrRequests.delete(xhr);
        xhrResponses.delete(xhr);
        controller?.abort();
        xhr.status = 0;
        xhr.response = null;
        xhrText.set(xhr, "");
    }
    class XMLHttpRequest extends EventTarget {
        constructor() { super(); this.readyState = 0; this.responseType = ""; this.headers = {}; resetRequest(this); }
        open(method, url, async = true) {
            if (!async) throw new Error("synchronous XHR unavailable");
            const target = invoke("resolveURL", -1, url);
            resetRequest(this);
            this.method = method; this.url = target; this.headers = {}; this.readyState = 1;
            this.dispatchEvent(new Event("readystatechange"));
        }
        setRequestHeader(key, value) { this.headers[key] = value; }
        get responseText() {
            if (this.responseType && this.responseType !== "text")
                throw new DOMException("Response is not text", "InvalidStateError");
            return xhrText.get(this);
        }
        get responseURL() { return xhrResponses.get(this)?.url ?? ""; }
        get statusText() { return xhrResponses.get(this)?.statusText ?? ""; }
        getResponseHeader(name) {
            if (!arguments.length) throw new TypeError("expected header name");
            const key = headerLists.bytes(name);
            if (!/^[a-zA-Z-]+$/.test(key)) return null;
            return xhrResponses.get(this)?.headers.get(key) ?? null;
        }
        getAllResponseHeaders() {
            const headers = xhrResponses.get(this)?.headers;
            if (!headers) return "";
            let text = "";
            for (const [key, value] of headers) text += key + ": " + value + "\r\n";
            return text;
        }
        send(body) {
            if (this.readyState !== 1 || xhrRequests.has(this))
                throw new DOMException("Request is not ready to send.", "InvalidStateError");
            const controller = new AbortController();
            xhrRequests.set(this, controller);
            const options = {method:this.method, headers:this.headers, body, signal:controller.signal,
                responseType:this.responseType};
            requestResource(this.url, options, true).then(response => {
                if (xhrRequests.get(this) !== controller) return;
                xhrRequests.delete(this);
                const {body, responseType} = response;
                if (responseType === "blob" || responseType === "arraybuffer") {
                    try {
                        const bytes = typeof body === "string" ? blobs.encode(body) : body;
                        this.response = responseType === "blob" ?
                            blobs.wrap(bytes, response.meta.headers.get("content-type") ?? "") :
                            typedFields.buffer.call(blobs.copy(bytes));
                    } catch {
                        this.finish("error");
                        return;
                    }
                } else if (responseType === "json") {
                    try { this.response = parse(body); } catch { this.response = null; }
                } else {
                    xhrText.set(this, body);
                    this.response = body;
                }
                xhrResponses.set(this, response.meta);
                this.status = response.meta.status;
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
    defineConstants(XMLHttpRequest, {UNSENT:0, OPENED:1, HEADERS_RECEIVED:2, LOADING:3, DONE:4});
    function emitInput(el) {
        for (const name of ["input","change"]) el.dispatchEvent(new Event(name, {bubbles:true, composed:name === "input"}));
    }
    function moveFocus(next) {
        const old = node(invoke("active"));
        if (old === next || (next && !invoke("focusable", next[nodeId]))) return;
        function notify(el, type, relatedTarget, bubbles = false) {
            const event = new Event(type, {bubbles, composed:type !== "change"});
            event.relatedTarget = eventState.get(event).related = relatedTarget;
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
        if (node(invoke("active")) === next) notify(next, "focusin", old, true);
    }
    function isSubmit(el) {
        const type = el.type.toLowerCase();
        return (el.tagName === "BUTTON" && !["button", "reset"].includes(type)) ||
            (el.tagName === "INPUT" && (type === "submit" || type === "image"));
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
        const writable = () => current() && onActivePage(el) && !el.hasAttribute("readonly") &&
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
        if (next.length > 65536) throw refusal(Error("field length limit exceeded"));
        if (!edited.has(el)) edited.set(el, value);
        el.value = next;
        editedByUser.add(el);
        setRange(el, start + replacement.length, start + replacement.length);
        el.dispatchEvent(Object.assign(new Event("input", {bubbles:true}), {inputType, data}));
    }
    const heldShifts = new Set();
    function interact(el, action, text) {
        if (action === "dispatch_event") {
            if (!onActivePage(el) || invoke("fieldDisabled", el[nodeId])) return "control changed before dispatch";
            el.dispatchEvent(new Event(text, {bubbles:true, cancelable:true, composed:true}));
            return "";
        }
        if (!onActivePage(el) || !invoke("focusable", el[nodeId])) return "control cannot be focused";
        if (action === "blur") { el.blur(); return ""; }
        const shift = action === "shift_down" || action === "shift_up";
        if (action !== "focus" && !shift && !textField(el)) return "expected a text field";
        el.focus();
        const origin = submissions;
        const current = () => document.activeElement === el && !navigation && submissions === origin;
        if (!current()) return "control lost focus before dispatch";
        if (action === "focus") return "";
        if (shift) {
            const down = action === "shift_down", code = text || "ShiftLeft";
            const repeat = down && heldShifts.has(code);
            if (down) heldShifts.add(code);
            else heldShifts.delete(code);
            el.dispatchEvent(new KeyboardEvent(down ? "keydown" : "keyup", {
                key:"Shift", code, keyCode:16, location:code === "ShiftRight" ? 2 : 1, repeat,
                shiftKey:heldShifts.size > 0, bubbles:true, cancelable:true, composed:true
            }));
            return "";
        }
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
                key, code, shiftKey:heldShifts.size > 0 || /^[A-Z]$/.test(key), bubbles:true, cancelable:true,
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
            if (key === "Escape") {
                const top = node(invoke("topModal"));
                if (top && top.closedBy !== "none") top.requestClose();
            } else if (key === "Tab" || (radio && key.startsWith("Arrow"))) {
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
    class PopStateEvent extends Event {
        constructor(type, init = {}) {
            if (!arguments.length) throw new TypeError("expected an event type");
            super(type, init ?? {});
            Object.defineProperty(this, "state", {value:init?.state ?? null, enumerable:true});
        }
        get [Symbol.toStringTag]() { return "PopStateEvent"; }
    }
    class HashChangeEvent extends Event {
        constructor(type, init = {}) {
            if (!arguments.length) throw new TypeError("expected an event type");
            super(type, init ?? {});
            const {oldURL = "", newURL = ""} = init ?? {};
            Object.defineProperties(this, {
                oldURL:{value:String(oldURL), enumerable:true},
                newURL:{value:String(newURL), enumerable:true}
            });
        }
        get [Symbol.toStringTag]() { return "HashChangeEvent"; }
    }
    // Share a single deserialized value throughout the active entry. The
    // journal retains its immutable JSON for later traversals and reloads.
    let currentState;
    function readState() {
        if (currentState === undefined) {
            const state = invoke("historyState");
            currentState = state === null ? null : parse(state);
        }
        return currentState;
    }
    function fragmentPart(url) {
        const pos = url.indexOf("#");
        return pos < 0 ? "" : url.slice(pos);
    }
    function moved(next) {
        if (!next) return;
        const oldURL = address.href, newURL = next.href;
        address = next;
        currentState = undefined;
        windowEvents.dispatchEvent(new PopStateEvent("popstate", {state:readState()}));
        if (fragmentPart(oldURL) !== fragmentPart(newURL))
            windowEvents.dispatchEvent(new HashChangeEvent("hashchange", {oldURL, newURL}));
    }
    function changeFragment(url, replace = false) {
        if (observing) rejectObservation();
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
        currentState = undefined;
    }
    function traverse(delta) {
        if (Number.isInteger(delta) && delta !== 0 && Math.abs(delta) < 50)
            moved(invoke("traverse", delta));
    }
    function checkHistory(target) {
        if (target !== history) throw new TypeError("expected the current History object");
    }
    class History {
        constructor() { throw new TypeError("Illegal constructor"); }
        get [Symbol.toStringTag]() { return "History"; }
        get length() { checkHistory(this); return invoke("historyLength"); }
        get state() { checkHistory(this); return readState(); }
        get scrollRestoration() { checkHistory(this); return invoke("scrollRestoration"); }
        set scrollRestoration(value) {
            checkHistory(this);
            const mode = String(value);
            if (mode === "manual" || mode === "auto") invoke("scrollRestoration", -1, mode);
        }
        pushState(state, unused, url) { checkHistory(this); changeState("pushState", state, url); }
        replaceState(state, unused, url) { checkHistory(this); changeState("replaceState", state, url); }
        back() { checkHistory(this); traverse(-1); }
        forward() { checkHistory(this); traverse(1); }
        go(delta) { checkHistory(this); traverse(Number(delta)); }
    }
    const history = Object.create(History.prototype);
    Object.assign(globalThis, {History, PopStateEvent, HashChangeEvent});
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
    // An IndexedDB transaction stays active through the creating turn's
    // microtasks, then only during its own request dispatch turns.
    let turn = 0;
    // Capture the same intrinsics at page creation as the eager installers.
    // Each group keeps its private factory and objects for this realm alone.
    const builtins = {Map, Set, WeakMap, define:Object.defineProperty, entries:Object.entries,
        tag:Symbol.toStringTag, parse, stringify};
    function deferred(load, platform) {
        let api, loading = false;
        return () => {
            if (api) return api;
            if (loading) throw new TypeError("Recursive browser API initialization");
            loading = true;
            try {
                api = load()(platform, builtins);
                return api;
            } finally {
                loading = false;
            }
        };
    }
    function expose(target, keys, lookup, enumerable = true) {
        // Resolve each name independently so that reading one constructor
        // never reinstalls a sibling that page code deleted or replaced.
        for (const name of keys) builtins.define(target, name, {
            configurable:true, enumerable,
            get() { return lookup()[name]; },
            set(value) { builtins.define(this, name, {configurable:true, enumerable, writable:true, value}); }
        });
    }
    const dispatchEvent = EventTarget.prototype.dispatchEvent;
    const database = deferred(host.loadIndexedDB, {
        invoke, enqueue, Event, EventTarget, DOMException, turn:() => turn, copyRecord, dispatch:dispatchEvent
    });
    expose(globalThis, ["IDBFactory", "IDBRequest", "IDBOpenDBRequest", "IDBVersionChangeEvent",
        "IDBDatabase", "IDBTransaction", "IDBObjectStore"], database);
    builtins.define(globalThis, "indexedDB", {configurable:true, get() { return database().indexedDB; }});
    const sockets = deferred(host.loadWebSocket, {
        observing, rejectObservation, EventTarget, MessageEvent, Event, DOMException,
        invoke, enqueue, cancelTask, tasks:() => tasks, pending, utf8Encode, URL,
        dispatch:Function.prototype.call.bind(dispatchEvent), later:Promise.resolve()
    });
    expose(globalThis, ["WebSocket", "CloseEvent"], sockets);
    installLocale(invoke, stringify, language, host.loadDateTime, deferred, expose);
    installMedia(Event, EventTarget);
    // SPA routers may reset the scroll position on Back and Forward.
    for (const key of ["scrollX","scrollY","pageXOffset","pageYOffset"])
        Object.defineProperty(globalThis, key, {get:() => 0, configurable:true});
    Object.assign(globalThis, {
        window:globalThis, self:globalThis, open:openWindow, opener:null,
        MutationObserver, MutationRecord, TreeWalker, NodeFilter, customElements, CustomElementRegistry,
        getSelection:() => rangeBindings().selection(document),
        document, history, Node, Element, CharacterData, Text, Comment, Event, EventTarget, CustomEvent, KeyboardEvent, Image,
        AbortController, AbortSignal, DOMException, ValidityState, SubmitEvent, FormDataEvent,
        TextEncoder, TextDecoder,
        Document, HTMLDocument:Document, DOMParser, DOMImplementation, DocumentType,
        DocumentFragment, ShadowRoot, HTMLElement, HTMLTemplateElement, HTMLSlotElement, HTMLScriptElement, HTMLStyleElement,
        HTMLDialogElement, HTMLMediaElement, HTMLAudioElement, HTMLVideoElement, Audio, CSS,
        HTMLAnchorElement, HTMLAreaElement, HTMLIFrameElement, HTMLSelectElement, HTMLOptionElement, Option, SVGElement, MathMLElement,
        navigator:Object.freeze({language, languages:Object.freeze([language]), userAgent:"DashDOM"}),
        addEventListener:windowEvents.addEventListener.bind(windowEvents),
        removeEventListener:windowEvents.removeEventListener.bind(windowEvents),
        dispatchEvent:windowEvents.dispatchEvent.bind(windowEvents),
        scroll(){}, scrollTo(){}, scrollBy(){}, getComputedStyle,
        Storage, fetch, Headers:headerLists.Headers, Response, Blob:blobs.Blob, XMLHttpRequest, FormData, URL, URLSearchParams,
        setTimeout, clearTimeout, setInterval, clearInterval, queueMicrotask, requestIdleCallback, cancelIdleCallback,
        requestAnimationFrame, cancelAnimationFrame, Performance, performance,
        IdleDeadline, PageTransitionEvent,
        // Keep values in the page realm. Never inspect or coerce an argument.
        console:{
            log() { recordConsole(0, arguments.length); },
            warn() { recordConsole(2, arguments.length); },
            error() { recordConsole(3, arguments.length); },
            info() { recordConsole(1, arguments.length); },
            debug() { recordConsole(4, arguments.length); }
        }
    });
    Object.assign(globalThis, {ReadableStream, ReadableStreamDefaultReader, EventSource,
        MessageEvent, Worker});
    const dispatch = (message, bytes) => {
        const event = parse(message);
        if (event.type === "ready") {
            setReadiness("interactive");
            dispatchReadiness(document, new Event("DOMContentLoaded", {bubbles:true}));
        } else if (event.type === "finishLoading") {
            if (readiness === "interactive" && !loadingScripts && !inlineFrames.loading) {
                setReadiness("complete");
                const load = new Event("load");
                eventState.get(load).documentLoad = document;
                dispatchReadiness(windowEvents, load);
                dispatchReadiness(windowEvents, new PageTransitionEvent("pageshow"));
            }
        } else if (event.type === "traverse") {
            traverse(event.delta);
        } else if (event.type === "fragment") {
            changeFragment(event.url);
        } else if (event.type === "eventSource" || event.type === "workerMessage" || event.type === "webSocket") {
            pending.get(event.id)?.callback(event);
        } else if (event.type === "task") {
            const task = pending.get(event.id);
            pending.delete(event.id);
            task?.callback(event, bytes);
        } else if (event.type === "interact") {
            return interact(node(event.index), event.action, event.text);
        } else if (event.type === "fill" || event.type === "select" || event.type === "click" || event.type === "press") {
            const el = node(event.index);
            if (event.type === "click" && event.observeButton) {
                // Native code validated a single explicit type=button at
                // this revision. Avoid focus handlers and page overrides.
                activation = {control:el, used:false, url:null};
                try {
                    observedClick = new Event("click", {bubbles:true, cancelable:true, composed:true});
                    dispatchObserved(el, observedClick);
                    popup = activation.url;
                    return "";
                } finally {
                    observedClick = activation = null;
                }
            }
            if (!onActivePage(el)) return "element reference is stale";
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
            if (event.type === "click" && event.capturePopup) {
                activation = {control:el, used:false, url:null};
                try {
                    el.click();
                    popup = activation.url;
                } finally {
                    activation = null;
                }
            }
            else if (event.type === "click") el.click();
            else if (event.type === "press") press(el, event.key);
            else {
                if (el.hasAttribute("readonly") || !onActivePage(el) || invoke("fieldDisabled", el[nodeId]))
                    return "field changed before dispatch";
                if (el.tagName === "SELECT") {
                    const values = event.type === "select" ? event.values : [event.value];
                    const changed = invoke("select", el[nodeId], stringify(values));
                    if (!changed && event.type === "select") return "";
                } else {
                    edited.delete(el);
                    el.value = event.value;
                    editedByUser.add(el);
                    if (textField(el)) setRange(el, el.value.length, el.value.length);
                }
                emitInput(el);
            }
        } else if (event.type === "flush") {
            ++turn;
            timerLevel = 0;
            const output = stringify({tasks,navigation,aborted,popup});
            tasks = [];
            aborted = [];
            navigation = null;
            popup = null;
            return output;
        }
        return "";
    };
    dispatch.setScript = (index = null, blocking = false, task = null) => {
        currentScriptId = task == null ? index : pending.get(task)?.script?.[nodeId] ?? null;
        parserBlocking = blocking;
        writePoint = null;
    };
    if (recordException) {
        // Rust checks the native error brand before calling this private
        // predicate. RangeError also represents DOM and codec limits.
        const ordinaryAsyncError = Set.prototype.has.bind(new Set([
            Error.prototype, TypeError.prototype, ReferenceError.prototype,
            URIError.prototype, EvalError.prototype
        ]));
        dispatch.markRefusal = refusal;
        dispatch.recoverAsync = (error, scheduled) => {
            if (scheduled && scheduledFailure !== error) return false;
            scheduledFailure = null;
            return !isRefusal(error) && ordinaryAsyncError(prototypeOf(error)) && recordException(error);
        };
    }
    if (host.parserFrames) inlineFrames.connect(-1);
    return dispatch;
}
