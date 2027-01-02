// Installed once per page. The host function and pending work stay private
// to this closure. Host calls carry data, never interpolated source code.
(host, locationJSON, language, javascript, observing, recordConsole, recordException) => {
    "use strict";
    const parse = JSON.parse, stringify = JSON.stringify, hasOwn = Object.hasOwn;
    // Preserve validated host arguments such as the shadow mode if page code replaces String.
    const asString = String;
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
    let frameSeen = false, rangeAPI, channelAPI, syncWindowIds;
    const mutationOps = new Set(["set", "unset", "setFieldValue", "setData", "setText", "setHtml",
        "remove", "adjacent", "append", "before", "replaceChild", "editChildren"]);
    function invoke(op, index = -1, key = "", value = "", splice) {
        key = asString(key);
        value = asString(value);
        const commit = mutationTargets.size && (mutationOps.has(op) || op === "frameWrite" && value !== "close")
            && observers().planMutation(op, index, key, value);
        const react = customDefinitions.size && mutationOps.has(op) && custom().planReactions(op, index, key, value);
        const parsedFrames = (op === "adjacent" || op === "setHtml") && /<iframe[\s/>]/i.test(op === "adjacent" ? value : key);
        const frames = (frameSeen && mutationOps.has(op) || parsedFrames) &&
            inlineFrames().plan(op, index, key, value, parsedFrames);
        const adjust = rangeAPI && (mutationOps.has(op) || op === "frameWrite") &&
            rangeAPI.plan(op, index, key, value, splice);
        if (op === "frameWrite" && mutationTargets.size && (value === "write" || value === "finish"))
            value += "Observed";
        const reply = parse(host(op, index, key, value));
        if ("error" in reply) throw refusal(new Error(reply.error));
        if (hasOwn(reply, "windowIds")) syncWindowIds?.(reply.windowIds);
        if (adjust) adjust();
        if (op === "frameWrite" && reply.result?.[2]) observers.peek()?.frameRecords(reply.result[2]);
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
    const keysOf = Object.keys, defineProperty = Object.defineProperty;
    function defineConstants(type, values) {
        // Deferred constructors can first load after a page changes Array's iterator.
        const keys = keysOf(values);
        for (let i = 0; i < keys.length; i++) {
            const key = keys[i];
            const descriptor = {__proto__:null, value:values[key], enumerable:true};
            defineProperty(type, key, descriptor);
            defineProperty(type.prototype, key, descriptor);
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

    function signalState(signal) {
        return signal == null ? null : cancellation().signalState(signal);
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
                tag === "audio" ? playback().HTMLAudioElement : tag === "video" ? playback().HTMLVideoElement :
                tag === "iframe" ? inlineFrames().HTMLIFrameElement :
                tag === "dialog" ? dialogs().HTMLDialogElement :
                tag === "a" ? links().HTMLAnchorElement : tag === "area" ? links().HTMLAreaElement :
                tag === "select" ? selects().HTMLSelectElement :
                tag === "option" ? selects().HTMLOptionElement : Element;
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
            if (clone.ownerDocument === document && customDefinitions.size) custom().upgradeTree(clone);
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
    function childHandle(child) {
        if (child instanceof Document) throw new DOMException("Invalid child", "HierarchyRequestError");
        return positionHandle(child);
    }

    let pendingSlots = null, deliveryQueued = false;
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
        observers.peek()?.deliver();
        if (slots) for (const id of slots) {
            const slot = node(id);
            slotEvent = new Event("slotchange", {bubbles:true});
            try { EventTarget.prototype.dispatchEvent.call(slot, slotEvent); }
            finally { slotEvent = null; }
        }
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
            const mode = asString(options?.mode);
            if (mode !== "open" && mode !== "closed") throw new TypeError("Expected open or closed mode");
            const assignment = options.slotAssignment === undefined ? "named" : asString(options.slotAssignment);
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
            const id = invoke("attachShadow", childHandle(this), mode);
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
        get style() { return styles().inlineStyle(this); }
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
                if (type === "number" && !Number.isFinite(validation().numeric(value))) return "";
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
        get willValidate() { return validation().candidate(this); }
        get validity() { return validation().state(this); }
        get validationMessage() { return validation().validationMessage(this); }
        setCustomValidity(message) { validation().setCustomValidity(this, message); }
        checkValidity() { return validation().validate(this, false); }
        reportValidity() { return validation().validate(this, true); }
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
            const {checkSubmitter, constructingForms, SubmitEvent, submitForm} = forms();
            checkSubmitter(this, submitter);
            if (submitting.has(this) || constructingForms.has(this) || !onActivePage(this)) return;
            const attempt = ++submissions;
            submitting.add(this);
            try {
                if (!this.noValidate && !submitter?.formNoValidate && !validation().validate(this, true)) return;
                const event = new SubmitEvent("submit", {bubbles:true, cancelable:true, submitter});
                if (this.dispatchEvent(event) && submissions === attempt) submitForm(this, submitter);
            } finally { submitting.delete(this); }
        }
        // Direct submit bypasses interactive validation and the submit event.
        submit() { submissions++; forms().submitForm(this, null); }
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
    class HTMLElement extends Element {
        constructor(index, token) {
            if (token === wrapping) {
                super(index);
                return;
            }
            const definition = custom.peek()?.constructors.get(new.target);
            if (!definition) throw new TypeError("Illegal constructor");
            const entry = definition.stack.at(-1);
            if (entry?.constructed) throw new TypeError("Element already constructed");
            const element = entry ? entry.element : node(invoke("create", -1, definition.name));
            if (entry) entry.constructed = true;
            else custom().customState.set(element, definition);
            return Object.setPrototypeOf(element, new.target.prototype);
        }
        static [Symbol.hasInstance](node) {
            if (this !== HTMLElement) return Function.prototype[Symbol.hasInstance].call(this, node);
            return node instanceof Element && node.namespaceURI === "http://www.w3.org/1999/xhtml";
        }
    }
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
    const editedByUser = new WeakSet();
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
    function formMethod(raw) {
        const method = raw?.toLowerCase();
        return method === "post" || method === "dialog" ? method : "get";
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
        static createObjectURL(blob) { return requests().blobs.create(blob); }
        static revokeObjectURL(url) {
            if (!arguments.length) throw new TypeError("expected an object URL");
            const text = `${url}`;
            try { requests.peek()?.blobs.revoke(invoke("resolveURL", -1, text)); }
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
            return inlineFrames().open(this);
        }
        close() { if (this !== document) inlineFrames().close(this); }
        write(...parts) {
            if (this === document) writeFragment(parts, false);
            else inlineFrames().write(this, parts, false);
        }
        writeln(...parts) {
            if (this === document) writeFragment(parts, true);
            else inlineFrames().write(this, parts, true);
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
            if (this === document && customDefinitions.size) custom().upgradeElement(element);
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
            return traversal().create(root, whatToShow, filter);
        }
        createComment(text) { return makeData(this, "createComment", text); }
        createTextNode(text) { return makeData(this, "createText", text); }
        importNode(source, deep = false) {
            if (source instanceof Document || shadowData.has(source) || source instanceof DocumentType)
                throw new DOMException("Unsupported import", "NotSupportedError");
            const copy = node(invoke("clone", childHandle(source), !!deep));
            if (codeUnits.size) copyData(source, copy, deep);
            if (hasAuxiliary) invoke("setOwner", copy[nodeId], this[nodeId]);
            if (this === document && customDefinitions.size) custom().upgradeTree(copy);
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
    // A feature check or saved reference to fetch needs no response classes.
    function fetch(url, options = {}) {
        return requests().requestResource(url, options ?? {}, false);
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
                EventTarget, DOMException, enqueue, cancelTask, refusal, blobType:() => requests.peek()?.Blob,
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
    const copyRecord = makeCopyRecord(name => { throw new DOMException(name, name); });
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
    const builtins = {freeze:Object.freeze, defineMany:Object.defineProperties,
        Map, Set, WeakMap, WeakSet, Symbol, keysOf, define:defineProperty, entries:Object.entries,
        Bytes:Utf8Bytes, isView:ArrayBuffer.isView, setBytes:Function.prototype.call.bind(Utf8Bytes.prototype.set),
        mapGet:Function.prototype.call.bind(Map.prototype.get), mapSet:Function.prototype.call.bind(Map.prototype.set),
        mapDelete:Function.prototype.call.bind(Map.prototype.delete),
        tag:Symbol.toStringTag, parse, stringify};
    function deferred(load, platform) {
        let api, loading = false;
        const lookup = () => {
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
        // Cloning ordinary objects and revoking unknown URLs need no constructor.
        defineProperty(lookup, "peek", {value:() => api});
        return lookup;
    }
    function expose(target, keys, lookup, enumerable = true) {
        // Resolve each name independently so that reading one constructor
        // never reinstalls a sibling that page code deleted or replaced.
        for (const name of keys) builtins.define(target, name, {
            configurable:true, enumerable,
            get() { return lookup()[name]; },
            set(value) { builtins.define(this, name, {__proto__:null, configurable:true, enumerable, writable:true, value}); }
        });
    }
    const dispatchEvent = EventTarget.prototype.dispatchEvent;
    const recordCallbackFailure = host.recordCallbackFailure;
    const observers = deferred(host.loadObservers, {
        mutationTargets, invoke, queueDelivery, node, nodes, nodeId, positionHandle, document,
        codeUnits, DocumentFragment, HTMLTemplateElement, recordCallbackFailure
    });
    expose(globalThis, ["MutationObserver", "MutationRecord"], observers);
    const custom = deferred(host.loadCustomElements, {
        customDefinitions, reservedNames, foreignNamespaces, localNames, nodeId, invoke, node, nodes,
        document, childHandle, onActivePage, windowEvents, Event, DOMException, HTMLTemplateElement,
        recordCallbackFailure
    });
    expose(globalThis, ["CustomElementRegistry", "customElements"], custom);
    const selects = deferred(host.loadSelect, {HTMLElement, Element, document, node, invoke, nodeId});
    expose(globalThis, ["HTMLSelectElement", "HTMLOptionElement", "Option"], selects);
    const validation = deferred(host.loadValidation, {invoke, node, nodeId, Event, URL, textField, editedByUser, isSubmit});
    expose(globalThis, ["ValidityState"], validation);
    const links = deferred(host.loadLinks, {HTMLElement, invoke, nodeId, urlParts, urlOperation});
    expose(globalThis, ["HTMLAnchorElement", "HTMLAreaElement"], links);
    const keyboard = deferred(host.loadKeyboard, {
        Event, invoke, nodeId, node, document, onActivePage, textField, range, setRange, isSubmit,
        refusal, edited, editedByUser, submissions:() => submissions, navigating:() => !!navigation
    });
    expose(globalThis, ["KeyboardEvent"], keyboard);
    const cancellation = deferred(host.loadCancellation, {Event, EventTarget, DOMException, enqueue});
    expose(globalThis, ["AbortSignal", "AbortController"], cancellation);
    const forms = deferred(host.loadForms, {
        Event, HTMLElement, Pairs, URLSearchParams, DOMException, isSubmit, observing, rejectObservation,
        onActivePage, invoke, nodeId, node, dialogs:() => dialogs(), href:() => address.href,
        navigate:request => { navigation = request; }
    });
    expose(globalThis, ["FormData", "SubmitEvent", "FormDataEvent"], forms);
    const requests = deferred(host.loadRequests, {
        host, origin:address.origin, invoke, refusal, observing, rejectObservation, enqueue, cancelTask, resolved,
        signalState, DOMException, isFormData:value => !!forms.peek() && value instanceof forms().FormData,
        URLSearchParams, codecOptions, Utf8Bytes, utf8Encode,
        inputBytes, bufferLength, typedFields
    });
    expose(globalThis, ["Headers", "Response", "Blob", "ReadableStream", "ReadableStreamDefaultReader"], requests);
    const clients = deferred(host.loadClients, {
        requests, invoke, observing, rejectObservation, pending, enqueue, cancelTask,
        tasks:() => tasks, nextId:() => next + 1, cancellation, Event, EventTarget, MessageEvent,
        DOMException, defineConstants, copyRecord, utf8Encode, typedFields
    });
    expose(globalThis, ["XMLHttpRequest", "EventSource", "Worker"], clients);
    const database = deferred(host.loadIndexedDB, {
        invoke, enqueue, Event, EventTarget, DOMException, turn:() => turn, copyRecord, dispatch:dispatchEvent,
        recordCallbackFailure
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
    const inlineFrames = deferred(host.loadFrames, {
        discardSelection:doc => rangeAPI?.discard(doc),
        HTMLElement, TokenList, Event, EventTarget, DOMException, nodeId, node, nodes, invoke, parse,
        wrapDocument, documentInfo, onActivePage, listeners, removeListener, eventState,
        enqueue, getComputedStyle, dispatchReadiness,
        handlers:[...handlerNames, "onload", "onerror", "onreadystatechange", "onDOMContentLoaded"]
    });
    expose(globalThis, ["HTMLIFrameElement"], inlineFrames);
    const dialogs = deferred(host.loadDialogs, {
        HTMLElement, DOMException, Event, document, onActivePage, enqueue,
        canFocus: el => invoke("focusable", el[nodeId]),
        isModal: el => invoke("isModal", el[nodeId]),
        setModal: (el, active) => invoke("setModal", el[nodeId], active)
    });
    expose(globalThis, ["HTMLDialogElement", "ToggleEvent"], dialogs);
    const traversal = deferred(host.loadTraversal, {positionHandle, DOMException});
    expose(globalThis, ["TreeWalker", "NodeFilter"], traversal);
    const playback = deferred(host.loadPlayback, {
        HTMLElement, document, invoke, nodeId, enqueue, Event, DOMException, defineConstants
    });
    expose(globalThis, ["HTMLMediaElement", "HTMLAudioElement", "HTMLVideoElement", "Audio"], playback);
    const styles = deferred(host.loadStyles, {
        Element, DOMException, invoke, nodeId, onActivePage, findSlot, shadowData
    });
    expose(globalThis, ["CSS"], styles);
    function getComputedStyle(element, pseudo) {
        return styles().getComputedStyle(element, pseudo);
    }
    // Reading the viewport or testing whether matchMedia exists does not
    // need a media query parser. Keep the shared dimensions in the core.
    const width = 1280, height = 720;
    const screen = Object.freeze({width, height, availWidth:width, availHeight:height,
        colorDepth:24, pixelDepth:24});
    function dimension(name, value) {
        Object.defineProperty(globalThis, name, {get:() => value, configurable:true, enumerable:true});
    }
    dimension("innerWidth", width);
    dimension("innerHeight", height);
    dimension("devicePixelRatio", 1);
    dimension("screen", screen);

    const media = deferred(host.loadMedia, {Event, EventTarget, width, height});
    expose(globalThis, ["MediaQueryList", "MediaQueryListEvent"], media);
    function matchMedia(input) {
        if (!arguments.length) throw new TypeError("Expected a media query");
        return media().matchMedia(input);
    }
    // SPA routers may reset the scroll position on Back and Forward.
    for (const key of ["scrollX","scrollY","pageXOffset","pageYOffset"])
        Object.defineProperty(globalThis, key, {get:() => 0, configurable:true});
    Object.assign(globalThis, {
        window:globalThis, self:globalThis, open:openWindow, opener:null,
        getSelection:() => rangeBindings().selection(document),
        document, history, Node, Element, CharacterData, Text, Comment, Event, EventTarget, CustomEvent, Image,
        DOMException,
        TextEncoder, TextDecoder,
        Document, HTMLDocument:Document, DOMParser, DOMImplementation, DocumentType,
        DocumentFragment, ShadowRoot, HTMLElement, HTMLTemplateElement, HTMLSlotElement, HTMLScriptElement, HTMLStyleElement,
        SVGElement, MathMLElement,
        navigator:Object.freeze({language, languages:Object.freeze([language]), userAgent:"DashDOM"}),
        addEventListener:windowEvents.addEventListener.bind(windowEvents),
        removeEventListener:windowEvents.removeEventListener.bind(windowEvents),
        dispatchEvent:windowEvents.dispatchEvent.bind(windowEvents),
        scroll(){}, scrollTo(){}, scrollBy(){}, getComputedStyle, matchMedia,
        Storage, fetch, URL, URLSearchParams, MessageEvent,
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
    // Ordinary inherited accessors preserve lexical bindings, assignments
    // and ReferenceError on unresolved identifiers in QuickJS. A Proxy in
    // the global prototype chain would swallow missing-name errors.
    if (host.windowIds) {
        const base = prototypeOf(pageWindow), names = Object.create(base);
        const reserved = new Set(Object.getOwnPropertyNames(pageWindow));
        const protectedName = Set.prototype.has.bind(reserved);
        const add = Reflect.defineProperty, remove = Reflect.deleteProperty;
        let current = {__proto__:null};
        Object.setPrototypeOf(pageWindow, names);
        syncWindowIds = pairs => {
            const next = {__proto__:null};
            for (let i = 0; i < pairs.length; ++i) {
                const key = pairs[i][0];
                if (protectedName(key) || key in base) continue;
                next[key] = pairs[i][1];
                if (hasOwn(names, key)) continue;
                add(names, key, {__proto__:null, configurable:true,
                    get() { return current[key] === undefined ? undefined : node(current[key]); },
                    set(value) {
                        defineProperty(this, key, {__proto__:null, value,
                            writable:true, enumerable:true, configurable:true});
                    }
                });
            }
            const keys = keysOf(current);
            for (let i = 0; i < keys.length; ++i)
                if (!hasOwn(next, keys[i])) remove(names, keys[i]);
            current = next;
        };
        syncWindowIds(parse(host.windowIds));
        delete host.windowIds;
    }
    const dispatch = (message, bytes) => {
        const event = parse(message);
        if (event.type === "ready") {
            setReadiness("interactive");
            dispatchReadiness(document, new Event("DOMContentLoaded", {bubbles:true}));
        } else if (event.type === "finishLoading") {
            if (readiness === "interactive" && !loadingScripts && !inlineFrames.peek()?.loading) {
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
            return keyboard().interact(node(event.index), event.action, event.text);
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
                if (node(invoke("active")) !== el) return "control lost focus before dispatch";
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
            else if (event.type === "press") keyboard().press(el, event.key);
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
    if (host.parserFrames) inlineFrames().connect(-1);
    return dispatch;
}
