// Inline frames have their own live DOM. Only the parent page runs script.
// No global evaluator, network loader or cookie store is installed on a view.
({HTMLElement, TokenList, Event, EventTarget, DOMException, nodeId, node, nodes, invoke, parse,
    wrapDocument, documentInfo, onActivePage, listeners, removeListener, eventState,
    enqueue, getComputedStyle, dispatchReadiness, handlerNames, discardSelection}) => {
    const active = new Map(), sandbox = new WeakMap(), firing = new WeakSet();
    const waiting = new Set();
    const handlers = [...handlerNames, "onload", "onerror", "onreadystatechange", "onDOMContentLoaded"];
    const attributes = new Set(["src", "srcdoc", "sandbox", "credentialless", "csp"]);
    class HTMLIFrameElement extends HTMLElement {
        get contentDocument() { return context(this)?.doc ?? null; }
        get contentWindow() { return context(this)?.view ?? null; }
        get srcdoc() { return this.getAttribute("srcdoc") ?? ""; }
        set srcdoc(value) { this.setAttribute("srcdoc", `${value}`); }
        get sandbox() {
            if (!sandbox.has(this)) sandbox.set(this, new TokenList(this, "sandbox"));
            return sandbox.get(this);
        }
        set sandbox(value) { this.sandbox.value = value; }
        get credentialless() { return this.hasAttribute("credentialless"); }
        set credentialless(value) {
            if (value) this.setAttribute("credentialless", "");
            else this.removeAttribute("credentialless");
        }
        get csp() { return this.getAttribute("csp") ?? ""; }
        set csp(value) { this.setAttribute("csp", value); }
    }
    function resetListeners(target) {
        const map = listeners.get(target);
        for (const list of map.values())
            for (const entry of list) removeListener(list, entry);
        map.clear();
        for (const key of handlers) {
            if (Object.getOwnPropertyDescriptor(target, key)?.configurable) delete target[key];
        }
    }
    function createView(slot) {
        const view = new EventTarget();
        const location = Object.freeze({
            get href() { return documentInfo.get(slot.doc).url; },
            toString() { return this.href; }
        });
        return Object.defineProperties(view, {
            document:{get:() => slot.doc}, location:{value:location},
            window:{value:view}, self:{value:view}, parent:{value:globalThis}, top:{value:globalThis},
            frameElement:{get:() => slot.element}, closed:{get:() => !slot.element},
            getSelection:{value:() => slot.element ? slot.doc.getSelection() : null},
            getComputedStyle:{value:getComputedStyle}
        });
    }
    function detach(element, reuse = false) {
        const slot = active.get(element);
        if (!slot) return;
        active.delete(element);
        const info = documentInfo.get(slot.doc);
        waiting.delete(info);
        if (info.stream) invoke("frameWrite", slot.doc[nodeId], "", "close");
        info.stream = info.view = info.slot = slot.element = null;
        discardSelection(slot.doc);
        info.readiness = "complete";
        if (reuse) return slot;
    }
    function load(element) {
        if (firing.has(element)) return;
        firing.add(element);
        try { dispatchReadiness(element, new Event("load")); }
        finally { firing.delete(element); }
    }
    // Preserve insertion order, including a burst of srcdoc insertions in one
    // turn. A detached or superseded document leaves the queue immediately.
    let scheduled = false;
    function later(info) {
        if (!scheduled) {
            enqueue({delay:0}, () => {
                scheduled = false;
                for (const entry of [...waiting]) {
                    if (waiting.delete(entry)) load(entry.slot.element);
                }
            });
            scheduled = true;
        }
        waiting.add(info);
    }
    function context(element, inserted = false, previous = null) {
        if (active.has(element)) return active.get(element);
        const data = invoke("frameDocument", element[nodeId]);
        if (!data) return null;
        const doc = wrapDocument(data), info = documentInfo.get(doc);
        const slot = previous || {view:null};
        slot.element = element;
        slot.doc = doc;
        if (slot.view) resetListeners(slot.view);
        else slot.view = createView(slot);
        active.set(element, slot);
        info.slot = slot;
        info.view = slot.view;
        if (inserted) {
            if (info.url === "about:srcdoc") later(info);
            else load(element);
        }
        return slot;
    }

    // Capture moved subtrees before a fragment is drained. Only change
    // browsing state after the native hierarchy and budget checks succeed.
    function connect(root, old) {
        for (const id of invoke("frameCandidates", root))
            if (!old?.has(id)) context(node(id), true);
    }
    function plan(op, index, key, value, parsed) {
        if (op === "set" || op === "unset") {
            const element = nodes.get(index);
            if (!attributes.has(key) || !(element instanceof HTMLIFrameElement) ||
                !onActivePage(element) || (key === "src" && invoke("attr", index, "srcdoc") !== null) ||
                (op === "unset" && invoke("attr", index, key) === null)) return;
            return () => context(element, true, detach(element, true));
        }
        if (op === "setData" || op === "setFieldValue" || (op === "adjacent" && !parsed)) return;
        const incoming = new Set();
        let root = index, old;
        if (parsed) {
            if (op === "adjacent" && (key === "beforebegin" || key === "afterend"))
                root = nodes.get(index)?.parentNode?.[nodeId];
            if (root != null) old = new Set(invoke("frameCandidates", root));
        } else if (op !== "remove" && op !== "setText" && op !== "setHtml") {
            const roots = op === "editChildren" ? parse(value) : [Number(key)];
            for (const id of new Set(roots))
                for (const child of invoke("frameCandidates", id)) incoming.add(node(child));
        }
        if (!active.size && !incoming.size && !old) return;
        return () => {
            for (const element of active.keys())
                if (incoming.has(element) || !onActivePage(element)) detach(element);
            if (old) connect(root, old);
            for (const element of incoming) context(element, true);
        };
    }
    function current(doc) {
        const info = documentInfo.get(doc);
        if (!info?.slot) throw new DOMException("No inline document stream", "InvalidStateError");
        return info;
    }
    function update(doc, info, source, action) {
        const clearing = [];
        if (action !== "write") {
            // Keep handlers on unrelated documents and previously detached
            // nodes. Don't touch any listener if parsing or charging fails.
            for (const [index, item] of nodes) {
                if (item === doc || !(listeners.get(item)?.size || handlers.some(key => Object.hasOwn(item, key)))) continue;
                if (invoke("owner", index) === doc[nodeId] && invoke("connected", index, "any"))
                    clearing.push(item);
            }
        }
        const result = invoke("frameWrite", doc[nodeId], source, action);
        if (action !== "write") {
            waiting.delete(info);
            for (const item of clearing) resetListeners(item);
            resetListeners(doc);
            resetListeners(info.view);
            info.stream = {source:""};
            info.readiness = "loading";
        }
        [info.mode, info.url] = result;
        info.stream.source = source;
    }
    function open(doc) {
        update(doc, current(doc), "", "open");
        return doc;
    }
    function write(doc, parts, newline) {
        let text = "";
        for (const part of parts) text += `${part}`;
        if (newline) text += "\n";
        const info = current(doc);
        // Native parsing charges the cumulative input against the shared
        // document quota. Publish the new buffer only after a successful edit.
        if (!info.stream) update(doc, info, text, "replace");
        else if (text) update(doc, info, info.stream.source + text, "write");
    }
    function close(doc) {
        const info = current(doc);
        if (!info.stream) return;
        const [mode] = invoke("frameWrite", doc[nodeId], info.stream.source, "finish");
        info.mode = mode;
        info.stream = null;
        // An event handler may remove the frame or open another stream.
        const generation = info.completion = {};
        const valid = () => info.slot && !info.stream && info.completion === generation;
        info.readiness = "interactive";
        dispatchReadiness(doc, new Event("readystatechange"));
        if (!valid()) return;
        dispatchReadiness(doc, new Event("DOMContentLoaded", {bubbles:true}));
        if (!valid()) return;
        info.readiness = "complete";
        dispatchReadiness(doc, new Event("readystatechange"));
        if (!valid()) return;
        const event = new Event("load");
        eventState.get(event).documentLoad = doc;
        dispatchReadiness(info.view, event);
        if (valid()) load(info.slot.element);
    }
    return {HTMLIFrameElement, plan, connect, open, write, close, get loading() { return !!waiting.size; }};
}
