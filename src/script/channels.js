// Page-local channels. No script, event target or byte view crosses a realm.
({EventTarget, DOMException, enqueue, cancelTask, refusal, message, blobType,
  typedName, typedFields, dataFields, bufferLength, detachBuffer}) => {
    const ports = new WeakMap(), token = {};
    const maxQueue = 128;
    let runnable = [], task = null;
    function invalid() { throw new DOMException("Value cannot be cloned", "DataCloneError"); }
    function quota() { throw refusal(new DOMException("Message limit exceeded", "QuotaExceededError")); }
    function record(port) {
        const state = ports.get(port);
        if (!state) throw new TypeError("expected MessagePort");
        return state;
    }
    function endpoint() { return {peer:null, owner:null, started:false, inbox:[]}; }

    // Use a single page task source for enabled ports. Dispatch exactly one
    // message per turn so promises settle before the next queued message.
    function wake() {
        if (task === null && runnable.length) {
            task = enqueue({delay:0, cancellable:true}, () => {
                task = null;
                const target = runnable.shift();
                const {data, transferred} = target.inbox.shift();
                try { target.owner.dispatchEvent(message(data, transferred)); }
                finally { wake(); }
            });
        }
    }
    function pause(target) {
        if (!target.started) return;
        target.started = false;
        runnable = runnable.filter(item => item !== target);
        if (!runnable.length && task !== null) {
            cancelTask(task);
            task = null;
        }
    }
    function enable(target) {
        if (!target || target.started) return;
        if (runnable.length + target.inbox.length > maxQueue) quota();
        target.started = true;
        for (let i = 0; i < target.inbox.length; ++i) runnable.push(target);
        wake();
    }
    function checkRoom(target) {
        if (target && (target.inbox.length >= maxQueue ||
                (target.started && runnable.length >= maxQueue))) quota();
    }
    function deliver(target, payload) {
        target.inbox.push(payload);
        if (target.started) {
            runnable.push(target);
            wake();
        }
    }

    // Clone the graph at send time, including repeated references and the
    // shared backing buffer of multiple views. Do not invoke object getters
    // or JSON hooks while copying. Apply transfers only after all checks.
    const views = {Int8Array, Uint8Array, Uint8ClampedArray, Int16Array, Uint16Array,
        Int32Array, Uint32Array, Float32Array, Float64Array, BigInt64Array, BigUint64Array};
    function snapshot(value, transfer, sender, target) {
        if (!Array.isArray(transfer)) throw new TypeError("expected a transfer list");
        if (transfer.length > 16) quota();
        const copies = new Map(), moved = [], transferred = [], buffers = [];
        let count = 0, units = 0, bytes = 0;
        function charge(size) {
            units += size;
            if (units > 16384) quota();
        }
        function buffer(input) {
            let size;
            try { size = bufferLength.call(input); }
            catch { invalid(); }
            if ((bytes += size) > 65536) quota();
            let view;
            try { view = new Uint8Array(input, 0, size); }
            catch { invalid(); }
            const data = new Uint8Array(size);
            data.set(view);
            const result = typedFields.buffer.call(data);
            copies.set(input, result);
            return result;
        }
        for (let i = 0; i < transfer.length; ++i) {
            if (i >= 16) quota();
            const item = transfer[i];
            if (copies.has(item) || item === sender) invalid();
            if (ports.has(item)) {
                const state = record(item);
                if (!state.endpoint) invalid();
                const next = new MessagePort(token, null);
                moved.push({state, next, previous:state.endpoint});
                transferred.push(next);
                copies.set(item, next);
            } else {
                buffer(item);
                buffers.push(item);
            }
        }
        function visit(item, depth) {
            if (++count > 512 || depth > 16) quota();
            if (typeof item === "symbol" || typeof item === "function") invalid();
            if (typeof item === "string") charge(item.length);
            if (item === null || typeof item !== "object") return item;
            if (copies.has(item)) return copies.get(item);
            if (ports.has(item)) invalid();
            let out;
            const Blob = blobType();
            if (item instanceof ArrayBuffer) return buffer(item);
            if (ArrayBuffer.isView(item)) {
                const name = typedName.call(item);
                const fields = name === undefined ? dataFields : typedFields;
                const storage = visit(fields.buffer.call(item), depth + 1);
                const offset = fields.offset.call(item), size = fields.size.call(item);
                const type = name === undefined ? DataView : views[name];
                if (!type) invalid();
                out = new type(storage, offset, name === undefined ? size : size / type.BYTES_PER_ELEMENT);
            } else if (item instanceof Date) {
                out = new Date(Date.prototype.getTime.call(item));
            } else if (item instanceof RegExp) {
                charge(item.source.length);
                out = new RegExp(item.source, item.flags);
            } else if (Blob && item instanceof Blob) {
                out = Blob.prototype.slice.call(item, 0, item.size, item.type);
            } else if (item instanceof Map) {
                out = new Map();
                copies.set(item, out);
                for (const [key, entry] of Map.prototype.entries.call(item))
                    out.set(visit(key, depth + 1), visit(entry, depth + 1));
            } else if (item instanceof Set) {
                out = new Set();
                copies.set(item, out);
                for (const entry of Set.prototype.values.call(item)) out.add(visit(entry, depth + 1));
            } else {
                if (Array.isArray(item)) {
                    if (item.length > 512) quota();
                    out = new Array(item.length);
                } else {
                    const prototype = Object.getPrototypeOf(item);
                    if (prototype !== Object.prototype && prototype !== null) invalid();
                    out = {};
                }
                copies.set(item, out);
                const keys = Object.keys(item);
                if (keys.length + count > 512) quota();
                for (const key of keys) {
                    charge(key.length);
                    const field = Object.getOwnPropertyDescriptor(item, key);
                    if (!field || !Object.hasOwn(field, "value")) invalid();
                    Object.defineProperty(out, key, {value:visit(field.value, depth + 1),
                        writable:true, enumerable:true, configurable:true});
                }
            }
            copies.set(item, out);
            return out;
        }
        const data = visit(value, 0);
        // A transfer list can execute page code during conversion.
        for (const {state, previous} of moved) if (state.endpoint !== previous) invalid();
        for (const input of buffers) {
            try { new Uint8Array(input, 0, 0); } catch { invalid(); }
        }
        checkRoom(target);
        for (const input of buffers) detachBuffer(input, 0);
        for (const {state, next, previous} of moved) {
            pause(previous);
            state.endpoint = null;
            previous.owner = next;
            record(next).endpoint = previous;
        }
        return {data, transferred};
    }
    function structuredClone(value, options) {
        if (!arguments.length) throw new TypeError("expected a value");
        return snapshot(value, options?.transfer ?? [], null, null).data;
    }
    class MessagePort extends EventTarget {
        constructor(key, target) {
            super();
            if (key !== token) throw new TypeError("Illegal constructor");
            ports.set(this, {endpoint:target, handler:null, listener:null});
            if (target) target.owner = this;
        }
        get [Symbol.toStringTag]() { return "MessagePort"; }
        get onmessage() { return record(this).handler; }
        set onmessage(value) {
            const state = record(this);
            state.handler = typeof value === "function" ? value : null;
            // Preserve registration order relative to addEventListener.
            if (state.handler && !state.listener) {
                state.listener = event => state.handler.call(this, event);
                super.addEventListener("message", state.listener);
            } else if (!state.handler && state.listener) {
                super.removeEventListener("message", state.listener);
                state.listener = null;
            }
            enable(state.endpoint);
        }
        get onmessageerror() { return record(this).error ?? null; }
        set onmessageerror(value) { record(this).error = typeof value === "function" ? value : null; }
        start() { enable(record(this).endpoint); }
        close() {
            const state = record(this), target = state.endpoint;
            if (!target) return;
            pause(target);
            target.inbox.length = 0;
            if (target.peer) target.peer.peer = null;
            target.peer = target.owner = state.endpoint = null;
        }
        postMessage(value, options) {
            const state = record(this);
            if (!arguments.length) throw new TypeError("expected a message");
            const transfer = Array.isArray(options) ? options : options?.transfer ?? [];
            const target = state.endpoint?.peer, recipient = target?.owner;
            const payload = snapshot(value, transfer, this, target);
            if (target && state.endpoint?.peer === target && target.owner === recipient)
                deliver(target, payload);
        }
    }
    class MessageChannel {
        constructor() {
            const a = endpoint(), b = endpoint();
            a.peer = b;
            b.peer = a;
            Object.defineProperties(this, {
                port1:{value:new MessagePort(token, a), enumerable:true},
                port2:{value:new MessagePort(token, b), enumerable:true}
            });
        }
        get [Symbol.toStringTag]() { return "MessageChannel"; }
    }
    return {MessageChannel, MessagePort, structuredClone, isPort:port => ports.has(port)};
}
