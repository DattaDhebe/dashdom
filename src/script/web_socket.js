// One text socket per page. Only the host opens connections and checks
// transport policy. Commands refer to the original cancellable task.
platform => {
    "use strict";
    const {observing, rejectObservation, EventTarget, MessageEvent, Event, DOMException,
           invoke, enqueue, cancelTask, tasks, pending, utf8Encode, URL} = platform;
    const CONNECTING = 0, OPEN = 1, CLOSING = 2, CLOSED = 3;
    const records = new WeakMap();
    const dispatch = Function.prototype.call.bind(EventTarget.prototype.dispatchEvent);
    const later = Promise.resolve();
    let active = null;

    function record(socket) {
        const state = records.get(socket);
        if (!state) throw new TypeError("expected WebSocket");
        return state;
    }
    function text(input) {
        if (typeof input === "symbol") throw new TypeError("expected text");
        return String(input).replace(/[\uD800-\uDFFF]/gu, "\uFFFD");
    }
    function endpoint(input) {
        let url;
        try {
            const absolute = invoke("resolveURL", -1, text(input));
            url = new URL(absolute.replace(/^http(s?):/, "ws$1:"));
        } catch {
            throw new DOMException("invalid socket URL", "SyntaxError");
        }
        if ((url.protocol !== "ws:" && url.protocol !== "wss:") ||
            url.href.includes("#") || url.username || url.password)
            throw new DOMException("invalid socket URL", "SyntaxError");
        return url;
    }
    class CloseEvent extends Event {
        constructor(type, init = {}) {
            super(type, init);
            Object.defineProperties(this, {
                code:{value:Number(init.code ?? 0) & 65535, enumerable:true},
                reason:{value:String(init.reason ?? ""), enumerable:true},
                wasClean:{value:!!init.wasClean, enumerable:true}
            });
        }
        get [Symbol.toStringTag]() { return "CloseEvent"; }
    }

    function finish(socket, state, result) {
        if (state.ready === CLOSED) return;
        const clean = result?.status === 101 && !result.error && state.ready !== CONNECTING;
        // An error or close handler may immediately open a replacement.
        state.ready = CLOSED;
        if (active === state) active = null;
        const event = new CloseEvent("close", {
            wasClean:clean, code:clean ? result.code : 1006, reason:clean ? result.reason : ""
        });
        try {
            if (!clean) dispatch(socket, new Event("error"));
        } finally {
            dispatch(socket, event);
        }
    }
    function deliver(socket, state, event) {
        if (active !== state) return;
        if (event.type === "task") {
            finish(socket, state, event);
        } else if (event.open === true && state.ready === CONNECTING) {
            state.ready = OPEN;
            dispatch(socket, new Event("open"));
        } else if (Number.isInteger(event.drained) && event.drained >= 0) {
            state.buffered = Math.max(0, state.buffered - event.drained);
        } else if (state.ready === OPEN) {
            const data = event.data;
            const size = typeof data === "string" && data.length <= 16384 ? utf8Encode(data).length : Infinity;
            if (size > 16384 || state.received >= 32 || state.inBytes + size > 65536) {
                cancelTask(state.id);
                finish(socket, state);
                return;
            }
            ++state.received;
            state.inBytes += size;
            dispatch(socket, new MessageEvent("message", {data, origin:state.origin}));
        }
    }
    function command(state, socketCommand) {
        // The page replaces its outbound array after each turn.
        const queue = tasks();
        if (queue.length >= 128 || pending.size >= 128)
            throw new DOMException("page task limit exceeded", "QuotaExceededError");
        queue.push({id:state.id, socketCommand});
    }

    class WebSocket extends EventTarget {
        constructor(url, protocols) {
            super();
            if (!arguments.length) throw new TypeError("expected socket URL");
            if (observing) {
                rejectObservation();
                throw new DOMException("socket unavailable during observation", "NotSupportedError");
            }
            const target = endpoint(url);
            if (protocols !== undefined && (!Array.isArray(protocols) || protocols.length))
                throw new DOMException("subprotocols unavailable", "NotSupportedError");
            const state = {
                url:target.href, origin:target.origin, ready:CONNECTING, binaryType:"blob",
                sent:0, received:0, outBytes:0, inBytes:0, buffered:0
            };
            this.onopen = this.onmessage = this.onerror = this.onclose = null;
            if (active !== null)
                throw new DOMException("one socket per page", "QuotaExceededError");
            records.set(this, state);
            state.id = enqueue({request:{url:state.url}, webSocket:true, cancellable:true},
                               event => deliver(this, state, event));
            active = state;
        }
        get [Symbol.toStringTag]() { return "WebSocket"; }
        get url() { return record(this).url; }
        get readyState() { return record(this).ready; }
        get bufferedAmount() { return record(this).buffered; }
        get protocol() { record(this); return ""; }
        get extensions() { record(this); return ""; }
        get binaryType() { return record(this).binaryType; }
        set binaryType(value) {
            const state = record(this);
            if (value === "arraybuffer" || value === "blob") state.binaryType = value;
        }
        send(data) {
            const state = record(this);
            if (!arguments.length) throw new TypeError("expected a message");
            if (state.ready === CONNECTING)
                throw new DOMException("socket is connecting", "InvalidStateError");
            if (typeof data !== "string")
                throw new DOMException("only text messages are available", "NotSupportedError");
            const value = text(data);
            const size = value.length <= 16384 ? utf8Encode(value).length : Infinity;
            if (size > 16384 || state.sent >= 32 || state.outBytes + size > 65536)
                throw new DOMException("socket message limit exceeded", "QuotaExceededError");
            // Sends after closing contribute to bufferedAmount without
            // scheduling more network activity.
            if (state.ready === OPEN) command(state, {text:value});
            ++state.sent;
            state.outBytes += size;
            state.buffered += size;
        }
        close(code = 1000, reason = "") {
            const state = record(this);
            code = Number(code);
            if (code !== 1000 && !(Number.isInteger(code) && code >= 3000 && code <= 4999))
                throw new DOMException("invalid close code", "InvalidAccessError");
            reason = text(reason);
            if (reason.length > 123 || utf8Encode(reason).length > 123)
                throw new DOMException("close reason too long", "SyntaxError");
            if (state.ready === CONNECTING) {
                // Remove the pending task before this turn is flushed so
                // even an immediate close prevents the initial upgrade GET.
                state.ready = CLOSING;
                active = null;
                cancelTask(state.id);
                later.then(() => finish(this, state));
            } else if (state.ready === OPEN) {
                command(state, {code, reason});
                state.ready = CLOSING;
            }
        }
    }
    for (const object of [WebSocket, WebSocket.prototype])
        for (const [key, value] of Object.entries({CONNECTING, OPEN, CLOSING, CLOSED}))
            Object.defineProperty(object, key, {value, enumerable:true});
    return {WebSocket, CloseEvent};
}
