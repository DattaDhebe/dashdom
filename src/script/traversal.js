// Traverse live DOM edges one step at a time. Keeping no precomputed tree
// lets callers reuse a walker for template fragments and edit during a visit.
({positionHandle, DOMException}, {WeakMap, keysOf, define, Symbol}) => {
    const walkers = new WeakMap();
    const ACCEPT = 1, REJECT = 2, SKIP = 3;
    const NodeFilter = () => { throw new TypeError("Illegal invocation"); };
    const constants = {
        FILTER_ACCEPT:ACCEPT, FILTER_REJECT:REJECT, FILTER_SKIP:SKIP,
        SHOW_ALL:0xffffffff, SHOW_ELEMENT:1, SHOW_ATTRIBUTE:2, SHOW_TEXT:4,
        SHOW_CDATA_SECTION:8, SHOW_ENTITY_REFERENCE:16, SHOW_ENTITY:32,
        SHOW_PROCESSING_INSTRUCTION:64, SHOW_COMMENT:128, SHOW_DOCUMENT:256,
        SHOW_DOCUMENT_TYPE:512, SHOW_DOCUMENT_FRAGMENT:1024, SHOW_NOTATION:2048
    };
    const keys = keysOf(constants);
    for (let i = 0; i < keys.length; i++) {
        const name = keys[i];
        define(NodeFilter, name, {__proto__:null, value:constants[name], enumerable:true});
    }

    function test(state, node) {
        if (state.active) throw new DOMException("Filter is already running", "InvalidStateError");
        if (!(state.mask & (1 << (node.nodeType - 1)))) return SKIP;
        const filter = state.filter;
        if (!filter) return ACCEPT;
        state.active = true;
        try {
            const decision = typeof filter === "function" ? filter(node) : filter.acceptNode(node);
            return +decision & 0xffff;
        } finally { state.active = false; }
    }
    function child(state, edge, sibling) {
        let node = state.current[edge];
        while (node) {
            const result = test(state, node);
            if (result === ACCEPT) return state.current = node;
            const nested = result === SKIP && node[edge];
            if (nested) {
                node = nested;
                continue;
            }
            // Rise through skipped parents, stopping at the original depth.
            while (node) {
                const other = node[sibling];
                if (other) { node = other; break; }
                node = node.parentNode;
                if (!node || node === state.root || node === state.current) return null;
            }
        }
        return null;
    }
    function adjacent(state, sibling, edge) {
        let node = state.current;
        if (node === state.root) return null;
        while (node) {
            let candidate = node[sibling];
            while (candidate) {
                node = candidate;
                const result = test(state, node);
                if (result === ACCEPT) return state.current = node;
                candidate = (result !== REJECT && node[edge]) || node[sibling];
            }
            node = node.parentNode;
            if (!node || node === state.root || test(state, node) === ACCEPT) return null;
        }
        return null;
    }
    class TreeWalker {
        constructor() { throw new TypeError("Illegal constructor"); }
        get [Symbol.toStringTag]() { return "TreeWalker"; }
        get root() { return walkers.get(this).root; }
        get whatToShow() { return walkers.get(this).mask; }
        get filter() { return walkers.get(this).filter; }
        get currentNode() { return walkers.get(this).current; }
        set currentNode(value) {
            positionHandle(value);
            walkers.get(this).current = value;
        }
        parentNode() {
            const state = walkers.get(this);
            let node = state.current;
            while (node && node !== state.root) {
                node = node.parentNode;
                if (node && test(state, node) === ACCEPT) return state.current = node;
            }
            return null;
        }
        firstChild() { return child(walkers.get(this), "firstChild", "nextSibling"); }
        lastChild() { return child(walkers.get(this), "lastChild", "previousSibling"); }
        nextSibling() { return adjacent(walkers.get(this), "nextSibling", "firstChild"); }
        previousSibling() { return adjacent(walkers.get(this), "previousSibling", "lastChild"); }
        nextNode() {
            const state = walkers.get(this);
            let node = state.current, result = ACCEPT;
            for (;;) {
                let next = result !== REJECT && node.firstChild;
                while (!next) {
                    if (!node || node === state.root) return null;
                    next = node.nextSibling;
                    if (!next) node = node.parentNode;
                }
                node = next;
                result = test(state, node);
                if (result === ACCEPT) return state.current = node;
            }
        }
        previousNode() {
            const state = walkers.get(this);
            let node = state.current;
            while (node !== state.root) {
                let candidate = node.previousSibling;
                while (candidate) {
                    node = candidate;
                    let result = test(state, node);
                    while (result !== REJECT) {
                        const last = node.lastChild;
                        if (!last) break;
                        node = last;
                        result = test(state, node);
                    }
                    if (result === ACCEPT) return state.current = node;
                    candidate = node.previousSibling;
                }
                if (node === state.root) return null;
                node = node.parentNode;
                if (!node) return null;
                if (test(state, node) === ACCEPT) return state.current = node;
            }
            return null;
        }
    }
    function create(root, mask, filter) {
        positionHandle(root);
        mask = +mask >>> 0;
        if (filter !== null && typeof filter !== "object" && typeof filter !== "function")
            throw new TypeError("expected a node filter");
        const walker = Object.create(TreeWalker.prototype);
        walkers.set(walker, {root, current:root, mask, filter, active:false});
        return walker;
    }
    return {TreeWalker, NodeFilter, create};
}
