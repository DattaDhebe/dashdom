({mutationTargets, invoke, queueDelivery, node, nodes, nodeId, positionHandle, document,
    codeUnits, DocumentFragment, HTMLTemplateElement, recordCallbackFailure},
    {WeakMap, Set, Map, define, freeze, parse}) => {
    // Registrations and records belong to this page. Native edits still run
    // synchronously. The existing job queue delivers only successful edits.
    const observerStates = new WeakMap(), pendingObservers = new Set();
    let registrations = 0, childListeners = 0;
    let queuedRecords = 0, queuedNodes = 0, queuedText = 0;
    function mutationList(nodes) {
        define(nodes, "item", {__proto__:null, value(i) { return this[i >>> 0] ?? null; }});
        return freeze(nodes);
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
    function deliver() {
        const batch = [...pendingObservers];
        pendingObservers.clear();
        for (const state of batch) {
            const records = takeMutationRecords(state);
            if (records.length) {
                // An ordinary callback error must not suppress other observers.
                try { state.callback.call(state.observer, records, state.observer); }
                catch (error) {
                    if (error?.name === "InternalError") throw error;
                    recordCallbackFailure?.();
                }
            }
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
    return {MutationObserver, MutationRecord, planMutation, frameRecords, deliver};
}
