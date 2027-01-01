// Private to a document. Streams and consumers never receive a stored
// byte view. Only the checked worker loader can snapshot script bytes.
({host, origin, stream, decode, inputBytes, bufferLength, typedFields, Headers, refusal, DOMException}) => {
    const Bytes = Uint8Array, isView = ArrayBuffer.isView;
    const blobs = new WeakMap(), urls = new Map();
    const set = Function.prototype.call.bind(Bytes.prototype.set);
    const lookupURL = Map.prototype.get.bind(urls);
    const registerURL = Map.prototype.set.bind(urls);
    const removeURL = Map.prototype.delete.bind(urls);
    const limit = 8 * 1024 * 1024;
    function quota() {
        return refusal(new DOMException("Blob limit exceeded", "QuotaExceededError"));
    }
    function data(blob) {
        const record = blobs.get(blob);
        if (!record) throw new TypeError("expected Blob");
        return record;
    }
    function encode(text) {
        if (text.length > limit) throw quota();
        // QuickJS string conversion expects valid scalar values.
        return new Bytes(host.encodeBody(text.replace(/[\uD800-\uDFFF]/gu, "\uFFFD")));
    }
    function view(bytes, start, size) {
        return new Bytes(typedFields.buffer.call(bytes), typedFields.offset.call(bytes) + start, size);
    }
    function copy(bytes) {
        const out = new Bytes(typedFields.size.call(bytes));
        set(out, bytes);
        return out;
    }
    function source(value) {
        if (blobs.has(value)) return blobs.get(value);
        if (!isView(value)) {
            try { bufferLength.call(value); }
            catch { return null; }
        }
        const bytes = inputBytes(value);
        if (typedFields.size.call(bytes) > limit) throw quota();
        return {bytes:copy(bytes), type:""};
    }
    function typeOf(type) {
        if (type === undefined) return "";
        type = `${type}`;
        return /[^\x20-\x7e]/.test(type) ? "" : type.toLowerCase();
    }
    function register(target, bytes, type) {
        blobs.set(target, {bytes, type});
        return target;
    }
    function wrap(bytes, type) {
        return register(Object.create(Blob.prototype), bytes, typeOf(type));
    }
    function position(offset, size) {
        // Web IDL [Clamp] rounds to the nearest integer, ties to even.
        const value = +offset || 0;
        const below = Math.floor(value);
        const n = value - below === 0.5 && below % 2 === 0 ? below : Math.round(value);
        return n < 0 ? Math.max(size + n, 0) : Math.min(n, size);
    }

    class Blob {
        constructor(parts = [], options = {}) {
            if (parts === null || (typeof parts !== "object" && typeof parts !== "function"))
                throw new TypeError("expected a sequence of blob parts");
            // Snapshot views as the iterable yields them. Never retain a
            // caller-owned buffer, even when the next part mutates it.
            const chunks = [];
            let size = 0;
            for (const part of parts) {
                if (chunks.length >= 4096) throw quota();
                const input = source(part);
                const chunk = input ? input.bytes : `${part}`;
                size += chunk.length;
                if (size > limit) throw quota();
                chunks.push(chunk);
            }
            if (options != null && typeof options !== "object" && typeof options !== "function")
                throw new TypeError("expected Blob options");
            const endings = options?.endings;
            const mode = endings === undefined ? "transparent" : `${endings}`;
            if (mode !== "transparent" && mode !== "native") throw new TypeError("invalid endings");
            const type = typeOf(options?.type);
            size = 0;
            for (let i = 0; i < chunks.length; i++) {
                if (typeof chunks[i] === "string") {
                    const text = mode === "native" ? chunks[i].replace(/\r\n?|\n/g, host.nativeLineEnding) : chunks[i];
                    chunks[i] = encode(text);
                }
                size += chunks[i].length;
                if (size > limit) throw quota();
            }
            if (chunks.length === 1) {
                register(this, chunks[0], type);
                return;
            }
            const bytes = new Bytes(size);
            let offset = 0;
            for (const chunk of chunks) {
                set(bytes, chunk, offset);
                offset += chunk.length;
            }
            register(this, bytes, type);
        }
        get [Symbol.toStringTag]() { return "Blob"; }
        get size() { return data(this).bytes.length; }
        get type() { return data(this).type; }
        slice(start = 0, end = undefined, contentType = "") {
            const {bytes} = data(this), size = bytes.length;
            const a = position(start, size), b = end === undefined ? size : position(end, size);
            return wrap(view(bytes, a, Math.max(0, b - a)), contentType);
        }
        async bytes() { return copy(data(this).bytes); }
        async arrayBuffer() { return typedFields.buffer.call(copy(data(this).bytes)); }
        async text() { return decode(data(this).bytes); }
        stream() { return stream(data(this).bytes); }
    }

    function create(blob) {
        const item = data(blob);
        if (urls.size >= 128) throw quota();
        const url = "blob:" + origin + "/" + host.blobId();
        registerURL(url, item);
        return url;
    }
    function revoke(url) {
        // Unknown and previously revoked URLs are harmless.
        removeURL(url);
    }
    function stageWorker(id, url) {
        const item = lookupURL(url);
        return host.stageWorker(id, url, item?.type ?? "", item?.bytes ?? null);
    }
    function invalid() { return refusal(new TypeError("object URL unavailable")); }
    function lookup(url, method, fields) {
        const item = lookupURL(url);
        if (method !== "GET" || !host.blobAllowed || !item) throw invalid();
        const range = fields == null ? null : new Headers(fields).get("range");
        const headers = [["content-type", item.type]];
        let {bytes} = item, status = 200;
        if (range !== null) {
            const match = /^bytes[ \t]*=[ \t]*(\d*)[ \t]*-[ \t]*(\d*)$/i.exec(range);
            if (!match || (!match[1] && !match[2])) throw invalid();
            const size = bytes.length;
            const start = match[1] ? Number(match[1]) : Math.max(0, size - Number(match[2]));
            const last = match[1] && match[2] ? Math.min(Number(match[2]), size - 1) : size - 1;
            if (start > last) throw invalid();
            bytes = view(bytes, start, last - start + 1);
            headers.push(["content-range", "bytes " + start + "-" + last + "/" + size]);
            status = 206;
        }
        headers.push(["content-length", String(bytes.length)]);
        return {bytes, status, headers};
    }
    return {Blob, wrap, source, encode, copy, view, create, revoke, lookup, stageWorker};
}
