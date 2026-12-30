// Installed privately alongside web.js. The host keeps committed snapshots
// for this browser session and origin. Transactions work on a copy.
platform => {
    "use strict";
    const {invoke, enqueue, Event, EventTarget, DOMException, turn} = platform;
    const {parse, stringify} = JSON;
    const secret = {}, slots = new WeakMap();
    const problem = name => new DOMException(name, name);
    function fail(name) { throw problem(name); }
    function unsupported() { fail("NotSupportedError"); }
    function init(target, token, data) {
        if (token !== secret) throw new TypeError("Illegal constructor");
        slots.set(target, data);
    }
    function label(value) {
        const text = String(value);
        if (text.length > 128) fail("QuotaExceededError");
        return text;
    }
    function names(items) {
        const list = [...items].sort();
        Object.defineProperties(list, {
            contains:{value:name => list.includes(String(name))},
            item:{value:index => list[index >>> 0] ?? null}
        });
        return Object.freeze(list);
    }
    function host(op, name, revision = 0, value = "") {
        try { return invoke(op, revision, stringify(name), value); }
        catch (error) { fail(error.message); }
    }
    function load(name) {
        const {revision, data} = host("idbLoad", name);
        return {revision, data:data === null ? {version:0, stores:[]} : parse(data)};
    }
    function keyOf(key) {
        if (typeof key === "string") {
            if (key.length > 256) fail("QuotaExceededError");
            return key;
        }
        if (!Number.isFinite(key)) fail("DataError");
        return key || 0;
    }
    function compare(a, b) {
        if (typeof a !== typeof b) return typeof a === "number" ? -1 : 1;
        return a < b ? -1 : a > b ? 1 : 0;
    }

    // Reject values outside the JSON subset before serialization, including
    // holes, cycles and aliases that a JSON round trip would silently change.
    function copyRecord(value) {
        const seen = new Set();
        let count = 0, size = 0;
        function check(item, depth) {
            if (++count > 512 || depth > 16) fail("QuotaExceededError");
            if (Object.is(item, -0)) fail("DataCloneError");
            if (typeof item === "string") size += item.length;
            else if (item !== null && typeof item !== "boolean" && !Number.isFinite(item)) {
                if (typeof item !== "object" || seen.has(item)) fail("DataCloneError");
                seen.add(item);
                const array = Array.isArray(item);
                if (!array && ![Object.prototype, null].includes(Object.getPrototypeOf(item)))
                    fail("DataCloneError");
                const fields = Object.keys(item);
                if (array && fields.length !== item.length) fail("DataCloneError");
                if (fields.length + count > 512) fail("QuotaExceededError");
                const copy = array ? [] : Object.create(null);
                for (const [i, field] of fields.entries()) {
                    if (array && field !== String(i)) fail("DataCloneError");
                    const desc = Object.getOwnPropertyDescriptor(item, field);
                    if (!("value" in desc)) fail("DataCloneError");
                    size += field.length;
                    if (size > 16384) fail("QuotaExceededError");
                    copy[field] = check(desc.value, depth + 1);
                }
                return copy;
            }
            if (size > 16384) fail("QuotaExceededError");
            return item;
        }
        const copy = check(value, 0);
        if (stringify(copy).length > 16384) fail("QuotaExceededError");
        return copy;
    }

    class IDBVersionChangeEvent extends Event {
        constructor(type, options = {}) {
            super(type, options);
            this.oldVersion = options.oldVersion ?? 0;
            this.newVersion = options.newVersion ?? null;
        }
    }
    class IDBRequest extends EventTarget {
        constructor(token, data) { super(); init(this, token, data); }
        get source() { return slots.get(this).source ?? null; }
        get transaction() { return slots.get(this).transaction ?? null; }
        get readyState() { return slots.get(this).done ? "done" : "pending"; }
        get result() {
            if (!slots.get(this).done) fail("InvalidStateError");
            return slots.get(this).result;
        }
        get error() {
            if (!slots.get(this).done) fail("InvalidStateError");
            return slots.get(this).error;
        }
    }
    class IDBOpenDBRequest extends IDBRequest {}
    const dispatch = EventTarget.prototype.dispatchEvent;
    function send(target, event) {
        try { return dispatch.call(target, event); }
        catch { return null; } // Uncaught request handler errors abort the transaction.
    }
    function settle(request, result, error = null, event = null) {
        Object.assign(slots.get(request), {done:true, result, error});
        return send(request, event ?? new Event(error ? "error" : "success", {cancelable:!!error}));
    }

    // One request event per ordinary host task. Blocked opens keep their
    // place for that name while transactions on existing connections drain.
    const queue = [], connections = new Set();
    let scheduled = false, pending = 0;
    function live(name) {
        return [...connections].filter(db => slots.get(db).name === name);
    }
    function ready() {
        const blocked = new Set();
        for (const job of queue) {
            if (job.name === undefined) return job;
            if (blocked.has(job.name)) continue;
            if (!job.blocked || !live(job.name).length) return job;
            blocked.add(job.name);
        }
    }
    function wake() {
        if (scheduled || !ready()) return;
        enqueue({delay:0}, () => {
            const job = ready();
            try {
                if (job && job.step()) queue.splice(queue.indexOf(job), 1);
            } finally {
                scheduled = false;
                wake();
            }
        });
        scheduled = true;
    }
    function schedule(job) {
        if (queue.length >= 64) fail("QuotaExceededError");
        queue.push(job);
        try { wake(); } catch (error) { queue.pop(); throw error; }
    }
    function release(db) {
        const state = slots.get(db);
        if (state.closing && !state.transactions) {
            connections.delete(db);
            wake();
        }
    }
    function writableSchema(db) {
        const state = slots.get(db);
        if (!state.upgrade) fail("InvalidStateError");
        active(state.upgrade);
        return state;
    }
    function schema(data) {
        return new Map(data.stores.map(({name, keyPath, autoIncrement}) =>
            [name, {keyPath, autoIncrement}]));
    }
    class IDBDatabase extends EventTarget {
        constructor(token, data) { super(); init(this, token, data); }
        get name() { return slots.get(this).name; }
        get version() { return slots.get(this).version; }
        get objectStoreNames() { return names(slots.get(this).schema.keys()); }
        close() {
            slots.get(this).closing = true;
            release(this);
        }
        createObjectStore(name, options = {}) {
            if (!arguments.length) throw new TypeError("expected store name");
            const keyPath = options?.keyPath ?? null, autoIncrement = !!options?.autoIncrement;
            name = label(name);
            if (keyPath !== null && (typeof keyPath !== "string" ||
                !/^[a-zA-Z_$][\w$]{0,127}$/.test(keyPath))) unsupported();
            const db = writableSchema(this);
            if (db.schema.has(name)) fail("ConstraintError");
            if (db.schema.size >= 16) fail("QuotaExceededError");
            const tx = slots.get(db.upgrade);
            tx.snapshot.data.stores.push({name, keyPath, autoIncrement, next:1, rows:[]});
            db.schema.set(name, {keyPath, autoIncrement});
            tx.names.add(name);
            return db.upgrade.objectStore(name);
        }
        deleteObjectStore(name) {
            name = label(name);
            const db = writableSchema(this), tx = slots.get(db.upgrade);
            if (!db.schema.has(name)) fail("NotFoundError");
            if (tx.ops.some(op => op.name === name)) unsupported();
            tx.snapshot.data.stores = tx.snapshot.data.stores.filter(store => store.name !== name);
            tx.names.delete(name);
            db.schema.delete(name);
            tx.handles.delete(name);
        }
        transaction(scope, mode = "readonly", options = undefined) {
            if (!arguments.length) throw new TypeError("expected store name");
            if (options !== undefined || !["readonly", "readwrite"].includes(mode)) unsupported();
            if (Array.isArray(scope) && scope.length > 16) fail("QuotaExceededError");
            const list = Array.isArray(scope) ? scope.map(label) : [label(scope)];
            const db = slots.get(this);
            if (db.closing || db.upgrade) fail("InvalidStateError");
            if (!list.length) fail("InvalidAccessError");
            if (list.some(name => !db.schema.has(name))) fail("NotFoundError");
            const tx = transaction(this, mode, list);
            schedule({step:() => advance(tx)});
            ++db.transactions;
            return tx;
        }
    }

    function transaction(db, mode, list, snapshot = null) {
        return new IDBTransaction(secret, {db, mode, names:new Set(list), handles:new Map(),
            ops:[], count:0, snapshot, turn:turn(), error:null});
    }
    function active(tx) {
        const state = slots.get(tx);
        if (state.done || state.abort || state.turn !== turn()) fail("TransactionInactiveError");
        return state;
    }
    class IDBTransaction extends EventTarget {
        constructor(token, data) { super(); init(this, token, data); }
        get db() { return slots.get(this).db; }
        get mode() { return slots.get(this).mode; }
        get error() { return slots.get(this).error; }
        get objectStoreNames() { return names(slots.get(this).names); }
        objectStore(name) {
            name = label(name);
            const tx = slots.get(this);
            if (tx.done || tx.abort) fail("InvalidStateError");
            if (!tx.names.has(name)) fail("NotFoundError");
            if (!tx.handles.has(name)) {
                const fields = slots.get(tx.db).schema.get(name);
                tx.handles.set(name, new IDBObjectStore(secret, {tx:this, name, ...fields}));
            }
            return tx.handles.get(name);
        }
        abort() {
            const tx = slots.get(this);
            if (tx.done || tx.abort) fail("InvalidStateError");
            tx.abort = true;
        }
        commit() { unsupported(); }
    }
    function reject(tx, error) {
        tx.abort = true;
        tx.error = error instanceof DOMException ? error : problem("AbortError");
    }
    function advance(transaction) {
        const tx = slots.get(transaction), db = slots.get(tx.db);
        if (!tx.abort && !tx.snapshot) {
            try {
                tx.snapshot = load(db.name);
                if (tx.snapshot.data.version !== db.version) fail("AbortError");
            } catch (error) { reject(tx, error); }
        }
        if (tx.ops.length) {
            const {request, name, run} = tx.ops.shift();
            --pending;
            if (tx.abort) {
                settle(request, undefined, problem("AbortError"));
                return false;
            }
            tx.turn = turn();
            let result, error = null;
            try {
                const store = tx.snapshot.data.stores.find(item => item.name === name);
                result = run(store);
            } catch (reason) {
                error = reason instanceof DOMException ? reason : problem("UnknownError");
            }
            const ok = settle(request, result, error);
            if (ok === null) reject(tx, problem("AbortError"));
            else if (error && ok) reject(tx, error);
            return false;
        }
        if (!tx.abort && tx.mode !== "readonly") {
            try {
                const data = stringify(tx.snapshot.data);
                if (data.length > 128 * 1024) fail("QuotaExceededError");
                host("idbCommit", db.name, tx.snapshot.revision, data);
            } catch (error) { reject(tx, error); }
        }
        tx.done = true;
        tx.snapshot = null;
        --db.transactions;
        if (db.upgrade === transaction) {
            db.upgrade = null;
            slots.get(tx.open).transaction = null;
            if (tx.abort) {
                db.closing = true;
                db.version = tx.oldVersion;
                db.schema = tx.oldSchema;
            }
        }
        send(transaction, new Event(tx.abort ? "abort" : "complete"));
        release(tx.db);
        return true;
    }

    function request(handle, write, run) {
        const {tx, name} = slots.get(handle);
        const state = active(tx);
        if (state.handles.get(name) !== handle) fail("InvalidStateError");
        if (write && state.mode === "readonly") fail("ReadOnlyError");
        if (state.count >= 64 || pending >= 128) fail("QuotaExceededError");
        const result = new IDBRequest(secret, {source:handle, transaction:tx});
        state.ops.push({request:result, name, run});
        ++state.count;
        ++pending;
        return result;
    }
    function write(handle, input, key, insert) {
        const {keyPath, autoIncrement} = slots.get(handle);
        const value = copyRecord(input);
        if (keyPath !== null) {
            if (key !== undefined || value === null || typeof value !== "object" || Array.isArray(value))
                fail("DataError");
            if (Object.hasOwn(value, keyPath)) key = value[keyPath];
        }
        if (key !== undefined || !autoIncrement) key = keyOf(key);
        return request(handle, true, store => {
            if (key === undefined) {
                if (!Number.isSafeInteger(store.next)) fail("ConstraintError");
                key = store.next;
                if (keyPath !== null) Object.defineProperty(value, keyPath, {value:key, enumerable:true});
            }
            const i = store.rows.findIndex(row => row[0] === key);
            if (i >= 0 && insert) fail("ConstraintError");
            if (i < 0 && store.rows.length >= 256) fail("QuotaExceededError");
            if (autoIncrement && typeof key === "number" && key >= store.next)
                store.next = Math.floor(key) + 1;
            if (i >= 0) store.rows[i] = [key, value];
            else store.rows.push([key, value]);
            return key;
        });
    }
    function all(handle, keys, query, count) {
        if (query != null) query = keyOf(query);
        if (count !== undefined && (!Number.isInteger(count) || count < 0 || count > 0xffffffff))
            throw new TypeError("invalid count");
        return request(handle, false, store => {
            const rows = store.rows.filter(row => query == null || row[0] === query);
            rows.sort((a,b) => compare(a[0], b[0]));
            return rows.slice(0, count || rows.length).map(row => keys ? row[0] : parse(stringify(row[1])));
        });
    }
    class IDBObjectStore {
        constructor(token, data) { init(this, token, data); }
        get name() { return slots.get(this).name; }
        set name(_) { unsupported(); }
        get transaction() { return slots.get(this).tx; }
        get keyPath() { return slots.get(this).keyPath; }
        get autoIncrement() { return slots.get(this).autoIncrement; }
        get indexNames() { return names([]); }
        put(value, key = undefined) { return write(this, value, key, false); }
        add(value, key = undefined) { return write(this, value, key, true); }
        get(query) {
            const key = keyOf(query);
            return request(this, false, store => {
                const row = store.rows.find(row => row[0] === key);
                return row ? parse(stringify(row[1])) : undefined;
            });
        }
        getKey(query) {
            const key = keyOf(query);
            return request(this, false, store => store.rows.find(row => row[0] === key)?.[0]);
        }
        getAll(query = undefined, count = undefined) { return all(this, false, query, count); }
        getAllKeys(query = undefined, count = undefined) { return all(this, true, query, count); }
        count(query = undefined) {
            if (query != null) query = keyOf(query);
            return request(this, false, store =>
                query == null ? store.rows.length : Number(store.rows.some(row => row[0] === query)));
        }
        delete(query) {
            const key = keyOf(query);
            return request(this, true, store => { store.rows = store.rows.filter(row => row[0] !== key); });
        }
        clear() { return request(this, true, store => { store.rows.length = 0; }); }
        index() { unsupported(); }
        createIndex() { unsupported(); }
        deleteIndex() { unsupported(); }
        openCursor() { unsupported(); }
        openKeyCursor() { unsupported(); }
    }

    function open(name, version) {
        const request = new IDBOpenDBRequest(secret, {});
        let upgrade;
        const job = {name, step() {
            try {
                if (upgrade) {
                    const tx = slots.get(upgrade);
                    if (!tx.done) {
                        advance(upgrade);
                        return false;
                    }
                    if (tx.abort || slots.get(tx.db).closing) fail("AbortError");
                    settle(request, tx.db);
                    return true;
                }
                const snapshot = load(name);
                const oldVersion = snapshot.data.version;
                // null marks deletion. An omitted version reopens the current schema.
                const newVersion = version === undefined ? oldVersion || 1 : version;
                const change = type => new IDBVersionChangeEvent(type, {oldVersion, newVersion});
                if (newVersion !== null && newVersion < oldVersion) fail("VersionError");
                if (newVersion !== oldVersion && !job.blocked) {
                    for (const db of live(name)) {
                        if (!slots.get(db).closing) send(db, change("versionchange"));
                    }
                    if (live(name).length) {
                        job.blocked = true;
                        send(request, change("blocked"));
                        return false;
                    }
                }
                job.blocked = false;
                if (newVersion === null) {
                    host("idbDelete", name, snapshot.revision);
                    settle(request, undefined, null, change("success"));
                    return true;
                }
                if (connections.size >= 16) fail("QuotaExceededError");
                const state = {name, version:newVersion, schema:schema(snapshot.data), transactions:0};
                const db = new IDBDatabase(secret, state);
                connections.add(db);
                if (oldVersion === newVersion) {
                    settle(request, db);
                    return true;
                }
                snapshot.data.version = newVersion;
                upgrade = transaction(db, "versionchange", state.schema.keys(), snapshot);
                state.upgrade = upgrade;
                ++state.transactions;
                Object.assign(slots.get(upgrade), {open:request, oldVersion, oldSchema:new Map(state.schema)});
                slots.get(request).transaction = upgrade;
                if (settle(request, db, null, change("upgradeneeded")) === null)
                    reject(slots.get(upgrade), problem("AbortError"));
                return false;
            } catch (error) {
                settle(request, undefined, error instanceof DOMException ? error : problem("UnknownError"));
                return true;
            }
        }};
        schedule(job);
        return request;
    }
    class IDBFactory {
        constructor(token) { init(this, token, {}); }
        open(name, version = undefined) {
            if (!arguments.length) throw new TypeError("expected database name");
            if (version !== undefined && (!Number.isSafeInteger(version) || version <= 0))
                throw new TypeError("invalid database version");
            return open(label(name), version);
        }
        deleteDatabase(name) {
            if (!arguments.length) throw new TypeError("expected database name");
            return open(label(name), null);
        }
        cmp(a, b) { return compare(keyOf(a), keyOf(b)); }
        databases() { return Promise.reject(problem("NotSupportedError")); }
    }
    const classes = {IDBFactory, IDBRequest, IDBOpenDBRequest, IDBVersionChangeEvent,
        IDBDatabase, IDBTransaction, IDBObjectStore};
    for (const [name, cls] of Object.entries(classes))
        Object.defineProperty(cls.prototype, Symbol.toStringTag, {value:name, configurable:true});
    Object.assign(globalThis, classes);
    Object.defineProperty(globalThis, "indexedDB", {value:new IDBFactory(secret), configurable:true});
}
