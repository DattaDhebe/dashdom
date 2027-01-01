// DOM boundary points use UTF-16 offsets in CharacterData and child indices
// elsewhere. Keep these bindings lazy on pages which do not use ranges.
({document, node, nodes, positionHandle, invoke, parse, enqueue, Event, DOMException,
    Document, DocumentFragment, DocumentType, CharacterData, Text, Element, HTMLTemplateElement,
    defineConstants, shadowData}) => {
    const internal = {}, ranges = new WeakMap(), live = new Set();
    const selections = new WeakMap(), views = new WeakMap();
    const fail = name => { throw new DOMException(name, name); };
    const point = (node, offset) => ({node, offset});
    const same = (a, b) => a.node === b.node && a.offset === b.offset;
    const owner = n => n instanceof Document ? n : n.ownerDocument;
    const length = n => n instanceof CharacterData ? n.length : n.childNodes.length;
    const index = n => n.parentNode.childNodes.indexOf(n);
    function boundary(n, offset) {
        positionHandle(n);
        offset = offset >>> 0;
        if (n instanceof DocumentType) fail("InvalidNodeTypeError");
        if (offset > length(n)) fail("IndexSizeError");
        return point(n, offset);
    }
    function around(n, after) {
        positionHandle(n);
        const parent = n.parentNode;
        if (!parent) fail("InvalidNodeTypeError");
        return point(parent, index(n) + Number(after));
    }
    function path(n) {
        const result = [];
        for (; n; n = n.parentNode) result.push(n);
        return result.reverse();
    }
    // The paths have a common prefix if and only if they belong to the
    // same physical tree. Neither slots nor frame hosts cross that boundary.
    function common(a, b) {
        const left = path(a.node), right = path(b.node);
        let i = 0;
        while (i < left.length && left[i] === right[i]) i++;
        if (!i) return null;
        return {ancestor:left[i - 1], left:left[i], right:right[i]};
    }
    function compare(a, b) {
        if (a.node === b.node) return Math.sign(a.offset - b.offset);
        const pair = common(a, b);
        if (!pair) return null;
        if (!pair.left) return a.offset <= index(pair.right) ? -1 : 1;
        if (!pair.right) return index(pair.left) < b.offset ? -1 : 1;
        return index(pair.left) < index(pair.right) ? -1 : 1;
    }
    function state(range) {
        const data = ranges.get(range);
        if (!data) throw new TypeError("Expected a range");
        return data;
    }
    function update(data, start, end) {
        if (same(data.start, start) && same(data.end, end)) return;
        data.start = start;
        data.end = end;
        if (data.selected) {
            if (start.node.getRootNode() !== data.selected.doc) assign(data.selected, null);
            else changed(data.selected);
        }
    }
    function setEdge(range, p, atEnd) {
        const data = state(range);
        const a = atEnd ? data.start : p, b = atEnd ? p : data.end;
        const order = compare(a, b);
        if (order === null || order > 0) update(data, p, p);
        else update(data, a, b);
    }
    function create(start, end = start) {
        const range = new Range();
        update(state(range), start, end);
        return range;
    }
    class AbstractRange {
        constructor(key, start, end) {
            if (key !== internal) throw new TypeError("Illegal constructor");
            ranges.set(this, {start, end, selected:null});
        }
        get startContainer() { return state(this).start.node; }
        get startOffset() { return state(this).start.offset; }
        get endContainer() { return state(this).end.node; }
        get endOffset() { return state(this).end.offset; }
        get collapsed() { return same(state(this).start, state(this).end); }
    }
    class StaticRange extends AbstractRange {
        constructor(init) {
            const {startContainer:a, startOffset:i, endContainer:b, endOffset:j} = init;
            positionHandle(a);
            positionHandle(b);
            if (i === undefined || j === undefined) throw new TypeError("Expected both offsets");
            if (a instanceof DocumentType || b instanceof DocumentType) fail("InvalidNodeTypeError");
            super(internal, point(a, i >>> 0), point(b, j >>> 0));
        }
    }

    // Take an immutable traversal plan before edits start. Fully selected
    // nodes move as a unit. Partial ancestors need a shallow copy and only
    // their selected children. Text and comments use character boundaries.
    function contents(range, mode) {
        const {start, end} = state(range);
        const copying = mode === "clone", text = mode === "text";
        const fragment = text || mode === "delete" ? null : owner(start.node).createDocumentFragment();
        if (same(start, end)) return text ? "" : fragment;
        const {ancestor, left} = common(start, end);
        const pieces = [], result = [];
        function visit(n, a, b, parent) {
            if (n instanceof CharacterData) {
                const first = a ? a.offset : 0, last = b ? b.offset : n.length;
                if (text) {
                    if (n instanceof Text) result.push(n.data.slice(first, last));
                } else {
                    pieces.push({n, parent, first, last});
                }
                return;
            }
            const children = n.childNodes;
            const childAt = edge => {
                if (!edge || edge.node === n) return null;
                let child = edge.node;
                while (child.parentNode !== n) child = child.parentNode;
                return child;
            };
            const from = childAt(a), to = childAt(b);
            const i = from ? children.indexOf(from) : a?.offset ?? 0;
            const stop = to ? children.indexOf(to) + 1 : b?.offset ?? children.length;
            for (let at = i; at < stop; at++) {
                const child = children[at], partial = child === from || child === to;
                if (text) {
                    if (!(child instanceof DocumentType))
                        visit(child, child === from ? a : null, child === to ? b : null, null);
                } else if (partial) {
                    let next = parent;
                    if (fragment && !(child instanceof CharacterData)) {
                        next = {n:child, parent, shell:true};
                        pieces.push(next);
                    }
                    visit(child, child === from ? a : null, child === to ? b : null, next);
                } else {
                    if (child instanceof DocumentType && fragment) fail("HierarchyRequestError");
                    pieces.push({n:child, parent});
                }
            }
        }
        visit(ancestor, start, end, null);
        if (text) return result.join("");
        const collapse = left ? point(ancestor, index(left) + 1) : start;
        for (const part of pieces) {
            const {n, parent, first, last} = part;
            const out = parent ? parent.copy : fragment;
            if (part.shell) part.copy = out.appendChild(n.cloneNode(false));
            else if (first !== undefined) {
                if (out) {
                    const data = n.data.slice(first, last);
                    out.appendChild(n instanceof Text ? owner(n).createTextNode(data) : owner(n).createComment(data));
                }
                if (!copying) n.deleteData(first, last - first);
            } else if (out) out.appendChild(copying ? n.cloneNode(true) : n);
            else n.remove();
        }
        if (!copying) update(state(range), collapse, collapse);
        return fragment;
    }
    function wouldCycle(child, parent) {
        // Check the shadow host chain before insertion can split a text node.
        for (let n = parent; n; n = n.parentNode ?? shadowData.get(n)?.host)
            if (n === child) return true;
        return false;
    }
    function insert(range, n) {
        positionHandle(n);
        const {start, end} = state(range), startNode = start.node;
        const parent = startNode instanceof Text ? startNode.parentNode : startNode;
        if (!parent || !(parent instanceof Element || parent instanceof DocumentFragment) ||
            n === startNode || n instanceof Document || n instanceof DocumentType || shadowData.has(n) ||
            wouldCycle(n, parent)) fail("HierarchyRequestError");
        let before = startNode instanceof Text ? startNode.splitText(start.offset) :
            parent.childNodes[start.offset] ?? null;
        if (n === before) before = before.nextSibling;
        parent.insertBefore(n, before);
        if (same(start, end)) {
            const at = before ? index(before) : length(parent);
            const data = state(range);
            update(data, data.start, point(parent, at));
        }
    }
    // A page can create and discard ranges while only reading. Sweep weak
    // handles at geometric intervals even if no mutation ever calls adjust.
    let sweepAt = 128;
    function track(data) {
        if (live.size >= sweepAt) {
            for (const ref of live) if (!ref.deref()) live.delete(ref);
            sweepAt = Math.max(128, live.size * 2);
        }
        live.add(new WeakRef(data));
    }
    class Range extends AbstractRange {
        constructor() {
            const start = point(document, 0);
            super(internal, start, start);
            track(state(this));
        }
        get commonAncestorContainer() {
            const {start, end} = state(this);
            return common(start, end).ancestor;
        }
        setStart(n, i) {
            if (arguments.length < 2) throw new TypeError("Expected a node and offset");
            setEdge(this, boundary(n, i), false);
        }
        setEnd(n, i) {
            if (arguments.length < 2) throw new TypeError("Expected a node and offset");
            setEdge(this, boundary(n, i), true);
        }
        setStartBefore(n) { setEdge(this, around(n, false), false); }
        setStartAfter(n) { setEdge(this, around(n, true), false); }
        setEndBefore(n) { setEdge(this, around(n, false), true); }
        setEndAfter(n) { setEdge(this, around(n, true), true); }
        collapse(toStart = false) {
            const data = state(this);
            const p = toStart ? data.start : data.end;
            update(data, p, p);
        }
        selectNode(n) {
            const p = around(n, false);
            update(state(this), p, point(p.node, p.offset + 1));
        }
        selectNodeContents(n) {
            const start = boundary(n, 0);
            update(state(this), start, point(n, length(n)));
        }
        compareBoundaryPoints(how, other) {
            how = how >>> 0;
            if (!(other instanceof Range)) throw new TypeError("Expected a Range");
            if (how > 3) fail("NotSupportedError");
            const left = state(this), right = state(other);
            const order = compare(how === 0 || how === 3 ? left.start : left.end,
                how < 2 ? right.start : right.end);
            if (order === null) fail("WrongDocumentError");
            return order;
        }
        isPointInRange(n, i) {
            if (arguments.length < 2) throw new TypeError("Expected a node and offset");
            positionHandle(n);
            if (n.getRootNode() !== state(this).start.node.getRootNode()) return false;
            return this.comparePoint(n, i) === 0;
        }
        comparePoint(n, i) {
            if (arguments.length < 2) throw new TypeError("Expected a node and offset");
            positionHandle(n);
            const {start, end} = state(this);
            if (n.getRootNode() !== start.node.getRootNode()) fail("WrongDocumentError");
            const p = boundary(n, i);
            return compare(p, start) < 0 ? -1 : compare(p, end) > 0 ? 1 : 0;
        }
        intersectsNode(n) {
            positionHandle(n);
            const {start, end} = state(this);
            if (n.getRootNode() !== start.node.getRootNode()) return false;
            if (!n.parentNode) return true;
            return compare(around(n, false), end) < 0 && compare(around(n, true), start) > 0;
        }
        cloneRange() {
            const {start, end} = state(this);
            return create(start, end);
        }
        cloneContents() { return contents(this, "clone"); }
        extractContents() { return contents(this, "extract"); }
        deleteContents() { contents(this, "delete"); }
        insertNode(n) { insert(this, n); }
        surroundContents(wrapper) {
            positionHandle(wrapper);
            const {start, end} = state(this);
            const {ancestor} = common(start, end);
            for (const p of [start, end]) {
                for (let n = p.node; n !== ancestor; n = n.parentNode)
                    if (!(n instanceof Text)) fail("InvalidStateError");
            }
            if (wrapper instanceof Document || wrapper instanceof DocumentFragment || wrapper instanceof DocumentType)
                fail("InvalidNodeTypeError");
            if (!(wrapper instanceof Element) || wouldCycle(wrapper, ancestor)) fail("HierarchyRequestError");
            const fragment = this.extractContents();
            if (wrapper.hasChildNodes()) wrapper.replaceChildren();
            insert(this, wrapper);
            wrapper.appendChild(fragment);
            this.selectNode(wrapper);
        }
        createContextualFragment(markup) {
            if (!arguments.length) throw new TypeError("Expected markup");
            const source = `${markup}`;
            return node(invoke("contextFragment", positionHandle(state(this).start.node), source));
        }
        toString() { return contents(this, "text"); }
        detach() {}
    }
    defineConstants(Range, {START_TO_START:0, START_TO_END:1, END_TO_END:2, END_TO_START:3});

    // A document owns one selection. Keep its anchor/focus direction separate
    // from the two ordered endpoints of the live range supplied by addRange.
    function changed(view) {
        if (view.pending || !view.doc.defaultView) return;
        enqueue({delay:0}, () => {
            view.pending = false;
            if (view.doc.defaultView) view.doc.dispatchEvent(new Event("selectionchange"));
        });
        view.pending = true;
    }
    function assign(view, range, backward = false) {
        if (view.range === range && view.backward === backward) return;
        if (view.range) state(view.range).selected = null;
        view.range = range;
        view.backward = backward;
        if (range) state(range).selected = view;
        changed(view);
    }
    function endpoint(selection, focus) {
        const {range, backward} = views.get(selection);
        if (!range) return null;
        return focus === backward ? state(range).start : state(range).end;
    }
    function belongs(view, n) {
        positionHandle(n);
        return !!view.doc.defaultView && n.getRootNode() === view.doc;
    }
    class Selection {
        constructor(key, doc) {
            if (key !== internal) throw new TypeError("Illegal constructor");
            views.set(this, {doc, range:null, backward:false, pending:false});
        }
        get anchorNode() { return endpoint(this, false)?.node ?? null; }
        get anchorOffset() { return endpoint(this, false)?.offset ?? 0; }
        get focusNode() { return endpoint(this, true)?.node ?? null; }
        get focusOffset() { return endpoint(this, true)?.offset ?? 0; }
        get isCollapsed() { return views.get(this).range?.collapsed ?? true; }
        get rangeCount() { return views.get(this).range ? 1 : 0; }
        get type() { return !this.rangeCount ? "None" : this.isCollapsed ? "Caret" : "Range"; }
        get direction() {
            return this.isCollapsed ? "none" : views.get(this).backward ? "backward" : "forward";
        }
        getRangeAt(index) {
            if (!arguments.length) throw new TypeError("Expected an index");
            const {range} = views.get(this);
            if ((index >>> 0) || !range) fail("IndexSizeError");
            return range;
        }
        addRange(range) {
            if (!(range instanceof Range)) throw new TypeError("Expected a Range");
            const view = views.get(this);
            if (!view.range && belongs(view, state(range).start.node)) assign(view, range);
        }
        removeRange(range) {
            if (!(range instanceof Range)) throw new TypeError("Expected a Range");
            if (views.get(this).range !== range) fail("NotFoundError");
            this.removeAllRanges();
        }
        removeAllRanges() { assign(views.get(this), null); }
        empty() { this.removeAllRanges(); }
        collapse(n, i = 0) {
            if (n === null) return this.removeAllRanges();
            const view = views.get(this), p = boundary(n, i);
            if (belongs(view, n)) assign(view, create(p));
        }
        setPosition(n, i) { this.collapse(n, i); }
        collapseToStart() {
            const view = views.get(this);
            if (!view.range) fail("InvalidStateError");
            assign(view, create(state(view.range).start));
        }
        collapseToEnd() {
            const view = views.get(this);
            if (!view.range) fail("InvalidStateError");
            assign(view, create(state(view.range).end));
        }
        extend(n, i = 0) {
            const view = views.get(this);
            if (!belongs(view, n)) return;
            if (!view.range) fail("InvalidStateError");
            this.setBaseAndExtent(this.anchorNode, this.anchorOffset, n, i);
        }
        setBaseAndExtent(anchor, i, focus, j) {
            if (arguments.length < 4) throw new TypeError("Expected two nodes and offsets");
            const view = views.get(this), a = boundary(anchor, i), b = boundary(focus, j);
            if (!belongs(view, anchor) || !belongs(view, focus)) return;
            const backward = compare(a, b) > 0;
            assign(view, backward ? create(b, a) : create(a, b), backward);
        }
        selectAllChildren(n) {
            const view = views.get(this), a = boundary(n, 0);
            if (belongs(view, n)) assign(view, create(a, point(n, n.childNodes?.length ?? 0)));
        }
        deleteFromDocument() { views.get(this).range?.deleteContents(); }
        containsNode(n, allowPartial = false) {
            const view = views.get(this);
            if (!belongs(view, n) || !view.range) return false;
            const {start, end} = state(view.range);
            const a = point(n, 0), b = point(n, n instanceof DocumentType ? 0 : length(n));
            return allowPartial ? compare(start, b) <= 0 && compare(end, a) >= 0 :
                compare(start, a) <= 0 && compare(end, b) >= 0;
        }
        toString() { return views.get(this).range?.toString() ?? ""; }
    }
    function selection(doc) {
        if (!doc.defaultView) return null;
        if (!selections.has(doc)) selections.set(doc, new Selection(internal, doc));
        return selections.get(doc);
    }
    function discard(doc) {
        const old = selections.get(doc);
        if (old) {
            assign(views.get(old), null);
            selections.delete(doc);
        }
    }
    // Live ranges update in the same turn as a successful DOM write, before
    // custom reactions or event handlers can see the new tree. No synthetic
    // MutationObserver is needed. Weak references let discarded ranges
    // expire. A rejected host edit discards its entire plan.
    function adjust(transform) {
        const changes = [];
        for (const ref of live) {
            const data = ref.deref();
            if (!data) { live.delete(ref); continue; }
            const a = transform(data.start);
            const b = data.end === data.start ? a : transform(data.end);
            if (a !== data.start || b !== data.end) changes.push([data, a, b]);
        }
        if (changes.length) return () => {
            for (const [data, a, b] of changes) update(data, a, b);
        };
    }
    function plan(op, id, key, value, splice) {
        if (!live.size || op === "set" || op === "unset" || op === "setFieldValue") return;
        const target = nodes.get(id);
        if (!target) return;
        if (op === "setData") {
            if (!splice) return adjust(p => p.node === target && p.offset ? point(target, 0) : p);
            const {at, count, size, tail, parent, after} = splice;
            return adjust(p => {
                if (parent && p.node === parent && p.offset === after) return point(parent, after + 1);
                if (p.node !== target || p.offset <= at) return p;
                if (parent) return point(tail, p.offset - at);
                return point(target, p.offset <= at + count ? at : p.offset + size - count);
            });
        }
        if (op === "adjacent") {
            if (key === "beforeend") return;
            const parent = key === "afterbegin" ? target : target.parentNode;
            if (!parent) return;
            const children = parent.childNodes;
            const at = parent === target ? 0 : children.indexOf(target) + Number(key === "afterend");
            return () => {
                const count = length(parent) - children.length;
                if (count) adjust(p => p.node === parent && p.offset > at ?
                    point(parent, p.offset + count) : p)?.();
            };
        }
        if (op === "frameWrite") {
            if (value === "close") return;
            // Streaming appends preserve offsets. A reparse can replace the
            // retained prefix. Collapse any displaced points to its start.
            const inside = new Set();
            adjust(p => {
                if (p.node.getRootNode() === target) inside.add(p);
                return p;
            });
            const first = target.firstChild;
            return () => {
                const reset = first !== target.firstChild || value === "open" || value === "replace";
                adjust(p => inside.has(p) && (reset || p.node.getRootNode() !== target) ?
                    point(target, 0) : p)?.();
            };
        }
        if (op === "setText" || op === "setHtml") {
            const root = op === "setHtml" && target instanceof HTMLTemplateElement ? target.content : target;
            return adjust(p => root.contains(p.node) ? point(root, 0) : p);
        }
        const action = op === "editChildren" ? key : op;
        const incoming = action === "remove" ? [] :
            (op === "editChildren" ? parse(value) : [Number(key)]).map(index => nodes.get(index));
        const anchor = action === "before" || action === "replaceChild" ? nodes.get(Number(value)) : null;
        const moved = new Set();
        for (const child of incoming) {
            if (child instanceof DocumentFragment) {
                for (const member of child.childNodes) moved.add(member);
            } else if (child) moved.add(child);
        }
        // Compute removals in the old coordinate system, then shift points
        // strictly after the insertion. Moving a subtree also collapses any
        // points inside it to its original parent, even within one document.
        const removed = new Set(moved), parents = new Map(), positions = new Map();
        if (action === "remove") removed.add(target);
        if (action === "replaceChild") removed.add(anchor);
        if (action === "replace") for (const n of target.childNodes) removed.add(n);
        function at(n) {
            if (!positions.has(n)) {
                const parent = n.parentNode;
                if (parent) parent.childNodes.forEach((child, i) => positions.set(child, i));
            }
            return positions.get(n);
        }
        for (const n of removed) {
            const parent = n?.parentNode;
            if (!parent) continue;
            if (!parents.has(parent)) parents.set(parent, []);
            parents.get(parent).push(at(n));
        }
        if (!parents.size && !anchor && action !== "prepend") return;
        for (const offsets of parents.values()) offsets.sort((a, b) => a - b);
        function project(parent, offset) {
            const list = parents.get(parent);
            if (!list || !offset) return offset;
            let lo = 0, hi = list.length;
            while (lo < hi) {
                const mid = (lo + hi) >>> 1;
                if (list[mid] < offset) lo = mid + 1;
                else hi = mid;
            }
            return offset - lo;
        }
        const insertion = anchor ? project(target, at(anchor)) : action === "prepend" ? 0 : Infinity;
        return adjust(p => {
            let {node:n, offset} = p;
            if (parents.size) {
                for (let parent = n; parent; parent = parent.parentNode) {
                    if (removed.has(parent) && parent.parentNode) {
                        n = parent.parentNode;
                        offset = at(parent);
                    }
                }
                offset = project(n, offset);
            }
            if (n === target && offset > insertion) offset += moved.size;
            return p.node === n && p.offset === offset ? p : point(n, offset);
        });
    }
    return {Range, StaticRange, AbstractRange, Selection, selection, plan, discard,
        create:doc => create(point(doc, 0))};
}
