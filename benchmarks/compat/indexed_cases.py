"""Eight isolated IndexedDB documents for the local four-browser runner."""
import json

from web_api_cases import case


def _indexed(name, expected, program):
    # The replay server gives each run a fresh origin. Each document also
    # gets its own name so no fixture depends on another fixture's teardown.
    setup = "const dbName = " + json.dumps("dashdom-check-" + name) + ";"
    return case("indexed-" + name, expected, setup + """
        const result = request => new Promise((resolve, reject) => {
            request.onsuccess = () => resolve(request.result);
            request.onerror = () => reject(request.error);
        });
        const finished = tx => new Promise((resolve, reject) => {
            tx.oncomplete = () => resolve("complete");
            tx.onabort = () => reject(tx.error);
        });
        const create = setup => {
            const request = indexedDB.open(dbName, 1);
            request.onupgradeneeded = () => setup(request.result);
            return result(request);
        };
        let timer;
        const timeout = new Promise(resolve => {
            timer = setTimeout(() => resolve(["timeout"]), 1500);
        });
        try {
            return await Promise.race([timeout, (async () => {
    """ + program + """
            })()]);
        } finally {
            clearTimeout(timer);
        }
    """)


def cases():
    yield _indexed("upgrade", [True, "pending", "InvalidStateError", "microtask", 0, 1,
                                "versionchange", "write", "complete", "success", True, True], """
        const request = indexedDB.open(dbName, 1);
        const steps = [request instanceof IDBOpenDBRequest, request.readyState,
                       thrown(() => request.result)];
        Promise.resolve().then(() => steps.push("microtask"));
        request.addEventListener("upgradeneeded", event => {
            steps.push(event.oldVersion, event.newVersion, request.transaction.mode);
            const notes = request.result.createObjectStore("notes");
            notes.put("draft", 1).onsuccess = () => steps.push("write");
            request.transaction.oncomplete = () => steps.push("complete");
        });
        const db = await result(request);
        steps.push("success", request.transaction === null, db.objectStoreNames.contains("notes"));
        db.close();
        return steps;
    """)
    yield _indexed("clone", [1, 5, 6, "saved", [1, 5, 6], True], """
        const db = await create(db => db.createObjectStore("items", {keyPath:"id", autoIncrement:true}));
        const tx = db.transaction("items", "readwrite"), items = tx.objectStore("items");
        const complete = finished(tx);
        const input = {tags:["saved"]}, first = items.add(input);
        input.tags[0] = "changed";
        const second = items.add({id:5}), third = items.add({label:"last"});
        await complete;
        const stored = db.transaction("items").objectStore("items");
        const [value, keys] = await Promise.all([result(stored.get(1)), result(stored.getAllKeys())]);
        value.tags[0] = "edited";
        const copy = await result(db.transaction("items").objectStore("items").get(1));
        db.close();
        return [first.result, second.result, third.result, copy.tags[0], keys, !("id" in input)];
    """)
    yield _indexed("modify", ["read", "update", "complete", 7, 1, True], """
        const db = await create(db => {
            const cart = db.createObjectStore("cart");
            cart.put({units:4}, "apples");
            cart.put({units:2}, "pears");
        });
        const steps = [], tx = db.transaction("cart", "readwrite");
        const cart = tx.objectStore("cart"), complete = finished(tx);
        cart.get("apples").onsuccess = event => {
            steps.push("read");
            const value = event.target.result;
            value.units += 3;
            cart.put(value, "apples").onsuccess = () => steps.push("update");
            cart.delete("pears");
        };
        steps.push(await complete);
        const read = db.transaction("cart").objectStore("cart");
        const [rows, count, missing] = await Promise.all([
            result(read.getAll()), result(read.count()), result(read.get("pears"))
        ]);
        db.close();
        return [...steps, rows[0].units, count, missing === undefined];
    """)
    yield _indexed("rollback", ["write", "ConstraintError", "AbortError", "ConstraintError", "before"], """
        const db = await create(db => db.createObjectStore("rows").put("before", "a"));
        const events = [], tx = db.transaction("rows", "readwrite");
        const rows = tx.objectStore("rows"), complete = finished(tx);
        rows.put("after", "a").onsuccess = () => events.push("write");
        rows.add("duplicate", "a").onerror = e => events.push(e.target.error.name);
        rows.get("a").onerror = e => events.push(e.target.error.name);
        events.push(await rejected(complete));
        const value = await result(db.transaction("rows").objectStore("rows").get("a"));
        db.close();
        return [...events, value];
    """)
    yield _indexed("recover", ["ConstraintError", "complete", ["first", "second"], 0], """
        const db = await create(db => db.createObjectStore("rows").put("first", 1));
        const tx = db.transaction("rows", "readwrite");
        const rows = tx.objectStore("rows"), complete = finished(tx);
        let failure;
        rows.add("duplicate", 1).onerror = e => {
            failure = e.target.error.name;
            e.preventDefault();
        };
        rows.put("second", 2);
        const status = await complete;
        const clean = db.transaction("rows", "readwrite"), all = clean.objectStore("rows");
        const before = all.getAll();
        all.clear();
        const count = all.count();
        await finished(clean);
        db.close();
        return [failure, status, before.result, count.result];
    """)
    yield _indexed("abort", [1, 2, "abort", "AbortError", 1, ["stable"], "saved"], """
        const db = await create(db => db.createObjectStore("stable").put("saved", "a"));
        db.close();
        const upgrade = indexedDB.open(dbName, 2), events = [];
        upgrade.onupgradeneeded = event => {
            events.push(event.oldVersion, event.newVersion);
            upgrade.result.deleteObjectStore("stable");
            upgrade.result.createObjectStore("temporary");
            upgrade.transaction.onabort = () => events.push("abort");
            upgrade.transaction.abort();
        };
        events.push(await rejected(result(upgrade)));
        const original = await result(indexedDB.open(dbName));
        const value = await result(original.transaction("stable").objectStore("stable").get("a"));
        original.close();
        return [...events, original.version, [...original.objectStoreNames], value];
    """)
    yield _indexed("blocked", ["change", 1, None, "blocked", "deleted", 1, None, 0, 1, 0], """
        const db = await create(db => db.createObjectStore("cache"));
        const events = [];
        db.onversionchange = e => events.push("change", e.oldVersion, e.newVersion);
        const drop = indexedDB.deleteDatabase(dbName);
        drop.onblocked = () => { events.push("blocked"); db.close(); };
        drop.addEventListener("success", e => events.push("deleted", e.oldVersion, e.newVersion));
        await result(drop);
        const reopen = indexedDB.open(dbName);
        reopen.onupgradeneeded = e => events.push(e.oldVersion, e.newVersion);
        const fresh = await result(reopen);
        fresh.close();
        return [...events, fresh.objectStoreNames.length];
    """)
    yield _indexed("guards", ["ReadOnlyError", "DataError", "InvalidStateError",
                               "DataCloneError", "InvalidStateError", "VersionError"], """
        const open = indexedDB.open(dbName, 2);
        open.onupgradeneeded = () => open.result.createObjectStore("items");
        const db = await result(open);
        const read = db.transaction("items").objectStore("items");
        const tx = db.transaction("items", "readwrite"), write = tx.objectStore("items");
        const errors = [thrown(() => read.put("x", 1)), thrown(() => read.get(NaN)),
                        thrown(() => db.createObjectStore("late")),
                        thrown(() => write.put(() => 0, 1))];
        await finished(tx);
        db.close();
        errors.push(thrown(() => db.transaction("items")));
        errors.push(await rejected(result(indexedDB.open(dbName, 1))));
        return errors;
    """)
