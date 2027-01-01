// Gregorian formatting in a page realm. The only host inputs are baked
// locale records and the IANA offset at a specific millisecond instant.
(intl, invoke, resolve, language) => {
    "use strict";
    const records = new WeakMap(), patterns = new Map();
    const canonical = intl.getCanonicalLocales, parse = JSON.parse, define = Object.defineProperty;
    const Clock = Date, now = Clock.now, getTime = Function.prototype.call.bind(Clock.prototype.getTime);
    const widths = ["narrow","short","long"], digits = ["numeric","2-digit"];
    const styles = ["full","long","medium","short"], cycles = ["h11","h12","h23","h24"];
    const zeros = {latn:48, arab:1632, arabext:1776, deva:2406, beng:2534, thai:3664,
        gujr:2790, guru:2662, tamldec:3046, telu:3174, knda:3302, mlym:3430};
    const invalid = key => { throw new RangeError("invalid or unsupported " + key); };
    function option(input, key, choices) {
        const value = input[key];
        if (value === undefined) return;
        const text = String(value);
        if (typeof value === "symbol") throw new TypeError("expected a string");
        if (!choices.includes(text)) invalid(key);
        return text;
    }
    function keyword(input, key) {
        const value = input[key];
        if (value === undefined) return;
        if (typeof value === "symbol") throw new TypeError("expected a string");
        const text = String(value).toLowerCase();
        if (!/^[a-z0-9]{3,8}(?:-[a-z0-9]{3,8})*$/.test(text)) invalid(key);
        return text;
    }
    function options(value) {
        if (value === null) throw new TypeError("expected options");
        const result = Object(value);
        option(result, "localeMatcher", ["lookup","best fit"]);
        return result;
    }
    function lookup(tag) {
        const info = resolve(1, tag), lang = info.language;
        const region = info.region || (lang === "zh" && info.script === "Hant" ? "TW" : "");
        for (const name of region ? [lang + "-" + region, lang] : [lang]) {
            let data = patterns.get(name);
            if (!data) {
                const raw = invoke("datePattern", 0, name);
                if (!raw) continue;
                patterns.set(name, data = parse(raw));
            }
            return {name, info, data};
        }
    }
    function choose(list) {
        for (const name of list) {
            const match = lookup(name);
            if (match) return match;
        }
        let fallback;
        try { fallback = lookup(language); } catch {}
        return fallback || lookup("en-US");
    }
    function namedZone(key, instant = "") {
        if (key.length > 128) invalid("time zone");
        try { return invoke("timeZone", 0, key, instant); }
        catch { invalid(instant === "" ? "time zone" : "time value"); }
    }
    const pad = n => String(n).padStart(2, "0");
    function zone(value) {
        if (value === undefined || value === "UTC") return {id:"UTC", offset:0};
        if (typeof value === "symbol") throw new TypeError("expected a time zone");
        const text = String(value);
        const match = /^([+-])([01]\d|2[0-3])(?::?([0-5]\d))?$/.exec(text);
        if (!match) {
            const id = namedZone(text);
            return {id, offset:id === "UTC" ? 0 : undefined};
        }
        const minutes = match[2] * 60 + Number(match[3] || 0);
        const sign = match[1] === "-" && minutes ? -1 : 1;
        return {id:(sign === -1 ? "-" : "+") + match[2] + ":" + (match[3] || "00"),
            offset:sign * minutes * 60};
    }
    function initialize(locales, settings, required = "any", defaults = "date") {
        const list = canonical(locales), input = options(settings), {name, info, data} = choose(list);
        const calendar = keyword(input, "calendar"), nu = keyword(input, "numberingSystem");
        if ((calendar || info.ca || "gregory") !== "gregory") invalid("calendar");
        const numberSystem = nu || info.nu || data.digits;
        if (!Object.hasOwn(zeros, numberSystem)) invalid("numbering system");
        const hour12 = input.hour12, requested = option(input, "hourCycle", cycles);
        const preferred = cycles.includes(info.hc) ? info.hc : data.cycle;
        const cycle = hour12 === undefined ? requested || preferred :
            hour12 ? (data.cycle === "h11" || name.startsWith("ja") ? "h11" : "h12") : "h23";
        const tz = zone(input.timeZone);
        const fields = Object.create(null);
        for (const key of ["weekday","era","year","month","day","dayPeriod","hour","minute","second"]) {
            const valid = key === "month" ? digits.concat(widths) :
                ["weekday","era","dayPeriod"].includes(key) ? widths : digits;
            const value = option(input, key, valid);
            if (value) fields[key] = value;
        }
        const fraction = input.fractionalSecondDigits;
        if (fraction !== undefined) {
            const n = +fraction;
            if (!(n >= 1 && n <= 3)) invalid("fractionalSecondDigits");
            fields.fractionalSecondDigits = Math.floor(n);
            if (fields.minute && !fields.second) fields.second = "numeric";
        }
        const label = option(input, "timeZoneName", ["short","long","shortOffset","longOffset"]);
        if (label) fields.timeZoneName = label;
        option(input, "formatMatcher", ["basic","best fit"]);
        const dateStyle = option(input, "dateStyle", styles), timeStyle = option(input, "timeStyle", styles);
        if (dateStyle || timeStyle) {
            if (Object.keys(fields).length || (required === "date" && timeStyle) ||
                (required === "time" && dateStyle)) throw new TypeError("incompatible date and time options");
        } else {
            if (fields.dayPeriod) invalid("flexible day period");
            const date = fields.weekday || fields.year || fields.month || fields.day;
            const time = fields.hour || fields.minute || fields.second || fields.fractionalSecondDigits;
            if (!(required !== "time" && date || required !== "date" && time)) {
                if (defaults !== "time") fields.year = fields.month = fields.day = "numeric";
                if (defaults !== "date") fields.hour = fields.minute = fields.second = "numeric";
            }
        }
        const extension = [];
        if (info.ca === "gregory") extension.push("ca-gregory");
        if (info.hc === cycle) extension.push("hc-" + cycle);
        if (info.nu === numberSystem) extension.push("nu-" + numberSystem);
        const locale = name + (extension.length ? "-u-" + extension.join("-") : "");
        const resolved = {locale, calendar:"gregory", numberingSystem:numberSystem, timeZone:tz.id};
        const half = cycle === "h11" || cycle === "h12";
        if (timeStyle || fields.hour) Object.assign(resolved, {hourCycle:cycle, hour12:half});
        if (dateStyle) resolved.dateStyle = dateStyle;
        if (timeStyle) resolved.timeStyle = timeStyle;
        const monthKey = !fields.month ? "" : digits.includes(fields.month) ? "n" :
            fields.month === "long" ? "l" : "s";
        let dateKey = (fields.year ? "y" : "") + monthKey +
            (fields.day ? "d" : "") + (fields.weekday ? "w" : "");
        if (dateKey && fields.era) dateKey += "e";
        if (fields.weekday === "long" && data.dates[dateKey.replace("w", "W")])
            dateKey = dateKey.replace("w", "W");
        const timeKey = (fields.hour ? "h" : "") + (fields.minute ? "m" : "") + (fields.second ? "s" : "");
        // The generated records share the same three-bit width mask for
        // date and clock fields. Some locales use a distinct pattern.
        function select(patterns, key, keys, codes) {
            let mask = 0, padded = patterns[key];
            for (let i = 0; i < keys.length; i++) {
                if (fields[keys[i]] !== "2-digit") continue;
                mask |= 1 << i;
                padded = padded.replace("~" + codes[i], "~" + codes[i].toUpperCase());
            }
            return patterns[key + mask] || padded;
        }
        let date = dateStyle ? data.dates[dateStyle] :
            dateKey ? select(data.dates, dateKey, ["year","month","day"], "ymd") : "";
        const clock = half ? "h12" : "h23";
        // A weekday or zone can change the order and padding of a clock.
        const combined = fields.hour && fields.minute ? label ? "z" : /^[wW]$/.test(dateKey) ? "w" : "" : "";
        if (combined === "w") date = "";
        let time = timeStyle ? data.times[clock + timeStyle] :
            timeKey ? select(data.times, clock + combined + timeKey, ["hour","minute","second"], "hir") : "";
        if (fields.fractionalSecondDigits) {
            if (!time) time = "~f";
            else if (fields.second) {
                const decimal = ["arab","arabext"].includes(numberSystem) ? "٫" : data.decimal;
                time = time.replace(/~[rR]/, "$&" + decimal + "~f");
            } else invalid("fractional seconds without seconds");
        }
        if (label && combined !== "z") time += (time ? " " : "") + "~z";
        const join = data.join[dateStyle || (/^[wW]$/.test(dateKey) ? "weekday" :
            fields.month === "long" ? "long" : "fields")];
        const pattern = date && time ? join.replace("~a", date).replace("~b", time) : date || time;
        if (!dateStyle && !timeStyle) {
            for (const [key, token] of [["year","y"],["month","m"],["day","d"],["hour","h"],["minute","i"],["second","r"]]) {
                if (pattern.includes("~" + token)) fields[key] = "numeric";
                if (pattern.includes("~" + token.toUpperCase())) fields[key] = "2-digit";
            }
        }
        return {tz, data, fields, cycle, numberSystem, pattern, resolved:Object.assign(resolved, fields)};
    }
    function zoneLabel(state, zone) {
        const style = state.fields.timeZoneName || (state.resolved.timeStyle === "full" ? "long" : "short");
        const names = state.data.names;
        if (!zone.offset && !style.endsWith("Offset")) {
            if (state.tz.id === "UTC") return style === "long" ? names.utcLong : names.utc;
            return style === "long" ? names.gmtLong : names.gmt;
        }
        if (style === "short" && /^en(?:-US|-CA)?(?:-u-|$)/.test(state.resolved.locale) &&
            /^(?:[ECMP][DS]T|AK[DS]T|HST)$/.test(zone.abbreviation)) return zone.abbreviation;
        const long = style.startsWith("long"), abs = Math.abs(zone.offset);
        const hours = Math.floor(abs / 3600), mins = Math.floor(abs / 60) % 60;
        const amount = (long ? pad(hours) : String(hours)) +
            (long || mins || abs % 60 ? names.offsetSeparator + pad(mins) : "") +
            (abs % 60 ? names.offsetSeparator + pad(abs % 60) : "");
        return (zone.offset < 0 ? names.behind : names.ahead).replace("~", amount);
    }
    function parts(state, value) {
        const instant = value === undefined ? now() : Math.trunc(+value);
        if (!(Math.abs(instant) <= 8640000000000000)) invalid("time value");
        const {tz, fields, data, numberSystem, pattern, cycle} = state;
        const current = tz.offset === undefined ? namedZone(tz.id, instant) : tz;
        const date = new Clock(instant + current.offset * 1000);
        if (!Number.isFinite(getTime(date))) invalid("local time");
        const names = data.names, month = date.getUTCMonth(), year = date.getUTCFullYear();
        const hour = date.getUTCHours(), output = [];
        const number = text => numberSystem === "latn" ? text :
            text.replace(/[0-9]/g, d => String.fromCharCode(zeros[numberSystem] + Number(d)));
        function emit(type, text) {
            const prev = output[output.length - 1];
            if (type === "literal" && prev && prev.type === type) prev.value += text;
            else output.push({type, value:text});
        }
        function numeric(type, n, token) {
            const two = token.toUpperCase() === token;
            emit(type, number(two ? pad(n % 100) : String(n)));
        }
        for (const token of pattern.split(/(~[a-zA-Z])/)) {
            if (!token) continue;
            const code = token[1];
            switch (token) {
                case "~y": case "~Y": numeric("year", year > 0 ? year : 1-year, code); break;
                case "~m": case "~M": numeric("month", month+1, code); break;
                case "~L": case "~S": case "~N": {
                    const width = fields.month || (code === "L" ? "long" : code === "N" ? "narrow" : "short");
                    const set = !fields.day && !state.resolved.dateStyle &&
                        (fields.year ? names.monthYear : names.standalone) || names.month;
                    emit("month", set[width][month]);
                    break;
                }
                case "~d": case "~D": numeric("day", date.getUTCDate(), code); break;
                case "~w": case "~W": {
                    const set = !fields.day && !fields.year && !fields.month && !state.resolved.dateStyle &&
                        names.weekdayAlone || names.weekday;
                    emit("weekday", set[fields.weekday || (code === "W" ? "long" : "short")][date.getUTCDay()]);
                    break;
                }
                case "~e": emit("era", names.era[fields.era || "short"][year > 0 ? 1 : 0]); break;
                case "~h": case "~H":
                    numeric("hour", cycle === "h11" ? hour % 12 : cycle === "h12" ? hour % 12 || 12 :
                        cycle === "h24" ? hour || 24 : hour, code);
                    break;
                case "~i": case "~I": numeric("minute", date.getUTCMinutes(), code); break;
                case "~r": case "~R": numeric("second", date.getUTCSeconds(), code); break;
                case "~f": emit("fractionalSecond", number(String(date.getUTCMilliseconds()).padStart(3, "0")
                    .slice(0, fields.fractionalSecondDigits))); break;
                case "~p": emit("dayPeriod", state.resolved.timeStyle && cycle === "h12" && names.stylePeriods ?
                    names.stylePeriods[hour] : names.period[hour < 12 ? 0 : 1]); break;
                case "~z": emit("timeZoneName", number(zoneLabel(state, current))); break;
                default: emit("literal", token);
            }
        }
        return output;
    }
    function format(state, value) {
        return parts(state, value).map(p => p.value).join("").replace(/\u202f/g, " ");
    }
    function record(receiver) {
        const state = records.get(receiver);
        if (!state) throw new TypeError("expected Intl.DateTimeFormat");
        return state;
    }
    function DateTimeFormat(locales = undefined, options = undefined) {
        const result = new.target ? this : Object.create(DateTimeFormat.prototype);
        records.set(result, initialize(locales, options));
        return result;
    }
    const method = (object, key, value) => define(object, key, {value, configurable:true, writable:true});
    const proto = DateTimeFormat.prototype;
    define(proto, Symbol.toStringTag, {value:"Intl.DateTimeFormat", configurable:true});
    define(proto, "format", {configurable:true, get() {
        const state = record(this);
        return state.bound ??= value => format(state, value);
    }});
    method(proto, "resolvedOptions", function resolvedOptions() { return {...record(this).resolved}; });
    method(proto, "formatToParts", function formatToParts(date) { return parts(record(this), date); });
    method(DateTimeFormat, "supportedLocalesOf", function supportedLocalesOf(locales, settings = undefined) {
        const list = canonical(locales);
        options(settings);
        return list.filter(tag => !!lookup(tag));
    });
    method(intl, "DateTimeFormat", DateTimeFormat);
    function local(receiver, locales, settings, required, defaults) {
        const value = getTime(receiver);
        if (Number.isNaN(value)) return "Invalid Date";
        return format(initialize(locales, settings, required, defaults), value);
    }
    method(Clock.prototype, "toLocaleDateString", function toLocaleDateString(locales = undefined, settings = undefined) {
        return local(this, locales, settings, "date", "date");
    });
    method(Clock.prototype, "toLocaleTimeString", function toLocaleTimeString(locales = undefined, settings = undefined) {
        return local(this, locales, settings, "time", "time");
    });
    method(Clock.prototype, "toLocaleString", function toLocaleString(locales = undefined, settings = undefined) {
        return local(this, locales, settings, "any", "all");
    });
}
