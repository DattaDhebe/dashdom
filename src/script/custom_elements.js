// Only defined names participate in upgrades and reactions. The shared
// map lets ordinary edits skip this module until the first definition.
({customDefinitions, reservedNames, foreignNamespaces, localNames, nodeId, invoke, node, nodes,
    document, childHandle, onActivePage, windowEvents, Event, DOMException, HTMLTemplateElement,
    recordCallbackFailure},
    {Map, WeakMap, Set, parse}) => {
    const constructors = new Map(), customState = new WeakMap(), waiting = new Map();
    const customName = name => name.length <= 128 &&
        /^[a-z][a-z0-9_.-]*-[a-z0-9_.-]*$/.test(name) && !reservedNames.has(name);
    let registering = false;
    function customError(error) {
        if (error?.name === "InternalError") throw error;
        recordCallbackFailure?.();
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
    return {CustomElementRegistry, customElements, constructors, customState, upgradeElement,
        upgradeTree, planReactions};
}
