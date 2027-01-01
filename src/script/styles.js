({Element, DOMException, invoke, nodeId, onActivePage, findSlot, shadowData}, {Symbol}) => {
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
    return {inlineStyle, getComputedStyle, CSS};
}
