// One bounded header list per object. Only the network layer decides
// which response fields are exposed to the realm.
refusal => {
    "use strict";
    const lists = new WeakMap();
    function state(owner) {
        const list = lists.get(owner);
        if (!list) throw new TypeError("expected Headers");
        return list;
    }
    function bytes(value) {
        const text = `${value}`;
        if (/[^\x00-\xff]/.test(text)) throw new TypeError("expected byte string");
        return text;
    }
    function fieldName(raw) {
        const name = bytes(raw);
        if (!/^[!#$%&'*+.^_`|~a-zA-Z0-9-]+$/.test(name))
            throw new TypeError("invalid header name");
        return name.toLowerCase();
    }
    function fieldValue(raw) {
        const value = bytes(raw).replace(/^[\t\n\r ]+|[\t\n\r ]+$/g, "");
        if (/[\0\n\r]/.test(value)) throw new TypeError("invalid header value");
        return value;
    }
    function mutable(list, name) {
        if (list.guard === "immutable") throw new TypeError("immutable response headers");
        return list.guard !== "response" || (name !== "set-cookie" && name !== "set-cookie2");
    }
    function write(list, name, value, append) {
        if (!mutable(list, name)) return;
        const old = list.fields.get(name);
        const replace = old && !append;
        const count = list.count + 1 - (replace ? old.values.length : 0);
        const added = name.length + value.length;
        const size = list.size + added - (replace ? old.size : 0);
        if (count > 128 || size > 16384)
            throw refusal(new RangeError("header list limit exceeded"));
        if (old && append) {
            old.values.push(value);
            old.size += added;
        } else {
            list.fields.set(name, {values:[value], size:added});
        }
        list.count = count;
        list.size = size;
        list.sorted = null;
    }
    function fill(list, init) {
        if (init === undefined) return;
        if (init === null || (typeof init !== "object" && typeof init !== "function"))
            throw new TypeError("expected header pairs or record");
        if (init[Symbol.iterator] != null) {
            for (const pair of init) {
                if (!pair || (typeof pair !== "object" && typeof pair !== "function"))
                    throw new TypeError("expected header pair");
                const [key, value] = takePair(pair);
                write(list, fieldName(key), fieldValue(value), true);
            }
        } else {
            for (const name of Object.keys(init)) write(list, fieldName(name), fieldValue(init[name]), true);
        }
    }
    function takePair(pair) {
        const items = [];
        for (const item of pair) {
            if (items.length === 2) throw new TypeError("expected header pair");
            items.push(item);
        }
        if (items.length !== 2) throw new TypeError("expected header pair");
        return items;
    }
    function get(list, name) {
        return list.fields.get(name)?.values.join(", ") ?? null;
    }
    function ordered(list) {
        if (!list.sorted) {
            const pairs = [];
            for (const key of [...list.fields.keys()].sort()) {
                if (key === "set-cookie") {
                    for (const value of list.fields.get(key).values) pairs.push([key, value]);
                } else pairs.push([key, get(list, key)]);
            }
            list.sorted = pairs;
        }
        return list.sorted;
    }
    // Mutations during iteration must be visible at the next position.
    function* iterate(list, column) {
        for (let i = 0; ; ++i) {
            const item = ordered(list)[i];
            if (!item) return;
            yield column === 2 ? [item[0], item[1]] : item[column];
        }
    }
    class Headers {
        constructor(init = undefined) {
            const list = {fields:new Map(), guard:"none", count:0, size:0, sorted:null};
            lists.set(this, list);
            fill(list, init);
        }
        get [Symbol.toStringTag]() { return "Headers"; }
        append(name, value) {
            if (arguments.length < 2) throw new TypeError("expected name and value");
            write(state(this), fieldName(name), fieldValue(value), true);
        }
        set(name, value) {
            if (arguments.length < 2) throw new TypeError("expected name and value");
            write(state(this), fieldName(name), fieldValue(value), false);
        }
        delete(name) {
            if (!arguments.length) throw new TypeError("expected name");
            const list = state(this), key = fieldName(name);
            if (!mutable(list, key)) return;
            const old = list.fields.get(key);
            if (!old) return;
            list.fields.delete(key);
            list.count -= old.values.length;
            list.size -= old.size;
            list.sorted = null;
        }
        get(name) {
            if (!arguments.length) throw new TypeError("expected name");
            return get(state(this), fieldName(name));
        }
        has(name) {
            if (!arguments.length) throw new TypeError("expected name");
            return state(this).fields.has(fieldName(name));
        }
        getSetCookie() {
            return state(this).fields.get("set-cookie")?.values.slice() ?? [];
        }
        entries() { return iterate(state(this), 2); }
        keys() { return iterate(state(this), 0); }
        values() { return iterate(state(this), 1); }
        forEach(fn, thisArg = undefined) {
            if (typeof fn !== "function") throw new TypeError("expected callback");
            for (const [name, value] of iterate(state(this), 2)) fn.call(thisArg, value, name, this);
        }
    }
    Object.defineProperty(Headers.prototype, Symbol.iterator,
        {value:Headers.prototype.entries, configurable:true, writable:true});

    function local(init, type) {
        const headers = new Headers(), list = state(headers);
        list.guard = "response";
        fill(list, init);
        if (type && !list.fields.has("content-type")) write(list, "content-type", type, false);
        return headers;
    }
    function received(pairs) {
        const headers = new Headers(pairs);
        state(headers).guard = "immutable";
        return headers;
    }
    function clone(headers) {
        const source = state(headers), copy = new Headers(), list = state(copy);
        list.guard = source.guard;
        for (const [name, field] of source.fields)
            list.fields.set(name, {values:field.values.slice(), size:field.size});
        list.count = source.count;
        list.size = source.size;
        return copy;
    }
    return {Headers, local, received, clone, bytes};
}
