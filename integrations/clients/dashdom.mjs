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

export class DashDOM {
  #id = 0;
  #pending = new Map();
  #saved = new Map();
  #child;
  #closed;
  #idle;

  static async open(binary = "dashdom", {
    allowPrivateNetwork = false, httpsOnly = false, allowOrigins,
    profileDir, profileOrigin, persistKeys = []
  } = {}) {
    // The npm entry point subclasses the client to supply its native path.
    // Keep the standalone module's detached open() call working too.
    const browser = new (this ?? DashDOM)();
    if (typeof httpsOnly !== "boolean" || typeof allowPrivateNetwork !== "boolean")
      throw new TypeError("Expected boolean network options");
    const args = allowPrivateNetwork === true ? ["--allow-private-network"] : [];
    if (httpsOnly) args.push("--https-only");
    if (allowOrigins !== undefined) {
      if (!Array.isArray(allowOrigins) || !allowOrigins.length || allowOrigins.length > 64)
        throw new TypeError("Expected 1 to 64 HTTP(S) origins");
      for (const origin of allowOrigins) args.push("--allow-origin=" + originArgument(origin));
    }
    if (profileDir !== undefined || profileOrigin !== undefined || persistKeys.length) {
      if (!profileDir || !profileOrigin || !Array.isArray(persistKeys) || !persistKeys.length)
        throw new TypeError("Expected a profile directory, origin and storage keys");
      args.push("--profile-dir", profileDir, "--profile-origin", profileOrigin);
      for (const key of persistKeys) args.push("--persist-key", tabName(key));
    }
    args.push("mcp");
    const child = browser.#child = spawn(binary, args, {
      stdio: ["pipe", "pipe", "inherit"], windowsHide: true, shell: false
    });
    const fail = error => {
      for (const waiter of browser.#pending.values()) waiter.reject(error);
      browser.#pending.clear();
    };
    browser.#closed = new Promise(resolve => child.once("close", () => {
      fail(new DashDOMError("DashDOM exited before replying"));
      resolve();
    }));
    child.on("error", fail);
    child.stdin.on("error", fail);
    const lines = createInterface({input: child.stdout, crlfDelay: Infinity});
    lines.on("line", line => {
      try {
        const msg = JSON.parse(line);
        if (!("id" in msg) && msg.method?.startsWith("notifications/")) return;
        const waiter = browser.#pending.get(msg.id);
        if (msg.jsonrpc !== "2.0" || !waiter) throw new DashDOMError("Mismatched MCP response");
        browser.#pending.delete(msg.id);
        if (msg.error) waiter.reject(new DashDOMError(msg.error.message));
        else waiter.resolve(msg.result);
      } catch (error) {
        fail(error);
        child.kill();
      }
    });
    try {
      const protocolVersion = "2025-11-25";
      const info = await browser.#request("initialize", {
        protocolVersion, capabilities: {}, clientInfo: {name: "dashdom-node", version: "1.0"}
      });
      if (info.protocolVersion !== protocolVersion) throw new DashDOMError("Unsupported MCP protocol");
      browser.#send({method: "notifications/initialized"});
      const {tools} = await browser.#request("tools/list", {});
      const schema = tools.find(tool => tool.name === "dashdom_navigate").inputSchema;
      // Expose the same startup replies as the Python client without re-querying.
      browser.serverInfo = info;
      browser.tools = tools;
      browser.view = JSON.stringify(schema).includes('"overview"') ? "overview" : "text";
      browser.#idle = "idle_ms" in schema.properties;
      return browser;
    } catch (error) {
      await browser.close();
      throw error;
    }
  }

  #send(message) {
    if (!this.#child.stdin.writable) throw new DashDOMError("DashDOM is closed");
    this.#child.stdin.write(JSON.stringify({jsonrpc: "2.0", ...message}) + "\n");
  }

  #request(method, params) {
    const id = ++this.#id;
    const timeout = setTimeout(() => this.#child.kill(), 70000);
    return new Promise((resolve, reject) => {
      this.#pending.set(id, {resolve, reject});
      this.#send({id, method, params});
    }).finally(() => {
      clearTimeout(timeout);
      this.#pending.delete(id);
    });
  }

  tab(name = "default") {
    tabName(name);
    const call = async (tool, args = {}) => {
      if ("session_id" in args) throw new TypeError("Use tab(name) to choose the session");
      if ("idle_ms" in args && !this.#idle)
        throw new DashDOMError("This binary does not support idle_ms");
      const reply = await this.#request("tools/call", {
        name: tool, arguments: {...args, session_id: name}
      });
      const result = reply.structuredContent ?? {};
      if (reply.isError) throw new DashDOMError(result.error ?? "DashDOM tool failed", result.diagnostic);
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
    return {
      name, call,
      read: (url, options = {}) => call("dashdom_navigate", {view: this.view, ...options, url}),
      workflow: (url, selector, options = {}) => call("dashdom_workflow", {...options, url, selector}),
      network: (options = {}) => call("dashdom_network", options),
      click: (role, label, options = {}) => call("dashdom_click", {...options, target: {role, name: label}}),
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
    this.#child.stdin.end();
    const timeout = setTimeout(() => this.#child.kill(), 3000);
    try { await this.#closed; } finally { clearTimeout(timeout); }
  }
}
