// Dependency-free Node.js client for a local DashDOM MCP process.
import {spawn} from "node:child_process";
import {open, writeFile} from "node:fs/promises";
import {createInterface} from "node:readline";

export class DashDOMError extends Error {
  constructor(message, diagnostic) {
    super(message);
    this.diagnostic = diagnostic;
  }
}

function tabName(name) {
  if (typeof name !== "string" || !/^[a-zA-Z0-9_.-]{1,128}$/.test(name))
    throw new TypeError("Invalid DashDOM tab name");
  return name;
}

function originArgument(value) {
  // Reject paths, userinfo and separators before URL parsing could discard
  // them. The native policy still checks the original string and destination.
  if (typeof value !== "string" || Buffer.byteLength(value) > 2048 ||
      !/^https?:\/\/[^\/\\@?#*%,\s\p{Cc}]+\/?$/iu.test(value) ||
      /:\/?$/.test(value) || new URL(value).port === "0")
    throw new TypeError("Expected an exact HTTP(S) origin");
  return value;
}

function entry(name, url, language, javascript) {
  if (typeof url !== "string" || url.length > 16384 || /[\x00-\x20\\]/.test(url))
    throw new TypeError("Invalid tab URL");
  const parsed = new URL(url);
  if (!["http:", "https:"].includes(parsed.protocol) || parsed.username || parsed.password ||
      !parsed.hostname || parsed.port === "0")
    throw new TypeError("Expected an HTTP(S) URL without credentials");
  if (typeof javascript !== "boolean" || typeof language !== "string" || language.length > 63 ||
      !/^[a-zA-Z]{1,8}(-[a-zA-Z0-9]{1,8})*$/.test(language))
    throw new TypeError("Invalid tab settings");
  parsed.search = parsed.hash = "";
  return {name: tabName(name), url: parsed.href, language, javascript};
}

function profile(data) {
  if (data?.version !== 1 || Object.keys(data).length !== 2 ||
      !Array.isArray(data.tabs) || data.tabs.length > 32)
    throw new TypeError("Invalid DashDOM profile");
  const names = new Set();
  for (const tab of data.tabs) {
    const clean = entry(tab.name, tab.url, tab.language, tab.javascript);
    if (Object.keys(tab).length !== 4 || clean.url !== tab.url || names.has(tab.name))
      throw new TypeError("Invalid or duplicate saved tab");
    names.add(tab.name);
  }
  return data.tabs;
}

function networkArgs({allowPrivateNetwork = false, httpsOnly = false, allowOrigins}) {
  if (typeof httpsOnly !== "boolean" || typeof allowPrivateNetwork !== "boolean")
    throw new TypeError("Expected boolean network options");
  const args = allowPrivateNetwork ? ["--allow-private-network"] : [];
  if (httpsOnly) args.push("--https-only");
  if (allowOrigins !== undefined) {
    if (!Array.isArray(allowOrigins) || !allowOrigins.length || allowOrigins.length > 64)
      throw new TypeError("Expected 1 to 64 HTTP(S) origins");
    for (const origin of allowOrigins) args.push("--allow-origin=" + originArgument(origin));
  }
  return args;
}

function transportError(code, message) {
  const hint = "Check the outcome of any pending action before opening a new browser.";
  return new DashDOMError(message, {code, stage: "transport", hint});
}

// The browser and the one-shot reader share only the MCP transport.
class Stdio {
  #id = 0;
  #pending = new Map();
  #child;
  #closed;
  #exited = false;
  #terminal;
  #shutdown;

  constructor(binary, args) {
    const child = this.#child = spawn(binary, args, {
      stdio: ["pipe", "pipe", "inherit"], windowsHide: true, shell: false
    });
    const exited = () => transportError("transport_error", "DashDOM exited before replying");
    child.once("exit", () => { this.#exited = true; });
    this.#closed = new Promise(resolve => child.once("close", () => {
      this.#exited = true;
      this.#rejectAll(exited());
      resolve(true);
    }));
    const fail = () => this.#stop(transportError("transport_error", "DashDOM MCP transport failed"));
    child.on("error", fail);
    child.stdin.on("error", fail);
    const lines = createInterface({input: child.stdout, crlfDelay: Infinity});
    lines.on("error", fail);
    lines.once("close", () => this.#stop(exited()));
    lines.on("line", line => {
      if (this.#terminal) return;
      try {
        const msg = JSON.parse(line);
        if (!("id" in msg) && msg.method?.startsWith("notifications/")) return;
        const waiter = this.#pending.get(msg.id);
        if (msg.jsonrpc !== "2.0" || !waiter) throw new DashDOMError("Mismatched MCP response");
        this.#pending.delete(msg.id);
        if (msg.error) waiter.reject(new DashDOMError(msg.error.message));
        else waiter.resolve(msg.result);
      } catch {
        this.#stop(transportError("transport_error", "Mismatched MCP response"));
      }
    });
  }

  #rejectAll(error) {
    if (this.#terminal) return;
    this.#terminal = error;
    for (const waiter of this.#pending.values()) waiter.reject(error);
    this.#pending.clear();
  }

  #stop(error, graceful = false) {
    if (!this.#terminal) {
      this.#rejectAll(error);
      // Event handlers start shutdown without awaiting it. Only an explicit
      // close should report a cleanup failure to the caller.
      this.#shutdown = this.#terminate(graceful).then(() => true, () => false);
    }
    return this.#shutdown ?? this.#closed;
  }

  #hasExited() {
    return this.#exited || this.#child.exitCode != null || this.#child.signalCode != null;
  }

  #waitForClose(ms) {
    let timer;
    const deadline = new Promise(resolve => { timer = setTimeout(() => resolve(false), ms); });
    return Promise.race([this.#closed, deadline]).finally(() => clearTimeout(timer));
  }

  async #terminate(graceful) {
    const child = this.#child;
    if (graceful) {
      try {
        child.stdin.end();
        if (await this.#waitForClose(3000)) return;
      } catch { /* A broken pipe still needs process cleanup. */ }
    }
    child.stdin.destroy();
    // A successful kill() only means the signal was sent. Unix peers can
    // ignore SIGTERM, and inherited pipes can outlive the child itself.
    for (const signal of ["SIGTERM", "SIGKILL"]) {
      if (this.#hasExited()) break;
      try { child.kill(signal); } catch { /* The child may have exited. */ }
      if (await this.#waitForClose(500)) return;
    }
    child.stdout.destroy();
    child.unref();
  }

  async initialize() {
    const protocolVersion = "2025-11-25";
    const info = await this.#request("initialize", {
      protocolVersion, capabilities: {}, clientInfo: {name: "dashdom-node", version: "1.0"}
    });
    if (info.protocolVersion !== protocolVersion) throw new DashDOMError("Unsupported MCP protocol");
    this.#send({method: "notifications/initialized"});
    const {tools, nextCursor} = await this.#request("tools/list", {});
    return {info, tools, nextCursor};
  }

  async call(name, args) {
    const reply = await this.#request("tools/call", {name, arguments: args});
    const content = reply?.structuredContent;
    if (name === "dashdom_read" && (!content || typeof content !== "object" || Array.isArray(content)))
      throw new DashDOMError("Missing structured reader response");
    const result = content ?? {};
    if (reply.isError) throw new DashDOMError(result.error ?? "DashDOM tool failed", result.diagnostic);
    return result;
  }

  async close() {
    const cleaned = await this.#stop(transportError("transport_closed", "DashDOM is closed"), true);
    if (!cleaned || !this.#hasExited())
      throw transportError("transport_error", "Could not confirm DashDOM process cleanup");
  }

  #send(message) {
    // Serialization may invoke a caller's toJSON, including a reentrant close.
    const line = JSON.stringify({jsonrpc: "2.0", ...message}) + "\n";
    if (this.#terminal) throw this.#terminal;
    if (this.#child.stdin.writable) {
      try {
        this.#child.stdin.write(line);
        return;
      } catch { /* Treat synchronous and asynchronous pipe failures alike. */ }
    }
    this.#stop(transportError("transport_error", "DashDOM MCP write failed"));
    throw this.#terminal;
  }

  #request(method, params) {
    if (this.#terminal) return Promise.reject(this.#terminal);
    const id = ++this.#id;
    const timeout = setTimeout(() => {
      this.#stop(transportError("transport_timeout", "DashDOM MCP timeout"));
    }, 70000);
    return new Promise((resolve, reject) => {
      this.#pending.set(id, {resolve, reject});
      this.#send({id, method, params});
    }).finally(() => {
      clearTimeout(timeout);
      this.#pending.delete(id);
    });
  }
}

const readerFields = ["format", "language", "offset", "limit", "index", "selector", "query"];

function optionKeys(value, allowed, message = "Expected reader fields and separate launch options") {
  if (!value || typeof value !== "object" || Array.isArray(value) ||
      Object.keys(value).some(key => !allowed.includes(key)))
    throw new TypeError(message);
}

function readerArguments(url, fields) {
  optionKeys(fields, readerFields);
  const {format = "page", language, offset = 0, limit, index, selector, query} = fields;
  if (typeof url !== "string" || !/^https?:\/\//i.test(url) || Buffer.byteLength(url) > 8192 ||
      !["page", "article", "table"].includes(format) || (format !== "table" && index !== undefined) ||
      (format !== "page" && (selector !== undefined || query !== undefined)))
    throw new TypeError("Invalid reader URL or format options");
  for (const position of [offset, index]) {
    if (position !== undefined && (!Number.isSafeInteger(position) || position < 0))
      throw new TypeError("Invalid reader offset or table index");
  }
  if (limit !== undefined && (!Number.isInteger(limit) || limit < 1 || limit > (format === "page" ? 4000 : 20)))
    throw new TypeError("Invalid reader limit");
  for (const value of [selector, query]) {
    if (value !== undefined && (typeof value !== "string" || !value.trim() || Buffer.byteLength(value) > 1024))
      throw new TypeError("Invalid reader selector or query");
  }
  if (query && [...query.trim().replace(/\s+/g, " ")].length > (limit ?? 4000))
    throw new TypeError("Reader query exceeds text limit");
  if (language !== undefined && (typeof language !== "string" || language.length > 63 ||
      !/^[a-zA-Z]{1,8}(-[a-zA-Z0-9]{1,8})*$/.test(language)))
    throw new TypeError("Invalid reader language");
  return {url, format, language, offset, limit, index, selector, query};
}

function checkReader({info, tools, nextCursor}) {
  if (info.serverInfo?.name !== "dashdom-reader" || !Array.isArray(tools) || tools.length !== 1 ||
      tools[0]?.name !== "dashdom_read" || nextCursor != null)
    throw new DashDOMError("Expected a native DashDOM reader with only dashdom_read");
  const {annotations, inputSchema: schema} = tools[0];
  const expected = ["url", ...readerFields];
  if (annotations?.readOnlyHint !== true || annotations.destructiveHint !== false ||
      schema?.type !== "object" || schema.additionalProperties !== false ||
      !Array.isArray(schema.required) || schema.required.length !== 1 || schema.required[0] !== "url" ||
      !schema.properties || Object.keys(schema.properties).length !== expected.length ||
      !expected.every(key => Object.hasOwn(schema.properties, key)))
    throw new DashDOMError("Unexpected dashdom_read contract");
}

export async function readPage(url, fields = {}, options = {}) {
  const args = readerArguments(url, fields);
  optionKeys(options, ["binary", "httpsOnly", "allowOrigins", "allowPrivateNetwork"]);
  const {binary = "dashdom"} = options;
  const client = new Stdio(binary, [...networkArgs(options), "mcp", "--access", "reader"]);
  let result;
  try {
    checkReader(await client.initialize());
    result = await client.call("dashdom_read", args);
  } catch (error) {
    await client.close().catch(() => {}); // Preserve the initialization or tool error.
    throw error;
  }
  await client.close();
  return result;
}

function checkRevision(revision) {
  if (!Number.isSafeInteger(revision) || revision < 1)
    throw new TypeError("Expected a positive safe integer revision");
}

async function textWindow(call, options) {
  optionKeys(options, ["query", "limit", "offset", "revision"], "Invalid text window options");
  const {query, limit = 4000, offset = 0, revision} = options;
  if (!Number.isSafeInteger(offset) || offset < 0 || !Number.isInteger(limit) || limit < 1 || limit > 4000)
    throw new TypeError("Expected a nonnegative offset and a limit from 1 to 4000");
  if (offset || revision !== undefined) checkRevision(revision);
  if (query !== undefined) {
    if (typeof query !== "string" || Buffer.byteLength(query) > 1024)
      throw new TypeError("Expected a text query of at most 1024 UTF-8 bytes");
    const normalized = query.split(/\p{White_Space}+/u).filter(Boolean).join(" ");
    if (!normalized || [...normalized].length > limit)
      throw new TypeError("Expected a nonempty query that fits the text limit");
  }
  try {
    const page = await call("dashdom_text", {query, limit, offset, revision});
    if (revision !== undefined && page.revision !== revision)
      throw interactionError("revision_mismatch", "Discard the text window. The worker returned a different revision.");
    return {restarted: false, page};
  } catch (error) {
    if (revision === undefined || !(error instanceof DashDOMError) ||
        error.diagnostic?.code !== "stale_reference") throw error;
    // Never append a new document's text to an earlier revision.
    const page = await call("dashdom_text", {query, limit, offset: 0});
    return {restarted: true, page};
  }
}

function interactionError(code, hint) {
  return new DashDOMError(hint, {code, stage: "interaction", hint});
}

export class DashDOM {
  #saved = new Map();
  #clickIds = new Set();
  #clickRevision;
  #client;
  #idle;

  static async open(binary = "dashdom", options = {}) {
    // The npm entry point subclasses the client to supply its native path.
    // Keep the standalone module's detached open() call working too.
    const browser = new (this ?? DashDOM)();
    const args = networkArgs(options);
    const {profileDir, profileOrigin, persistKeys = []} = options;
    if (profileDir !== undefined || profileOrigin !== undefined || persistKeys.length) {
      if (!profileDir || !profileOrigin || !Array.isArray(persistKeys) || !persistKeys.length)
        throw new TypeError("Expected a profile directory, origin and storage keys");
      args.push("--profile-dir", profileDir, "--profile-origin", profileOrigin);
      for (const key of persistKeys) args.push("--persist-key", tabName(key));
    }
    browser.#client = new Stdio(binary, [...args, "mcp"]);
    try {
      const {info, tools} = await browser.#client.initialize();
      const schema = tools.find(tool => tool.name === "dashdom_navigate").inputSchema;
      browser.serverInfo = info;
      browser.tools = tools;
      browser.view = JSON.stringify(schema).includes('"overview"') ? "overview" : "text";
      browser.#idle = "idle_ms" in schema.properties;
      const revision = tools.find(tool => tool.name === "dashdom_click")?.inputSchema?.properties?.revision;
      browser.#clickRevision = revision != null && typeof revision === "object" && !Array.isArray(revision);
      return browser;
    } catch (error) {
      await browser.close().catch(() => {}); // Preserve the initialization error.
      throw error;
    }
  }

  tab(name = "default") {
    tabName(name);
    const call = async (tool, args = {}) => {
      if ("session_id" in args) throw new TypeError("Use tab(name) to choose the session");
      if ("idle_ms" in args && !this.#idle)
        throw new DashDOMError("This binary does not support idle_ms");
      const result = await this.#client.call(tool, {...args, session_id: name});
      if (tool === "dashdom_close_session" || tool === "dashdom_close_page") {
        this.#saved.delete(name);
      } else if ("url" in result) {
        const navigation = tool === "dashdom_navigate" || tool === "dashdom_workflow";
        const settings = navigation ? args : this.#saved.get(name);
        this.#saved.set(name, entry(name, result.url, settings?.language ?? "en",
                                   settings?.javascript ?? true));
      }
      return result;
    };
    const click = (role, label, options = {}) =>
      call("dashdom_click", {...options, target: {role, name: label}});
    return {
      name, call,
      read: (url, options = {}) => {
        const args = {...options, url};
        if (args.view === undefined) args.view = this.view;
        return call("dashdom_navigate", args);
      },
      workflow: (url, selector, options = {}) => call("dashdom_workflow", {...options, url, selector}),
      network: (options = {}) => call("dashdom_network", options),
      textWindow: (options = {}) => textWindow(call, options),
      click,
      clickOnce: async (actionId, role, label, options) => {
        optionKeys(options, ["revision", "view"], "Expected click revision and optional view");
        const {revision, view = "overview"} = options;
        checkRevision(revision);
        if (typeof actionId !== "string" || !/^[a-zA-Z0-9_.-]{1,128}$/.test(actionId))
          throw new TypeError("Invalid DashDOM action ID");
        const roles = ["button", "link", "textbox", "combobox", "listbox", "checkbox", "radio"];
        if (typeof role !== "string" || !roles.includes(role.trim()) ||
            typeof label !== "string" || !label.trim() || Buffer.byteLength(label) > 1024)
          throw new TypeError("Expected a supported role and nonempty control name up to 1024 UTF-8 bytes");
        if (!["full", "summary", "text", "refs", "overview", "markdown"].includes(view))
          throw new TypeError("Invalid click view");
        if (!this.#clickRevision)
          throw interactionError("unsupported_revision", "Use a worker that supports revision checks for clicks.");
        if (this.#clickIds.has(actionId))
          throw interactionError("duplicate_action", "This click ID was already used. Check the page before proceeding.");
        if (this.#clickIds.size >= 1024)
          throw interactionError("action_limit", "This browser has reached its limit of 1024 click IDs.");
        // Reserve synchronously across all tabs. Losing the reply cannot release an ID.
        this.#clickIds.add(actionId);
        return click(role, label, {revision, view});
      },
      wait: (selector, options = {}) => call("dashdom_wait", {...options, selector}),
      close: () => call("dashdom_close_session")
    };
  }

  async saveProfile(path) {
    const data = {version: 1, tabs: [...this.#saved.values()]};
    await writeFile(path, JSON.stringify(data, null, 2), {flag: "wx", mode: 0o600});
  }

  async restoreProfile(path) {
    const file = await open(path, "r");
    let tabs;
    try {
      if ((await file.stat()).size > 1048576) throw new TypeError("Profile too large");
      tabs = profile(JSON.parse(await file.readFile("utf8")));
    } finally {
      await file.close();
    }
    const results = new Map();
    for (const {name, url, language, javascript} of tabs)
      results.set(name, await this.tab(name).read(url, {language, javascript}));
    return results;
  }

  async close() {
    await this.#client.close();
  }
}
