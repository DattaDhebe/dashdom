// Keep locale records private to this realm. Only a tag and primitive
// override values cross into the bounded, data-only ICU4X operation.
(invoke, stringify, language, loadDateTime, deferred, expose) => {
    "use strict";
    const records = new WeakMap();
    const define = Object.defineProperty;
    const object = value => value !== null &&
        (typeof value === "object" || typeof value === "function");
    function record(value) {
        const data = records.get(value);
        if (!data) throw new TypeError("expected Intl.Locale");
        return data;
    }
    function identifier(value) {
        if (typeof value === "string") return value;
        if (!object(value)) throw new TypeError("expected locale identifier");
        const data = records.get(value);
        return data ? data.tag : `${value}`;
    }
    function resolve(mode, tag, overrides = "") {
        if (tag.length > 255) throw new RangeError("locale identifier too long");
        let data;
        try { data = invoke("locale", mode, tag, overrides); }
        catch { throw new RangeError("invalid locale identifier or option"); }
        return mode === 0 ? data : Object.setPrototypeOf(data, null);
    }
    function options(value) {
        const input = Object(value);
        const result = Object.create(null);
        const option = (name, key, pattern) => {
            const item = input[name];
            if (item === undefined) return;
            const text = `${item}`;
            if (text.length > 255 || !pattern.test(text)) throw new RangeError("invalid " + name);
            result[key] = text;
        };
        const type = /^[a-zA-Z0-9]{3,8}(?:-[a-zA-Z0-9]{3,8})*$/;
        option("language", "language", /^[a-zA-Z]{2,3}$/);
        option("script", "script", /^[a-zA-Z]{4}$/);
        option("region", "region", /^(?:[a-zA-Z]{2}|[0-9]{3})$/);
        option("calendar", "ca", type);
        option("collation", "co", type);
        option("hourCycle", "hc", /^h(?:11|12|23|24)$/);
        option("caseFirst", "kf", /^(?:upper|lower|false)$/);
        const numeric = input.numeric;
        if (numeric !== undefined) result.kn = numeric ? "true" : "false";
        option("numberingSystem", "nu", type);
        return stringify(result);
    }
    function expand(receiver, mode) {
        const data = resolve(mode, record(receiver).tag);
        const next = Object.create(Locale.prototype);
        records.set(next, data);
        return next;
    }
    class Locale {
        constructor(tag, settings = undefined) {
            const text = identifier(tag);
            if (settings === null) throw new TypeError("expected locale options");
            // Validate the input before invoking any getters on options.
            const parsed = resolve(1, text);
            records.set(this, settings === undefined ? parsed : resolve(1, parsed.tag, options(settings)));
        }
        get baseName() { return record(this).baseName; }
        get language() { return record(this).language; }
        get script() { return record(this).script ?? undefined; }
        get region() { return record(this).region ?? undefined; }
        get calendar() { return record(this).ca; }
        get caseFirst() { return record(this).kf; }
        get collation() { return record(this).co; }
        get hourCycle() { return record(this).hc; }
        get numberingSystem() { return record(this).nu; }
        get numeric() { return record(this).kn === ""; }
        maximize() { return expand(this, 2); }
        minimize() { return expand(this, 3); }
        toString() { return record(this).tag; }
    }
    const intl = {
        getCanonicalLocales(locales) {
            if (locales === undefined) return [];
            if (locales === null) throw new TypeError("expected locale list");
            const list = typeof locales === "string" || records.has(locales) ? [locales] : Object(locales);
            const length = Math.trunc(+list.length);
            if (length > 256) throw new RangeError("locale list too long");
            const unique = new Set();
            for (let i = 0; i < length; ++i) {
                if (i in list) unique.add(resolve(0, identifier(list[i])));
            }
            return [...unique];
        }
    };
    define(Locale.prototype, Symbol.toStringTag, {value:"Intl.Locale", configurable:true});
    define(intl, Symbol.toStringTag, {value:"Intl", configurable:true});
    define(intl, "getCanonicalLocales", {enumerable:false});
    define(intl, "Locale", {value:Locale, writable:true, configurable:true});
    const dates = deferred(loadDateTime, {
        invoke, resolve, language, canonical:intl.getCanonicalLocales, Clock:Date, now:Date.now,
        getTime:Function.prototype.call.bind(Date.prototype.getTime)
    });
    expose(intl, ["DateTimeFormat"], dates, false);
    // The date methods use the private formatter even if the public
    // constructor is replaced or removed before the first formatting call.
    const method = (key, value) => define(Date.prototype, key, {value, configurable:true, writable:true});
    method("toLocaleDateString", function toLocaleDateString(locales = undefined, settings = undefined) {
        return dates().local(this, locales, settings, "date", "date");
    });
    method("toLocaleTimeString", function toLocaleTimeString(locales = undefined, settings = undefined) {
        return dates().local(this, locales, settings, "time", "time");
    });
    method("toLocaleString", function toLocaleString(locales = undefined, settings = undefined) {
        return dates().local(this, locales, settings, "any", "all");
    });
    define(globalThis, "Intl", {value:intl, writable:true, configurable:true});
}
