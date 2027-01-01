// Share fetch's private Blob registry and transport, even when the page
// replaces a public constructor. Each host turn replaces the task queue.
({requests, invoke, observing, rejectObservation, pending, enqueue, cancelTask, tasks, nextId,
    cancellation, Event, EventTarget, MessageEvent, DOMException, defineConstants, copyRecord,
    utf8Encode, typedFields}, {WeakMap, Symbol, parse, stringify}) => {
    // One worker owns a cancellable host task until termination, failure or
    // a normal close. Message deliveries leave that task in the pending map.
    const workers = new WeakMap();
    let activeWorker = null;
    function workerRecord(worker) {
        const state = workers.get(worker);
        if (!state) throw new TypeError("expected Worker");
        return state;
    }
    class Worker extends EventTarget {
        constructor(url, options = {}) {
            super();
            if (!arguments.length) throw new TypeError("expected worker URL");
            if (observing) {
                rejectObservation();
                throw new DOMException("worker unavailable during observation", "NotSupportedError");
            }
            const {type = "classic", credentials = "same-origin"} = options ?? {};
            if (type !== "classic" || credentials !== "same-origin")
                throw new DOMException("expected a classic same-origin worker", "NotSupportedError");
            const name = String(options?.name ?? "");
            if (name.length > 256 || utf8Encode(name).length > 256)
                throw new DOMException("worker name too long", "QuotaExceededError");
            let resolved;
            try { resolved = invoke("resolveURL", -1, url); }
            catch { throw new DOMException("invalid worker URL", "SyntaxError"); }
            // A subclass setter can run page code, including new Worker().
            this.onmessage = this.onerror = null;
            // A refused object URL never occupies the executable worker
            // slot. Each constructor still gets its own cancellable error.
            if (resolved.startsWith("blob:") &&
                    !requests().blobs.stageWorker(activeWorker === null ? nextId() : 0, resolved)) {
                const state = {rejected:true};
                workers.set(this, state);
                state.id = enqueue({delay:0, cancellable:true}, () => {
                    state.rejected = false;
                    this.dispatchEvent(new Event("error", {cancelable:true}));
                });
                return;
            }
            if (activeWorker !== null)
                throw new DOMException("one worker per page", "QuotaExceededError");
            const state = {sent:0, received:0, rejected:false};
            workers.set(this, state);
            state.id = enqueue({request:{url:resolved}, worker:name, cancellable:true}, event => {
                if (state !== activeWorker) return;
                if (event.type === "workerMessage") {
                    if (++state.received <= 32 && typeof event.payload === "string" &&
                            event.payload.length <= 16384) {
                        const data = parse(event.payload);
                        this.dispatchEvent(new MessageEvent("message", {data}));
                        return;
                    }
                    cancelTask(state.id);
                }
                activeWorker = null;
                if (event.type !== "task" || event.error || event.status !== 200)
                    this.dispatchEvent(new Event("error", {cancelable:true}));
            });
            activeWorker = state;
        }
        get [Symbol.toStringTag]() { return "Worker"; }
        postMessage(value, options) {
            const state = workerRecord(this);
            if (state !== activeWorker) return;
            if (!arguments.length) throw new TypeError("expected a message");
            const payload = stringify(copyRecord(value, options));
            if (state !== activeWorker) return;
            if (state.sent >= 32 || tasks().length >= 128 || pending.size >= 128)
                throw new DOMException("worker message limit exceeded", "QuotaExceededError");
            ++state.sent;
            tasks().push({id:state.id, workerPost:payload});
        }
        terminate() {
            const state = workerRecord(this);
            if (state.rejected) {
                state.rejected = false;
                cancelTask(state.id);
            } else if (state === activeWorker) {
                activeWorker = null;
                cancelTask(state.id);
            }
        }
    }
    // A single stream can be active on a page. The transport waits for a
    // complete JS turn after each delivery, including close() in a microtask.
    const eventSources = new WeakMap();
    let activeSource = null;
    function streamRecord(source) {
        const state = eventSources.get(source);
        if (!state) throw new TypeError("expected EventSource");
        return state;
    }
    class EventSource extends EventTarget {
        constructor(url, init = {}) {
            super();
            if (!arguments.length) throw new TypeError("expected event stream URL");
            if (observing) rejectObservation();
            if (init?.withCredentials)
                throw new DOMException("credential mode unavailable", "NotSupportedError");
            let target;
            try { target = invoke("resolveURL", -1, url); }
            catch { throw new DOMException("invalid event stream URL", "SyntaxError"); }
            if (activeSource !== null)
                throw new DOMException("one event stream per page", "QuotaExceededError");
            const state = {url:target, ready:0};
            eventSources.set(this, state);
            this.onopen = this.onmessage = this.onerror = null;
            state.id = enqueue({request:{url:target}, eventSource:true, cancellable:true}, result => {
                if (state.ready === 2) return;
                if (result.type === "task") {
                    // EOF, deadline and failed requests all end this single
                    // attempt. Do not retry a GET in the background.
                    activeSource = null;
                    state.ready = 2;
                    this.dispatchEvent(new Event("error"));
                } else if (result.open === true) {
                    state.ready = 1;
                    this.dispatchEvent(new Event("open"));
                } else if (state.ready === 1) {
                    this.dispatchEvent(new MessageEvent(result.kind, result));
                }
            });
            activeSource = state.id;
        }
        get url() { return streamRecord(this).url; }
        get readyState() { return streamRecord(this).ready; }
        get withCredentials() { streamRecord(this); return false; }
        close() {
            const state = streamRecord(this);
            if (state.ready === 2) return;
            state.ready = 2;
            activeSource = null;
            cancelTask(state.id);
        }
    }
    defineConstants(EventSource, {CONNECTING:0, OPEN:1, CLOSED:2});
    // Reopening an XHR silently cancels its previous send. Its queued promise
    // handlers must not report a stale error or overwrite the new response.
    const xhrRequests = new WeakMap(), xhrResponses = new WeakMap(), xhrText = new WeakMap();
    function resetRequest(xhr) {
        const controller = xhrRequests.get(xhr);
        xhrRequests.delete(xhr);
        xhrResponses.delete(xhr);
        controller?.abort();
        xhr.status = 0;
        xhr.response = null;
        xhrText.set(xhr, "");
    }
    class XMLHttpRequest extends EventTarget {
        constructor() { super(); this.readyState = 0; this.responseType = ""; this.headers = {}; resetRequest(this); }
        open(method, url, async = true) {
            if (!async) throw new Error("synchronous XHR unavailable");
            const target = invoke("resolveURL", -1, url);
            resetRequest(this);
            this.method = method; this.url = target; this.headers = {}; this.readyState = 1;
            this.dispatchEvent(new Event("readystatechange"));
        }
        setRequestHeader(key, value) { this.headers[key] = value; }
        get responseText() {
            if (this.responseType && this.responseType !== "text")
                throw new DOMException("Response is not text", "InvalidStateError");
            return xhrText.get(this);
        }
        get responseURL() { return xhrResponses.get(this)?.url ?? ""; }
        get statusText() { return xhrResponses.get(this)?.statusText ?? ""; }
        getResponseHeader(name) {
            if (!arguments.length) throw new TypeError("expected header name");
            const key = requests().headerBytes(name);
            if (!/^[a-zA-Z-]+$/.test(key)) return null;
            return xhrResponses.get(this)?.headers.get(key) ?? null;
        }
        getAllResponseHeaders() {
            const headers = xhrResponses.get(this)?.headers;
            if (!headers) return "";
            let text = "";
            for (const [key, value] of headers) text += key + ": " + value + "\r\n";
            return text;
        }
        send(body) {
            if (this.readyState !== 1 || xhrRequests.has(this))
                throw new DOMException("Request is not ready to send.", "InvalidStateError");
            const {AbortController} = cancellation();
            const controller = new AbortController();
            xhrRequests.set(this, controller);
            const options = {method:this.method, headers:this.headers, body, signal:controller.signal,
                responseType:this.responseType};
            const {requestResource, blobs} = requests();
            requestResource(this.url, options, true).then(response => {
                if (xhrRequests.get(this) !== controller) return;
                xhrRequests.delete(this);
                const {body, responseType} = response;
                if (responseType === "blob" || responseType === "arraybuffer") {
                    try {
                        const bytes = typeof body === "string" ? blobs.encode(body) : body;
                        this.response = responseType === "blob" ?
                            blobs.wrap(bytes, response.meta.headers.get("content-type") ?? "") :
                            typedFields.buffer.call(blobs.copy(bytes));
                    } catch {
                        this.finish("error");
                        return;
                    }
                } else if (responseType === "json") {
                    try { this.response = parse(body); } catch { this.response = null; }
                } else {
                    xhrText.set(this, body);
                    this.response = body;
                }
                xhrResponses.set(this, response.meta);
                this.status = response.meta.status;
                this.finish("load");
            }, () => {
                if (xhrRequests.get(this) !== controller) return;
                xhrRequests.delete(this);
                this.finish("error");
            });
        }
        abort() {
            if (xhrRequests.has(this)) {
                resetRequest(this);
                this.finish("abort");
            }
            if (this.readyState === 4) {
                resetRequest(this);
                this.readyState = 0;
            }
        }
        finish(event) {
            this.readyState = 4;
            for (const name of ["readystatechange", event, "loadend"]) this.dispatchEvent(new Event(name));
        }
    }
    defineConstants(XMLHttpRequest, {UNSENT:0, OPENED:1, HEADERS_RECEIVED:2, LOADING:3, DONE:4});
    return {XMLHttpRequest, Worker, EventSource};
}
