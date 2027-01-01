// Fetch and its local response and object URL types share one store per page.
({host, origin, invoke, refusal, observing, rejectObservation, enqueue, cancelTask, resolved,
    signalState, DOMException, isFormData, URLSearchParams, codecOptions, Utf8Bytes, utf8Encode,
    inputBytes, bufferLength, typedFields}, builtins) => {
    const {WeakMap, Symbol, parse, stringify, define} = builtins;
    // Keep the existing string path for UTF-8 transport replies. Byte
    // views for binary replies and Blob slices never escape by reference.
    const headerLists = makeHeaders(refusal, builtins);
    const responses = new WeakMap(), streams = new WeakMap(), readers = new WeakMap();
    function decodeBody(body) {
        if (typeof body === "string")
            return body.startsWith("\uFEFF") ? body.slice(1) : body;
        try { return host.decodeBody(body); }
        catch (error) { throw refusal(error); }
    }
    function bodyState(body, signal = null) {
        return {body, signal, used:false, offset:0, reader:null, error:undefined};
    }
    function makeStream(state) {
        const stream = Object.create(ReadableStream.prototype);
        streams.set(stream, state);
        return stream;
    }
    const blobs = makeBlobs({host, origin, stream:bytes => makeStream(bodyState(bytes)),
        decode:decodeBody, inputBytes, bufferLength, typedFields, Headers:headerLists.Headers, refusal, DOMException}, builtins);
    function initResponse(target, meta, body, signal = null) {
        // A null stream means a response without a body. A consumed body
        // still exposes its original stream, even after releasing the text.
        // Stream data never references its own WeakMap key.
        const data = bodyState(body, signal);
        responses.set(target, {meta, data, stream:body === null ? null : undefined});
        return target;
    }
    function nullBody(status) {
        return status === 101 || status === 103 || status === 204 || status === 205 || status === 304;
    }
    function finishBody(state, error) {
        const reader = state.reader;
        if (reader && reader !== true && reader.reject) {
            state.signal?.algorithms.delete(reader.reject);
            if (error === undefined) reader.resolve();
            else reader.reject(error);
            reader.resolve = reader.reject = null;
        }
        state.body = state.signal = null;
        state.error = error;
    }
    function checkBody(state) {
        if (state.error !== undefined) throw state.error;
        if (state.signal?.reason !== undefined) {
            finishBody(state, state.signal.reason);
            throw state.error;
        }
    }
    function cancelBody(state) {
        state.used = true;
        checkBody(state);
        finishBody(state);
    }
    function activeReader(reader) {
        const {owner} = readers.get(reader);
        if (!owner) throw new TypeError("reader lock released");
        return owner;
    }
    class ReadableStream {
        constructor() { throw new TypeError("only buffered Response streams are available"); }
        get [Symbol.toStringTag]() { return "ReadableStream"; }
        get locked() { return streams.get(this).reader !== null; }
        values(options = undefined) {
            const preventCancel = !!codecOptions(options).preventCancel;
            // Acquire the lock immediately, even if return() runs before
            // the first next(). Serialize overlapping requests to the reader.
            let reader = new ReadableStreamDefaultReader(this);
            let tail = resolved;
            function enqueuePull(close, value) {
                const request = tail.then(async () => {
                    if (!reader) return {value, done:true};
                    if (close) {
                        try {
                            if (!preventCancel) await reader.cancel(value);
                        } finally {
                            reader.releaseLock();
                            reader = null;
                        }
                        return {value, done:true};
                    }
                    let result;
                    try { result = await reader.read(); }
                    finally {
                        if (!result || result.done) {
                            reader.releaseLock();
                            reader = null;
                        }
                    }
                    return result;
                });
                // A failed pull releases the lock. Later pulls still finish.
                tail = request.then(() => {}, () => {});
                return request;
            }
            return {
                next() { return enqueuePull(false, undefined); },
                return(value) { return enqueuePull(true, value); },
                [Symbol.asyncIterator]() { return this; },
                get [Symbol.toStringTag]() { return "ReadableStreamAsyncIterator"; }
            };
        }
        getReader(options) {
            if (options != null && typeof options !== "object" && typeof options !== "function")
                throw new TypeError("expected reader options");
            if (options?.mode !== undefined) throw new TypeError("only default readers are available");
            return new ReadableStreamDefaultReader(this);
        }
        async cancel() {
            const state = streams.get(this);
            if (state.reader) throw new TypeError("stream is locked");
            cancelBody(state);
        }
    }
    define(ReadableStream.prototype, Symbol.asyncIterator,
        {value:ReadableStream.prototype.values, writable:true, configurable:true});
    class ReadableStreamDefaultReader {
        constructor(stream) {
            const owner = streams.get(stream);
            if (!owner || owner.reader) throw new TypeError("expected an unlocked Response stream");
            const reader = {owner, closed:null, resolve:null, reject:null};
            readers.set(this, reader);
            owner.reader = reader;
        }
        get [Symbol.toStringTag]() { return "ReadableStreamDefaultReader"; }
        get closed() {
            const reader = readers.get(this);
            if (!reader.closed) {
                reader.closed = new Promise((resolve, reject) => {
                    const {owner} = reader;
                    if (!owner) throw new TypeError("reader lock released");
                    if (owner.error !== undefined) throw owner.error;
                    if (owner.signal?.reason !== undefined) throw owner.signal.reason;
                    if (owner.body === null) return resolve();
                    reader.resolve = resolve;
                    reader.reject = reject;
                    owner.signal?.algorithms.add(reject);
                });
                // Lock release may reject this promise without a page handler.
                reader.closed.catch(() => {});
            }
            return reader.closed;
        }
        async read() {
            const state = activeReader(this);
            state.used = true;
            // Serial promise jobs advance one shared cursor. Releasing the
            // reader before a pending pull settles must leave the bytes intact.
            await resolved;
            activeReader(this);
            checkBody(state);
            const {body, offset} = state;
            if (body === null || offset === body.length) {
                finishBody(state);
                return {value:undefined, done:true};
            }
            // Encode at most 4096 code units per pull (12 KiB UTF-8). Keep
            // a trailing high surrogate with the next slice's low surrogate.
            let end = Math.min(offset + 4096, body.length);
            let value;
            try {
                if (typeof body === "string") {
                    const last = body.charCodeAt(end - 1);
                    if (end < body.length && last >= 0xd800 && last <= 0xdbff) end--;
                    value = utf8Encode(body.slice(offset, end));
                } else {
                    value = blobs.copy(blobs.view(body, offset, end - offset));
                }
            } catch (error) { finishBody(state, error); throw error; }
            state.offset = end;
            if (end === body.length) finishBody(state);
            return {value, done:false};
        }
        async cancel() { cancelBody(activeReader(this)); }
        releaseLock() {
            const reader = readers.get(this), state = reader.owner;
            if (!state) return;
            if (reader.reject) {
                state.signal?.algorithms.delete(reader.reject);
                reader.reject(new TypeError("reader lock released"));
                reader.resolve = reader.reject = null;
            }
            if (state.body === null || state.signal?.reason !== undefined) reader.closed = null;
            state.reader = reader.owner = null;
        }
    }
    function unread(target) {
        const state = responses.get(target);
        if (state.data.used || state.data.reader) throw new TypeError("response body locked or already used");
        return state;
    }
    function readResponse(target) {
        const {data:state, stream} = unread(target);
        if (stream === null) return "";
        // Whole-body consumers take an internal, permanent reader lock.
        state.used = true;
        state.reader = true;
        checkBody(state);
        const {body} = state;
        finishBody(state);
        return body;
    }
    function responseBytes(target) {
        const body = readResponse(target);
        return typeof body === "string" ? blobs.encode(body) : blobs.copy(body);
    }
    function localResponse(target, body, init, type) {
        if (init != null && typeof init !== "object" && typeof init !== "function")
            throw new TypeError("expected response options");
        const value = init?.status;
        const status = value === undefined ? 200 : (+value & 0xffff);
        if (status < 200 || status > 599) throw new RangeError("invalid response status");
        const reason = init?.statusText;
        const statusText = reason === undefined ? "" : headerLists.bytes(reason);
        if (/[\x00-\x08\x0a-\x1f\x7f]/.test(statusText)) throw new TypeError("invalid status text");
        if (body !== null) {
            if (nullBody(status)) throw new TypeError("status cannot have a body");
            const binary = typeof body === "object" && blobs.source(body);
            if (binary) {
                type = binary.type;
                body = binary.bytes;
            } else {
                if (body instanceof URLSearchParams) type = "application/x-www-form-urlencoded;charset=UTF-8";
                else if (isFormData(body) || body instanceof ReadableStream)
                    throw new TypeError("unsupported response body");
                else if (!type) type = "text/plain;charset=UTF-8";
                body = `${body}`.replace(/[\uD800-\uDFFF]/gu, "\uFFFD");
            }
        }
        const headers = headerLists.local(init?.headers, type);
        return initResponse(target, {status, statusText, headers, type:"default", url:"", redirected:false}, body);
    }
    class Response {
        constructor(body = null, init = {}) {
            localResponse(this, body, init);
        }
        static json(value, init) {
            const body = stringify(value);
            if (body === undefined) throw new TypeError("expected a JSON value");
            return localResponse(Object.create(Response.prototype), body, init, "application/json");
        }
        get [Symbol.toStringTag]() { return "Response"; }
        get url() { return responses.get(this).meta.url; }
        get redirected() { return responses.get(this).meta.redirected; }
        get type() { return responses.get(this).meta.type; }
        get headers() { return responses.get(this).meta.headers; }
        get status() { return responses.get(this).meta.status; }
        get statusText() { return responses.get(this).meta.statusText; }
        get ok() {
            const {status} = responses.get(this).meta;
            return status >= 200 && status < 300;
        }
        get body() {
            const state = responses.get(this);
            if (state.stream === undefined) state.stream = makeStream(state.data);
            return state.stream;
        }
        get bodyUsed() { return responses.get(this).data.used; }
        clone() {
            const state = unread(this);
            if (state.stream) {
                // The original exposed stream is now locked by the split.
                // Both response objects pull from independent fresh cursors.
                streams.set(state.stream, {reader:true});
                state.stream = undefined;
            }
            const {meta, data} = state;
            return initResponse(Object.create(Response.prototype),
                {...meta, headers:headerLists.clone(meta.headers)}, data.body, data.signal);
        }
        async text() { return decodeBody(readResponse(this)); }
        async json() { return parse(decodeBody(readResponse(this))); }
        async bytes() { return responseBytes(this); }
        async arrayBuffer() { return typedFields.buffer.call(responseBytes(this)); }
        async blob() {
            const body = readResponse(this);
            const type = responses.get(this).meta.headers.get("content-type") ?? "";
            return blobs.wrap(typeof body === "string" ? blobs.encode(body) : body, type);
        }
    }
    function requestResource(url, options, xhr) {
        const promise = new Promise((resolve, reject) => {
            const method = String(options.method || "GET").toUpperCase();
            const responseType = xhr ? options.responseType : "";
            const binary = responseType === "blob" || responseType === "arraybuffer";
            const client = xhr ? (binary ? "xhrBytes" : "xhr") : "fetch";
            if (observing && (method !== "GET" || options.body != null))
                throw new TypeError("expected an anonymous GET");
            if (!["GET","POST"].includes(method)) throw new TypeError("unsupported method");
            if (isFormData(options.body)) throw new TypeError("multipart forms unavailable");
            if (options.body instanceof blobs.Blob || options.body instanceof ArrayBuffer || ArrayBuffer.isView(options.body))
                throw new TypeError("binary uploads unavailable");
            const encoding = options.body instanceof URLSearchParams ? "application/x-www-form-urlencoded" : "";
            // Only Content-Type passes to the existing restricted POST transport.
            const fields = options.headers;
            const contentType = fields instanceof headerLists.Headers ? fields.get("content-type") :
                fields?.["Content-Type"] || fields?.["content-type"];
            const request = {url:invoke("resolveURL", -1, url), post:method === "POST", body:String(options.body ?? ""),
                content_type:String(contentType || encoding)};
            const signal = signalState(options.signal);
            if (signal?.reason !== undefined) return reject(signal.reason);
            let id;
            const cancel = reason => {
                if (observing) rejectObservation();
                cancelTask(id);
                reject(reason);
            };
            if (request.url.startsWith("blob:")) {
                if (!xhr && options.body != null) throw new TypeError("unexpected object URL request body");
                const url = request.url.split("#", 1)[0];
                const local = blobs.lookup(url, method, fields);
                // Capture the entry when the request starts. A subsequent
                // revoke affects future requests but leaves this read intact.
                const meta = {url, status:local.status, statusText:"OK", type:"basic", redirected:false,
                    headers:headerLists.received(local.headers)};
                id = enqueue({delay:0, cancellable:!!signal}, () => {
                    signal?.algorithms.delete(cancel);
                    try {
                        resolve(xhr ? {meta, body:binary ? local.bytes : decodeBody(local.bytes), responseType} :
                            initResponse(Object.create(Response.prototype), meta, local.bytes, signal));
                    } catch (error) { reject(error); }
                });
                signal?.algorithms.add(cancel);
                return;
            }
            id = enqueue({request, client, cancellable:!!signal}, (result, bytes) => {
                signal?.algorithms.delete(cancel);
                if (result.error) return reject(refusal(new TypeError(result.error)));
                const {url, status, body, info} = result;
                const meta = {url:url.split("#", 1)[0], status, type:"basic", redirected:info.redirected,
                    statusText:info.statusText, headers:headerLists.received(info.headers)};
                const content = bytes == null ? body : new Utf8Bytes(bytes);
                if (xhr) return resolve({meta, body:content, responseType});
                resolve(initResponse(Object.create(Response.prototype), meta, nullBody(status) ? null : content, signal));
            });
            signal?.algorithms.add(cancel);
        });
        if (observing) promise.catch(rejectObservation);
        return promise;
    }
    return {requestResource, Headers:headerLists.Headers, headerBytes:headerLists.bytes,
        Response, Blob:blobs.Blob, blobs, ReadableStream, ReadableStreamDefaultReader};
}
