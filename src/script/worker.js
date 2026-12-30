// Private bootstrap for an isolated classic worker. The caller drains
// promise jobs before collecting the serialized replies from each turn.
(name, locationJSON) => {
    "use strict";
    const scope = globalThis, {parse, stringify} = JSON;
    const listeners = new Set();
    let messages = [], closed = false, sent = 0, received = 0;
    function fail(name) {
        const error = new Error(name);
        error.name = name;
        throw error;
    }
    const copyMessage = makeCopyRecord(fail);
    function postMessage(value, options) {
        if (closed) return;
        if (!arguments.length) throw new TypeError("expected a message");
        const payload = stringify(copyMessage(value, options));
        if (closed) return;
        if (sent >= 32) fail("QuotaExceededError");
        ++sent;
        messages.push(payload);
    }
    function close() { closed = true; }
    function captures(options) {
        return typeof options === "boolean" ? options : !!options?.capture;
    }
    function addEventListener(type, fn, options) {
        if (type !== "message" || fn == null) return;
        const capture = captures(options);
        for (const entry of listeners)
            if (entry.fn === fn && entry.capture === capture) return;
        listeners.add({fn, capture, once:!!options?.once});
    }
    function removeEventListener(type, fn, options) {
        if (type !== "message") return;
        const capture = captures(options);
        for (const entry of listeners)
            if (entry.fn === fn && entry.capture === capture) listeners.delete(entry);
    }
    class MessageEvent {
        constructor(type, init = {}) {
            this.type = String(type);
            this.data = init.data ?? null;
            this.origin = this.lastEventId = "";
            this.source = this.target = this.currentTarget = null;
            this.ports = Object.freeze([]);
        }
        get [Symbol.toStringTag]() { return "MessageEvent"; }
    }
    Object.defineProperties(scope, {
        self:{value:scope, enumerable:true},
        name:{value:name, enumerable:true},
        location:{value:Object.freeze(parse(locationJSON)), enumerable:true}
    });
    Object.assign(scope, {onmessage:null, postMessage, close, addEventListener, removeEventListener, MessageEvent});
    return function(input) {
        if (!arguments.length) {
            const result = stringify({messages, closed});
            messages = [];
            return result;
        }
        if (closed) return;
        if (++received > 32 || input.length > 16384) fail("QuotaExceededError");
        const event = new MessageEvent("message", {data:parse(input)});
        event.target = event.currentTarget = scope;
        const snapshot = [...listeners];
        try {
            const handler = scope.onmessage;
            if (typeof handler === "function") handler.call(scope, event);
            for (const entry of snapshot) {
                if (!listeners.has(entry)) continue;
                if (entry.once) listeners.delete(entry);
                if (typeof entry.fn === "function") entry.fn.call(scope, event);
                else entry.fn.handleEvent(event);
            }
        } finally {
            event.currentTarget = null;
        }
    };
}
