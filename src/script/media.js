// A fixed, non-rendering desktop environment. No query reads the host display.
(Event, EventTarget) => {
    "use strict";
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

    // The first entry is the active value. A recognized but inactive value
    // differs from an unknown feature, including inside a negated condition.
    let choices;
    function discrete(name, expected) {
        choices ??= new Map([
            ["orientation", ["landscape", "portrait"]],
            ["prefers-color-scheme", ["light", "dark"]],
            ["prefers-reduced-motion", ["no-preference", "reduce"]],
            ["prefers-contrast", ["no-preference", "less", "more", "custom"]],
            ["forced-colors", ["none", "active"]],
            ["hover", ["hover", "none"]], ["any-hover", ["hover", "none"]],
            ["pointer", ["fine", "coarse", "none"]], ["any-pointer", ["fine", "coarse", "none"]],
            ["display-mode", ["browser", "standalone", "fullscreen", "minimal-ui", "picture-in-picture"]],
            ["scripting", ["enabled", "initial-only", "none"]],
            ["color-gamut", ["srgb", "p3", "rec2020"]]
        ]);
        const values = choices.get(name);
        if (!values) return null;
        if (expected === undefined) return !["none", "no-preference"].includes(values[0]);
        return values.includes(expected) ? values[0] === expected : null;
    }
    function metric(name) {
        switch (name) {
            case "width": case "device-width": return width;
            case "height": case "device-height": return height;
            case "aspect-ratio": case "device-aspect-ratio": return width / height;
            case "resolution": return 1;
            case "color": return 8;
            case "monochrome": case "color-index": return 0;
            default: return null;
        }
    }
    function quantity(name, value) {
        if (name.endsWith("aspect-ratio")) {
            const ratio = /^(\d+(?:\.\d+)?)(?:\s*\/\s*(\d+(?:\.\d+)?))?$/.exec(value);
            return ratio ? Number(ratio[1]) / Number(ratio[2] ?? 1) : NaN;
        }
        const part = /^([+-]?(?:\d*\.)?\d+)([a-z]*)$/.exec(value);
        if (!part) return NaN;
        const n = Number(part[1]), unit = part[2];
        if (name === "resolution") {
            if (unit === "dpi") return n / 96;
            if (unit === "dpcm") return n * 2.54 / 96;
            return unit === "dppx" || unit === "x" ? n : NaN;
        }
        if (name.endsWith("width") || name.endsWith("height")) {
            if (unit === "em" || unit === "rem") return n * 16;
            if (unit === "in") return n * 96;
            return unit === "px" || (!unit && n === 0) ? n : NaN;
        }
        return !unit && Number.isInteger(n) ? n : NaN;
    }
    function compare(left, op, right) {
        if (!Number.isFinite(left) || !Number.isFinite(right)) return null;
        switch (op) {
            case "<": return left < right;
            case "<=": return left <= right;
            case ">": return left > right;
            case ">=": return left >= right;
            case "=": return left === right;
            default: return null;
        }
    }
    function feature(text) {
        const simple = /^(?:(min|max)-)?([a-z][\w-]*)(?:: (.+))?$/.exec(text);
        if (simple) {
            const [, prefix, name, value] = simple;
            const actual = metric(name);
            if (actual === null) return prefix ? null : discrete(name, value);
            if (value === undefined) return prefix ? null : actual !== 0;
            return compare(actual, prefix === "min" ? ">=" : prefix === "max" ? "<=" : "=",
                quantity(name, value));
        }
        const parts = text.split(/ (<=|>=|=|<|>) /);
        const [a, op, b, second, c] = parts;
        if (parts.length === 3) {
            if (metric(a) !== null) return compare(metric(a), op, quantity(a, b));
            if (metric(b) !== null) return compare(quantity(b, a), op, metric(b));
        }
        if (parts.length === 5 && metric(b) !== null && op[0] !== "=" && op[0] === second[0]) {
            const left = compare(quantity(b, a), op, metric(b));
            const right = compare(metric(b), second, quantity(b, c));
            return left === null || right === null ? null : left && right;
        }
        return null;
    }

    const invalid = {media:"not all", matches:false};
    const negate = value => value === null ? null : !value;
    function combine(a, op, b) {
        // Unknown propagates unless the other side already decides the result.
        const decisive = op === "or";
        if (a === decisive || b === decisive) return decisive;
        return a === null || b === null ? null : !decisive;
    }
    function query(text) {
        let media = text.trim().replace(/\s+/g, " ").replace(/\s*:\s*/g, ": ")
            .replace(/\s*(<=|>=|=|<|>|\/)\s*/g, " $1 ").replace(/\( /g, "(").replace(/ \)/g, ")");
        if (!media) return invalid;
        // Split at the outermost operators. A condition can use AND or OR,
        // with parentheses required when switching operators.
        function condition(source, allowOr) {
            const negative = source.startsWith("not ");
            let pos = negative ? 4 : 0, op, result;
            while (true) {
                if (source[pos++] !== "(") return undefined;
                const start = pos;
                let depth = 1;
                while (pos < source.length && depth) {
                    const ch = source[pos++];
                    if (ch === "(") ++depth;
                    if (ch === ")") --depth;
                }
                if (depth || pos === start + 1) return undefined;
                const inside = source.slice(start, pos - 1);
                const value = inside.startsWith("(") || inside.startsWith("not ")
                    ? condition(inside, true) : feature(inside);
                if (value === undefined) return undefined;
                result = op ? combine(result, op, value) : value;
                if (pos === source.length) return negative ? negate(result) : result;
                const next = source.startsWith(" and ", pos) ? "and" :
                    allowOr && source.startsWith(" or ", pos) ? "or" : null;
                if (negative || !next || (op && next !== op)) return undefined;
                op = next;
                pos += op.length + 2;
            }
        }
        let value;
        if (media.startsWith("(") || media.startsWith("not (")) {
            value = condition(media, true);
        } else {
            const type = /^(?:(not|only) )?([a-z][\w-]*)(?: and (.+))?$/.exec(media);
            if (!type || ["and", "or", "not", "only", "layer"].includes(type[2])) return invalid;
            value = type[2] === "screen" || type[2] === "all";
            if (type[3]) {
                const more = condition(type[3], false);
                if (more === undefined) return invalid;
                value = combine(value, "and", more);
                if (!type[1] && type[2] === "all") media = type[3];
            }
            if (type[1] === "not") value = negate(value);
        }
        return value === undefined ? invalid : {media, matches:value === true};
    }
    function parse(input) {
        if (input.length > 4096) return invalid;
        const source = input.replace(/\/\*.*?\*\//gs, " ").trim().toLowerCase();
        if (!source) return {media:"", matches:true};
        const list = [];
        let depth = 0, start = 0;
        for (let i = 0; i < source.length; ++i) {
            if (source[i] === "(" && ++depth > 16) return invalid;
            if (source[i] === ")" && depth > 0) --depth;
            if (source[i] === "," && !depth) {
                list.push(query(source.slice(start, i)));
                start = i + 1;
            }
        }
        list.push(query(source.slice(start) + ")".repeat(depth)));
        return {media:list.map(item => item.media).join(", "), matches:list.some(item => item.matches)};
    }

    const lists = new WeakMap();
    class MediaQueryList extends EventTarget {
        constructor(token, data) {
            if (token !== lists) throw new TypeError("Illegal constructor");
            super();
            lists.set(this, data);
            this.onchange = null;
        }
        get media() { return lists.get(this).media; }
        get matches() { return lists.get(this).matches; }
        addListener(listener) { this.addEventListener("change", listener); }
        removeListener(listener) { this.removeEventListener("change", listener); }
    }
    class MediaQueryListEvent extends Event {
        constructor(type, init = {}) {
            super(type, init ?? {});
            Object.defineProperties(this, {
                media:{value:String(init?.media ?? ""), enumerable:true},
                matches:{value:!!init?.matches, enumerable:true}
            });
        }
    }
    function matchMedia(input) {
        if (arguments.length === 0) throw new TypeError("Expected a media query");
        return new MediaQueryList(lists, parse(String(input)));
    }
    Object.assign(globalThis, {matchMedia, MediaQueryList, MediaQueryListEvent});
}
