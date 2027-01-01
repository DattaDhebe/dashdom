({HTMLElement, Element, document, node, invoke, nodeId}, {WeakMap, Symbol}) => {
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
    return {HTMLOptionElement, HTMLSelectElement, Option};
}
