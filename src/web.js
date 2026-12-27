// Installed once per page. The host function and pending work stay private
// to this closure. Host calls carry data, never interpolated source code.
(host, locationJSON, language, javascript) => {
    "use strict";
    const parse = JSON.parse, stringify = JSON.stringify;
    const pageURL = parse(locationJSON).href;
    function invoke(op, index = -1, key = "", value = "") {
        const reply = parse(host(op, index, String(key), String(value)));
        if ("error" in reply) throw new Error(reply.error);
        return reply.result;
    }

    class Event {
        constructor(type, init = {}) {
            this.type = type;
            this.bubbles = !!init.bubbles;
            this.cancelable = !!init.cancelable;
            this.defaultPrevented = false;
        }
        preventDefault() { if (this.cancelable) this.defaultPrevented = true; }
        stopPropagation() { this.stopped = true; }
    }
    class EventTarget {
        constructor() { this.listeners = new Map(); }
        addEventListener(type, fn, options = {}) {
            if (!this.listeners.has(type)) this.listeners.set(type, new Map());
            this.listeners.get(type).set(fn, !!options.once);
        }
        removeEventListener(type, fn) { this.listeners.get(type)?.delete(fn); }
        dispatchEvent(event) {
            event.target = this;
            let current = this;
            do {
                event.currentTarget = current;
                const name = "on" + event.type;
                let handler = current[name];
                if (javascript && handler === undefined && current instanceof Element &&
                    ["onclick", "oninput", "onchange", "onsubmit", "onfocus", "onblur"].includes(name)) {
                    const source = current.getAttribute(name);
                    // Compile in the page's global scope, outside the host closure.
                    if (source) handler = new Function("event", source);
                }
                if (typeof handler === "function" && handler.call(current, event) === false)
                    event.preventDefault();
                for (const [fn, once] of [...(current.listeners.get(event.type) || [])]) {
                    if (once) current.removeEventListener(event.type, fn);
                    fn.call(current, event);
                }
                current = current.parentElement || (current instanceof Element ? document : null);
            } while (event.bubbles && !event.stopped && current);
            return !event.defaultPrevented;
        }
    }
    const nodes = new Map();
    function node(index) {
        if (index == null) return null;
        if (!nodes.has(index)) nodes.set(index, new Element(index));
        return nodes.get(index);
    }
    class Parent extends EventTarget {
        constructor(index) { super(); this.index = index; }
        querySelector(css) { return node(invoke("query", this.index, css)); }
        querySelectorAll(css) { return invoke("all", this.index, css).map(node); }
        getElementsByTagName(tag) { return invoke("byTag", this.index, tag).map(node); }
        getElementsByClassName(classes) { return invoke("byClass", this.index, classes).map(node); }
    }
    class TokenList {
        constructor(element) { this.element = element; }
        tokens() { return new Set(this.element.className.split(/\s+/).filter(Boolean)); }
        contains(token) { return this.tokens().has(token); }
        add(...values) {
            const tokens = this.tokens();
            for (const value of values) tokens.add(value);
            this.element.className = [...tokens].join(" ");
        }
        remove(...values) {
            const tokens = this.tokens();
            for (const value of values) tokens.delete(value);
            this.element.className = [...tokens].join(" ");
        }
        toggle(token, force = !this.contains(token)) {
            if (force) this.add(token); else this.remove(token);
            return !!force;
        }
        [Symbol.iterator]() { return this.tokens().values(); }
    }
    // Inline declarations only. There is no layout or computed-style engine.
    function inlineStyle(element) {
        const property = name => name.replace(/[A-Z]/g, c => "-" + c.toLowerCase());
        function declarations() {
            const entries = new Map();
            for (const rule of (element.getAttribute("style") || "").split(";")) {
                const sep = rule.indexOf(":");
                if (sep > 0) entries.set(rule.slice(0, sep).trim(), rule.slice(sep + 1).trim());
            }
            return entries;
        }
        const api = {
            get cssText() { return element.getAttribute("style") || ""; },
            set cssText(value) { element.setAttribute("style", value); },
            getPropertyValue(name) { return declarations().get(name) || ""; },
            setProperty(name, value) {
                const entries = declarations();
                if (value === "" || value == null) entries.delete(name);
                else entries.set(name, String(value));
                this.cssText = [...entries].map(([k,v]) => k + ": " + v + ";").join(" ");
            },
            removeProperty(name) {
                const old = this.getPropertyValue(name);
                this.setProperty(name, "");
                return old;
            }
        };
        return new Proxy(api, {
            get(obj, key) {
                if (key in obj || typeof key !== "string") return obj[key];
                return obj.getPropertyValue(property(key));
            },
            set(obj, key, value) {
                if (key === "cssText") obj.cssText = value;
                else obj.setProperty(property(key), value);
                return true;
            }
        });
    }
    class Element extends Parent {
        get style() { return inlineStyle(this); }
        set style(value) { this.setAttribute("style",value); }
        get tagName() { return invoke("tag", this.index).toUpperCase(); }
        get parentElement() { return node(invoke("parent", this.index)); }
        get parentNode() { return this.parentElement || (this === document.documentElement ? document : null); }
        get isConnected() { return invoke("connected", this.index); }
        get classList() { return new TokenList(this); }
        get dataset() {
            const element = this;
            const attr = key => "data-" + key.replace(/[A-Z]/g, c => "-" + c.toLowerCase());
            return new Proxy(Object.create(null), {
                get(_, key) {
                    return typeof key === "string" ? element.getAttribute(attr(key)) ?? undefined : undefined;
                },
                set(_, key, value) {
                    if (/-[a-z]/.test(key)) throw new SyntaxError("invalid dataset key");
                    element.setAttribute(attr(key), String(value));
                    return true;
                },
                has(_, key) { return typeof key === "string" && element.hasAttribute(attr(key)); },
                deleteProperty(_, key) { element.removeAttribute(attr(key)); return true; }
            });
        }
        matches(css) { return invoke("matches", this.index, css); }
        closest(css) {
            for (let p = this; p; p = p.parentElement) if (p.matches(css)) return p;
            return null;
        }
        get children() { return invoke("children", this.index).map(node); }
        get firstElementChild() { return this.children[0] || null; }
        get lastElementChild() { return this.children.at(-1) || null; }
        get textContent() { return invoke("text", this.index); }
        set textContent(value) { invoke("setText", this.index, value ?? ""); }
        get innerText() { return this.textContent; }
        set innerText(value) { this.textContent = value; }
        get innerHTML() { return invoke("html", this.index); }
        set innerHTML(value) { invoke("setHtml", this.index, value); }
        getAttribute(key) { return invoke("attr", this.index, String(key).toLowerCase()); }
        hasAttribute(key) { return this.getAttribute(key) !== null; }
        setAttribute(key, value) { invoke("set", this.index, String(key).toLowerCase(), value); }
        removeAttribute(key) { invoke("unset", this.index, String(key).toLowerCase()); }
        appendChild(child) { invoke("append", this.index, child.index); return child; }
        insertBefore(child, before) {
            if (before == null) return this.appendChild(child);
            invoke("before", this.index, child.index, before.index);
            return child;
        }
        removeChild(child) {
            if (child.parentElement !== this) throw new Error("not a child");
            child.remove();
            return child;
        }
        focus() { document.activeElement = this; this.dispatchEvent(new Event("focus")); }
        blur() { document.activeElement = document.body; this.dispatchEvent(new Event("blur")); }
        append(...children) { for (const child of children) this.appendChild(child); }
        prepend(...children) { for (const child of children.reverse()) invoke("prepend", this.index, child.index); }
        insertAdjacentHTML(position, html) { invoke("adjacent", this.index, String(position).toLowerCase(), html); }
        remove() { invoke("remove", this.index); }
        get value() {
            const value = this.getAttribute("value");
            if (value != null) return value;
            if (this.tagName === "SELECT")
                return (this.querySelector("option[selected]") || this.querySelector("option"))?.value || "";
            if (this.tagName === "INPUT" && ["checkbox","radio"].includes(this.type.toLowerCase())) return "on";
            if (["TEXTAREA", "OPTION"].includes(this.tagName)) return this.textContent;
            return "";
        }
        set value(v) { this.setAttribute("value", v); }
        get form() {
            for (let p = this.parentElement; p; p = p.parentElement)
                if (p.tagName === "FORM") return p;
            return null;
        }
        click() {
            if (this.disabled) return;
            if (!this.dispatchEvent(new Event("click", {bubbles:true, cancelable:true}))) return;
            if (this.tagName === "A") navigation = {url:this.href};
            const type = this.type.toLowerCase();
            if (type === "submit" || (this.tagName === "BUTTON" && !type)) this.form?.requestSubmit(this);
            if (this.tagName === "INPUT" && ["checkbox","radio"].includes(type)) {
                this.checked = type === "radio" || !this.checked;
                emitInput(this);
            }
        }
        requestSubmit(submitter) {
            const event = new Event("submit", {bubbles:true, cancelable:true});
            event.submitter = submitter;
            if (this.dispatchEvent(event)) this.submit(submitter);
        }
        submit(submitter) {
            const params = new URLSearchParams();
            const normalize = s => s.replace(/\r\n?|\n/g, "\r\n");
            for (const [key, value] of new FormData(this, submitter))
                params.append(normalize(key), normalize(value));
            const body = params.toString();
            const action = this.getAttribute("action") || pageURL;
            const post = this.getAttribute("method")?.toLowerCase() === "post";
            navigation = {url:post ? action : action.split(/[?#]/)[0] + "?" + body,
                          post, body:post ? body : "", content_type:"application/x-www-form-urlencoded", form:true};
        }
    }
    // String entries only. Preserve duplicate fields and their document order.
    class Pairs {
        constructor() { this.pairs = []; }
        append(key, value) { this.pairs.push([String(key), String(value)]); }
        get(key) { return this.pairs.find(p => p[0] === String(key))?.[1] ?? null; }
        getAll(key) { return this.pairs.filter(p => p[0] === String(key)).map(p => p[1]); }
        has(key) { return this.get(key) !== null; }
        delete(key) { this.pairs = this.pairs.filter(p => p[0] !== String(key)); }
        set(key, value) {
            const first = this.pairs.findIndex(p => p[0] === String(key));
            this.delete(key);
            this.pairs.splice(first < 0 ? this.pairs.length : first, 0, [String(key), String(value)]);
        }
        *entries() { for (const [k, v] of this.pairs) yield [k, v]; }
        *keys() { for (const [k] of this.pairs) yield k; }
        *values() { for (const [, v] of this.pairs) yield v; }
        [Symbol.iterator]() { return this.entries(); }
        forEach(fn, that) { for (const [k, v] of this.pairs) fn.call(that, v, k, this); }
    }
    class FormData extends Pairs {
        constructor(form, submitter) {
            super();
            if (form === undefined) return;
            if (form.tagName !== "FORM") throw new TypeError("expected a form");
            for (const field of form.querySelectorAll("input,textarea,select,button")) {
                const type = field.type.toLowerCase();
                if (field.disabled || !field.name || ["file","reset","button","image"].includes(type)) continue;
                if ((field.tagName === "BUTTON" || type === "submit") && field !== submitter) continue;
                if ((type === "checkbox" || type === "radio") && !field.checked) continue;
                this.append(field.name, field.value);
            }
        }
    }
    class URLSearchParams extends Pairs {
        constructor(input = "") {
            super();
            if (typeof input === "string")
                this.pairs = invoke("parseQuery", -1, input.replace(/^\?/, ""));
            else if (input != null) {
                for (const pair of input[Symbol.iterator] ? input : Object.entries(input)) {
                    const parts = Array.from(pair);
                    if (parts.length !== 2) throw new TypeError("expected a key and value");
                    this.append(...parts);
                }
            }
        }
        get size() { return this.pairs.length; }
        sort() { this.pairs.sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0); }
        toString() {
            const encode = s => encodeURIComponent(s).replace(/%20/g, "+")
                .replace(/[!'()~]/g, c => "%" + c.charCodeAt(0).toString(16).toUpperCase());
            return this.pairs.map(([k, v]) => encode(k) + "=" + encode(v)).join("&");
        }
    }
    for (const prop of ["id", "href", "src", "alt", "name", "type", "className", "lang", "dir", "title"]) {
        const attr = prop === "className" ? "class" : prop;
        Object.defineProperty(Element.prototype, prop, {
            get() { return this.getAttribute(attr) ?? ""; },
            set(v) { this.setAttribute(attr, v); }
        });
    }
    for (const attr of ["checked", "disabled", "hidden", "selected", "required"]) {
        Object.defineProperty(Element.prototype, attr, {
            get() { return this.hasAttribute(attr); },
            set(v) { if (v) this.setAttribute(attr,""); else this.removeAttribute(attr); }
        });
    }
    class Document extends Parent {
        get cookie() { return invoke("getCookie"); }
        set cookie(value) { invoke("setCookie", -1, value); }
        createElement(name) { return node(invoke("create", -1, name)); }
        getElementById(id) { return node(invoke("byId", -1, id)); }
        get body() { return this.querySelector("body"); }
        get head() { return this.querySelector("head"); }
        get documentElement() { return this.querySelector("html"); }
        get dir() { return this.documentElement.dir; }
        set dir(value) { this.documentElement.dir = value; }
        get forms() { return this.querySelectorAll("form"); }
        get title() { return this.querySelector("title")?.textContent || ""; }
        set title(v) { (this.querySelector("title") || this.head.appendChild(this.createElement("title"))).textContent = v; }
    }
    const document = new Document(-1);
    // This headless engine exposes image elements as DOM data only.
    function Image(width, height) {
        const image = document.createElement("img");
        if (width !== undefined) image.setAttribute("width", width);
        if (height !== undefined) image.setAttribute("height", height);
        return image;
    }
    document.readyState = "loading";
    document.URL = pageURL;
    document.referrer = "";
    document.activeElement = document.body;
    const windowEvents = new EventTarget();
    function storage(index) {
        return {
            getItem(key) { return invoke("getItem", index, key); },
            setItem(key, value) { invoke("setItem", index, key, value); },
            removeItem(key) { invoke("removeItem", index, key); },
            clear() { invoke("clear", index); },
            get length() { return invoke("length", index); }
        };
    }

    let next = 0, navigation = null, tasks = [];
    const pending = new Map();
    function enqueue(task, callback) {
        if (pending.size >= 128 || tasks.length >= 128) throw new Error("task limit exceeded");
        task.id = ++next;
        pending.set(next, callback);
        tasks.push(task);
        return next;
    }
    function setTimeout(fn, delay, ...args) {
        if (typeof fn !== "function") throw new TypeError("expected function");
        return enqueue({delay:Math.min(2147483647,Math.max(0,Math.trunc(Number(delay) || 0)))}, () => fn(...args));
    }
    function fetch(url, options = {}) {
        return new Promise((resolve, reject) => {
            const method = String(options.method || "GET").toUpperCase();
            if (!["GET","POST"].includes(method)) throw new TypeError("unsupported method");
            if (options.body instanceof FormData) throw new TypeError("multipart forms unavailable");
            const encoding = options.body instanceof URLSearchParams ? "application/x-www-form-urlencoded" : "";
            const request = {url:String(url), post:method === "POST", body:String(options.body ?? ""),
                content_type:String(options.headers?.["Content-Type"] || options.headers?.["content-type"] || encoding)};
            enqueue({request}, result => {
                if (result.error) return reject(new TypeError(result.error));
                const {url, status, body} = result;
                resolve({url, status, ok:status >= 200 && status < 300,
                    text:async () => body, json:async () => parse(body)});
            });
        });
    }
    class XMLHttpRequest extends EventTarget {
        constructor() { super(); this.readyState = 0; this.status = 0; this.responseText = ""; this.headers = {}; }
        open(method, url, async = true) {
            if (!async) throw new Error("synchronous XHR unavailable");
            this.method = method; this.url = url; this.readyState = 1;
            this.dispatchEvent(new Event("readystatechange"));
        }
        setRequestHeader(key, value) { this.headers[key] = value; }
        send(body) {
            fetch(this.url,{method:this.method, headers:this.headers, body}).then(async response => {
                this.responseText = await response.text();
                this.response = this.responseType === "json" ? parse(this.responseText) : this.responseText;
                this.status = response.status;
                this.finish("load");
            }, () => this.finish("error"));
        }
        finish(event) {
            this.readyState = 4;
            for (const name of ["readystatechange", event, "loadend"]) this.dispatchEvent(new Event(name));
        }
    }
    function emitInput(el) {
        for (const name of ["input","change"]) el.dispatchEvent(new Event(name, {bubbles:true}));
    }
    const location = Object.freeze({...parse(locationJSON), toString:() => pageURL});
    document.location = location;
    Object.assign(globalThis, {
        window:globalThis, self:globalThis, document, location, Element, Event, EventTarget, Image,
        navigator:Object.freeze({language, languages:Object.freeze([language]), userAgent:"DashDOM"}),
        addEventListener:windowEvents.addEventListener.bind(windowEvents),
        removeEventListener:windowEvents.removeEventListener.bind(windowEvents),
        localStorage:storage(0), sessionStorage:storage(1), fetch, XMLHttpRequest, FormData, URLSearchParams,
        setTimeout, clearTimeout:id => pending.delete(id),
        console:{log(){},warn(){},error(){},info(){},debug(){}}
    });
    return message => {
        const event = parse(message);
        if (event.type === "ready") {
            document.readyState = "interactive";
            document.dispatchEvent(new Event("DOMContentLoaded"));
            document.readyState = "complete";
            windowEvents.dispatchEvent(new Event("load"));
            if (typeof globalThis.onload === "function") globalThis.onload(new Event("load"));
        } else if (event.type === "task") {
            const callback = pending.get(event.id);
            pending.delete(event.id);
            callback?.(event);
        } else if (event.type === "fill" || event.type === "click") {
            const el = node(event.index);
            if (!el.isConnected) return "element reference is stale";
            if (el.disabled) return "control is disabled";
            if (event.type === "click") el.click();
            else {
                if (!["INPUT","TEXTAREA","SELECT"].includes(el.tagName) ||
                    el.hasAttribute("readonly") || (el.tagName === "INPUT" &&
                    ["file","button","submit","checkbox","radio","hidden"].includes(el.type.toLowerCase())))
                    return "expected an editable field";
                if (el.tagName === "SELECT" && !el.querySelectorAll("option").some(o => !o.disabled && o.value === event.value))
                    return "select option unavailable";
                el.value = event.value;
                emitInput(el);
            }
        } else if (event.type === "flush") {
            const output = stringify({tasks,navigation});
            tasks = [];
            navigation = null;
            return output;
        }
        return "";
    };
}
