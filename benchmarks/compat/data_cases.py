"""Independent local Web Storage, UTF-8 and buffered response reader checks."""
from web_api_cases import case


def cases():
    yield case("storage-preferences", ["dark", "light", 1, 1, True, None, True, "light"], """
        const local = localStorage, tab = sessionStorage;
        local.clear();
        tab.clear();
        local.theme = "dark";
        tab.setItem("theme", "light");
        const before = [local.getItem("theme"), tab.theme, local.length, tab.length];
        return [...before, delete local.theme, local.getItem("theme"), local.theme === undefined, tab.theme];
    """)
    yield case("storage-keys", [3, ["", "2", "sort"], ["", "2", "sort"], "date", None, None], """
        const s = sessionStorage;
        s.clear();
        s.sort = "price";
        s[2] = "page";
        s[""] = "default";
        s.setItem("sort", "date");
        s.filter = "published";
        s.removeItem("filter");
        const names = Array.from({length:s.length}, (_, i) => s.key(i));
        return [s.length, names.sort(), Object.keys(s).sort(), s.sort, s.key(-1), s.key(s.length)];
    """)
    yield case("storage-collisions", [4, "function", "method", "saved", True, "ctor", "text",
                                      ["constructor", "getItem", "length", "plain"]], """
        const s = localStorage;
        s.clear();
        s.setItem("length", "saved");
        s.setItem("getItem", "method");
        s.setItem("constructor", "ctor");
        s.setItem("plain", "text");
        const names = Array.from({length:s.length}, (_, i) => s.key(i));
        return [s.length, typeof s.getItem, s.getItem("getItem"), s.getItem("length"),
                s.constructor === Storage, s.getItem("constructor"), s.plain, names.sort()];
    """)
    yield case("storage-descriptor", ["7", True, True, True, "miles", True, False, ["units"]], """
        const s = sessionStorage;
        s.clear();
        s.week = 7;
        const d = Object.getOwnPropertyDescriptor(s, "week");
        Object.defineProperty(s, "units", {value:"miles", writable:true, enumerable:true, configurable:true});
        return [d.value, d.writable, d.enumerable, d.configurable, s.getItem("units"),
                Reflect.deleteProperty(s, "week"), "week" in s, Object.keys(s)];
    """)
    yield case("storage-cart", ["café", 3, True, 0, None, False], """
        const s = sessionStorage;
        s.clear();
        s.setItem("cart", JSON.stringify({item:"café", quantity:2}));
        const order = JSON.parse(s.cart);
        order.quantity++;
        s.cart = JSON.stringify(order);
        const saved = JSON.parse(s.getItem("cart")), had = Object.hasOwn(s, "cart");
        s.clear();
        return [saved.item, saved.quantity, had, s.length, s.getItem("cart"), Object.hasOwn(s, "cart")];
    """)
    yield case("storage-conversion", [["name", "value"], "12", "null", "undefined", True], """
        const s = localStorage, log = [];
        s.clear();
        const result = s.setItem({toString() { log.push("name"); return "page"; }},
                                 {toString() { log.push("value"); return "12"; }});
        s.setItem(undefined, null);
        s.nullable = undefined;
        return [log, s.page, s.getItem("undefined"), s.getItem("nullable"), result === undefined];
    """)
    yield case("storage-brand", [True, True, True, "[object Storage]", "function", True,
                                "saved", "TypeError", "TypeError"], """
        const s = sessionStorage;
        s.clear();
        s.setItem("draft", "saved");
        const length = Object.getOwnPropertyDescriptor(Storage.prototype, "length");
        return [s instanceof Storage, Object.getPrototypeOf(s) === Storage.prototype,
                window.sessionStorage === s && s !== localStorage, Object.prototype.toString.call(s),
                typeof length.get, length.set === undefined, localStorage.getItem.call(s, "draft"),
                thrown(() => new Storage()), thrown(() => Storage.prototype.getItem.call({}, "draft"))];
    """)
    yield case("storage-errors", ["TypeError"] * 5 + ["original", 1], """
        const s = localStorage;
        s.clear();
        s.setItem("name", "original");
        return [thrown(() => s.key()), thrown(() => s.getItem()), thrown(() => s.setItem("name")),
                thrown(() => s.removeItem()), thrown(() => s.setItem("name", Symbol())), s.name, s.length];
    """)

    yield case("encoding-roundtrip", ["utf-8", "utf-8", True, [83, 195, 184, 32, 226, 156, 147], "Sø ✓"], """
        const encoder = new TextEncoder(), decoder = new TextDecoder("UTF8");
        const bytes = encoder.encode("Sø ✓");
        return [encoder.encoding, decoder.encoding, bytes instanceof Uint8Array,
                Array.from(bytes), decoder.decode(bytes)];
    """)
    yield case("encoding-into", [3, 5, 1, 2, [9, 65, 240, 159, 146, 167, 195, 169]], """
        const encoder = new TextEncoder(), dest = new Uint8Array(8).fill(9), text = "A💧é";
        const first = encoder.encodeInto(text, dest.subarray(1, 6));
        const last = encoder.encodeInto(text.slice(first.read), dest.subarray(6));
        return [first.read, first.written, last.read, last.written, Array.from(dest)];
    """)
    yield case("encoding-boundary", [1, 1, [120, 7, 7, 7], [65533, 65, 65533]], r"""
        const encoder = new TextEncoder(), dest = new Uint8Array(4).fill(7);
        const {read, written} = encoder.encodeInto("x💧", dest);
        const repaired = new TextDecoder().decode(encoder.encode("\ud800A\udc00"));
        return [read, written, Array.from(dest), Array.from(repaired, c => c.codePointAt(0))];
    """)
    yield case("encoding-views", ["Aé", "é!", "Aé!", ""], """
        const data = Uint8Array.of(0xff, 65, 195, 169, 33, 0xff);
        const decoder = new TextDecoder("utf-8", {fatal:true});
        return [decoder.decode(new DataView(data.buffer, 1, 3)), decoder.decode(data.subarray(2, 5)),
                decoder.decode(data.buffer.slice(1, 5)), decoder.decode()];
    """)
    yield case("encoding-stream", ["caf", "é/", "", "💧", "!"], """
        const decoder = new TextDecoder();
        const part = (...bytes) => decoder.decode(Uint8Array.from(bytes), {stream:true});
        return [part(99, 97, 102, 195), part(169, 47, 240, 159), part(146), part(167),
                decoder.decode(Uint8Array.of(33))];
    """)
    yield case("encoding-double-bom", ["", "", [65279, 65], "", [65], [65279, 65279, 65]], """
        const decoder = new TextDecoder(), keep = new TextDecoder("utf-8", {ignoreBOM:true});
        const marks = Uint8Array.of(239, 187, 191, 239, 187, 191, 65);
        const points = text => Array.from(text, c => c.codePointAt(0));
        const part = bytes => decoder.decode(bytes, {stream:true});
        return [part(marks.slice(0, 1)), part(marks.slice(1, 5)), points(part(marks.slice(5))),
                decoder.decode(), points(decoder.decode(marks.slice(3))), points(keep.decode(marks))];
    """)
    yield case("encoding-recovery", [[65, 65533, 40, 65533, 66], "", 65533, "TypeError", "OK"], """
        const normal = new TextDecoder(), strict = new TextDecoder("utf-8", {fatal:true});
        const broken = Uint8Array.of(65, 226, 40, 161, 66);
        const points = Array.from(normal.decode(broken), c => c.codePointAt(0));
        return [points, normal.decode(Uint8Array.of(226, 130), {stream:true}),
                normal.decode().codePointAt(0), thrown(() => strict.decode(broken)),
                strict.decode(Uint8Array.of(79, 75))];
    """)
    yield case("encoding-errors", ["RangeError", "TypeError", "TypeError", "TypeError", "", "TypeError"], """
        const strict = new TextDecoder("utf-8", {fatal:true});
        return [thrown(() => new TextDecoder("invalid-charset")), thrown(() => strict.decode([65])),
                thrown(() => new TextEncoder().encodeInto("a", new Uint16Array(1))),
                thrown(() => TextEncoder.prototype.encode.call({}, "x")),
                strict.decode(Uint8Array.of(240, 159), {stream:true}), thrown(() => strict.decode())];
    """)

    yield case("stream-lock", [True, True, True, True, False, "TypeError", "TypeError", "TypeError",
                               False, "book", True], """
        const r = new Response("book"), body = r.body, reader = body.getReader();
        const checks = [body === r.body, body instanceof ReadableStream,
            reader instanceof ReadableStreamDefaultReader, body.locked, r.bodyUsed,
            thrown(() => body.getReader()), await rejected(r.text()), await rejected(body.cancel())];
        reader.releaseLock();
        return [...checks, body.locked, await r.text(), r.bodyUsed];
    """)
    yield case("stream-bytes", [True, [99, 97, 102, 195, 169], True, True, True, "TypeError"], """
        const r = new Response("café"), reader = r.body.getReader(), bytes = [];
        let typed = true, step;
        for (let i = 0; i < 16; ++i) {
            step = await reader.read();
            if (step.done) break;
            typed = typed && step.value instanceof Uint8Array;
            bytes.push(...step.value);
        }
        if (!step.done) throw new Error();
        const closed = await reader.closed;
        reader.releaseLock();
        return [typed, bytes, step.done && step.value === undefined, closed === undefined,
                r.bodyUsed, await rejected(r.text())];
    """)
    yield case("stream-clone", [100, True, False, True, "draft", True, "TypeError"], """
        const r = new Response("draft"), copy = r.clone(), reader = r.body.getReader();
        const first = await reader.read(), untouched = copy.bodyUsed;
        const initial = first.value[0];
        first.value[0] = 0;
        const text = await copy.text();
        await reader.cancel();
        reader.releaseLock();
        return [initial, r.bodyUsed, untouched, copy.bodyUsed, text, !r.body.locked,
                thrown(() => r.clone())];
    """)
    yield case("stream-cancel", [True, True, True, True, True, False, "TypeError"], """
        const r = new Response("pending"), body = r.body, reader = body.getReader();
        const stopped = await reader.cancel("dismiss"), end = await reader.read();
        const results = [stopped === undefined, r.bodyUsed, body.locked, end.done && end.value === undefined,
                         await reader.closed === undefined];
        reader.releaseLock();
        return [...results, body.locked, await rejected(r.text())];
    """)
    yield case("stream-resume", [True, True, 4101, True, True, "TypeError"], """
        const source = "A".repeat(4095) + "💧é", r = new Response(source), decoder = new TextDecoder();
        const initial = r.body.getReader(), first = await initial.read();
        let bytes = first.value.length, text = decoder.decode(first.value, {stream:true});
        initial.releaseLock();
        const unlocked = !r.body.locked, next = r.body.getReader();
        let done = false;
        for (let i = 0; i < 32; ++i) {
            const chunk = await next.read();
            if (chunk.done) { done = true; break; }
            bytes += chunk.value.length;
            text += decoder.decode(chunk.value, {stream:true});
        }
        if (!done) throw new Error();
        text += decoder.decode();
        next.releaseLock();
        return [unlocked, r.bodyUsed, bytes, text === source, !r.body.locked, await rejected(r.json())];
    """)
    yield case("stream-empty", [True, True, "", False, True, 0, True, True], """
        const none = new Response(), empty = new Response(""), reader = empty.body.getReader();
        let bytes = 0, done = false;
        for (let i = 0; i < 4 && !done; ++i) {
            const next = await reader.read();
            done = next.done;
            if (!done) bytes += next.value.length;
        }
        return [none.body === null, new Response(null, {status:204}).body === null,
                await none.text(), none.bodyUsed, empty.body instanceof ReadableStream, bytes, done, empty.bodyUsed];
    """)
    yield case("stream-release", ["TypeError", "TypeError", "TypeError", False, False, 42, True], """
        const r = new Response('{"answer":42}'), reader = new ReadableStreamDefaultReader(r.body);
        const closed = rejected(reader.closed);
        reader.releaseLock();
        reader.releaseLock();
        return [await closed, await rejected(reader.read()), await rejected(reader.cancel()),
                r.body.locked, r.bodyUsed, (await r.json()).answer, r.bodyUsed];
    """)
    yield case("stream-json", [True, True, 18, "é", 3, True], """
        const r = new Response('{"tag":"é","n":3}'), reader = r.body.getReader();
        const first = reader.read(), second = reader.read(), started = r.bodyUsed;
        const chunks = await Promise.all([first, second]), decoder = new TextDecoder();
        for (let i = 0; i < 16 && !chunks.at(-1).done; ++i) chunks.push(await reader.read());
        if (!chunks.at(-1).done) throw new Error();
        let bytes = 0, text = "";
        for (const chunk of chunks) if (!chunk.done) {
            bytes += chunk.value.length;
            text += decoder.decode(chunk.value, {stream:true});
        }
        const end = await reader.read();
        const value = JSON.parse(text + decoder.decode());
        return [started, end.done, bytes, value.tag, value.n, await reader.closed === undefined];
    """)
