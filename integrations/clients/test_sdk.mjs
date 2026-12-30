// In-memory streams exercise launch policy, MCP framing and shutdown offline.
import assert from "node:assert/strict";
import childProcess from "node:child_process";
import {EventEmitter} from "node:events";
import {syncBuiltinESMExports} from "node:module";
import {dirname, join} from "node:path";
import {PassThrough, Writable} from "node:stream";
import {fileURLToPath} from "node:url";

const packaged = process.argv[2] === "--package";
const defaultBinary = packaged ? join(dirname(fileURLToPath(import.meta.url)),
  "node_modules", "dashdom", "native", process.platform + "-" + process.arch,
  process.platform === "win32" ? "dashdom.exe" : "dashdom") : "dashdom";

function reply(method, params, reader) {
  if (method === "initialize") return {
    protocolVersion: params.protocolVersion, serverInfo: {name: reader ? readerName : "offline", version: "1.0"},
    capabilities: {tools: {}}
  };
  if (method === "tools/list") return reader ? advertised : {tools: [
    {name: "dashdom_navigate", inputSchema: {properties: {view: {enum: ["overview"]}}}},
    {name: "fixture_extension", description: "Extra metadata", inputSchema: {type: "object"}},
    ...actionTools
  ]};
  assert.equal(method, "tools/call");
  if (!reader && ["dashdom_click", "dashdom_text"].includes(params.name)) {
    calls.push(params);
    if (outcomes.length) return outcomes.shift();
  }
  if (reader) reads.push(params);
  if (reader && params.arguments.query === "fail") return {
    isError: true, structuredContent: {error: "Reader failed", diagnostic: {code: "limit"}}
  };
  if (reader && params.arguments.query === "missing") return {};
  return {structuredContent: params.arguments};
}

const launches = [];
const active = new Set();
const reads = [];
const actionTools = [], calls = [], outcomes = [];
const lostReply = Symbol("worker exited without replying");
const schema = {
  type: "object", required: ["url"], additionalProperties: false,
  properties: {url: {}, format: {}, language: {}, offset: {}, limit: {}, index: {}, query: {}, selector: {}}
};
const tool = {name: "dashdom_read", inputSchema: schema, annotations: {readOnlyHint: true, destructiveHint: false}};
const onlyReader = {tools: [tool]};
let readerName = "dashdom-reader";
let advertised = onlyReader;
childProcess.spawn = (binary, args, options) => {
  assert.equal(options.shell, false);
  launches.push({binary, args});
  const reader = args.includes("reader");
  const child = new EventEmitter();
  child.stdout = new PassThrough();
  child.stdin = new Writable({
    write(data, encoding, done) {
      const {id, method, params} = JSON.parse(data);
      if (id) {
        const result = reply(method, params, reader);
        if (result === lostReply) queueMicrotask(() => child.emit("close"));
        else queueMicrotask(() => child.stdout.write(JSON.stringify({jsonrpc: "2.0", id, result}) + "\n"));
      }
      done();
    },
    final(done) {
      child.stdout.end();
      done();
      queueMicrotask(() => child.emit("close"));
    }
  });
  active.add(child);
  child.once("close", () => active.delete(child));
  return child;
};
syncBuiltinESMExports();
const {DashDOM, DashDOMError, readPage} = await import(packaged ? "dashdom" : "./dashdom.mjs");
assert.ok(new DashDOMError("test") instanceof Error);
const diagnostic = code => error => error instanceof DashDOMError && error.diagnostic?.code === code;

const origins = ["https://example.invalid", "https://second.invalid:9443/"];
for (const allowOrigins of [[], origins[0], Array(65).fill(origins[0]), [undefined],
  ["https://user@example.invalid"], ["https://example.invalid/path"], ["--https-only"],
  ["https://example.invalid/.."], ["https://example.invalid?"], ["https://*.invalid"],
  ["https://example.invalid:0"], ["https://example.invalid\na"]]) {
  await assert.rejects(DashDOM.open(undefined, {allowOrigins}), TypeError);
}
await assert.rejects(DashDOM.open(undefined, {httpsOnly: "true"}), TypeError);
await assert.rejects(DashDOM.open(undefined, {allowPrivateNetwork: 1}), TypeError);
assert.deepEqual(launches, []);

const browser = await DashDOM.open();
try {
  assert.ok(browser instanceof DashDOM);
  assert.deepEqual(launches.pop(), {binary: defaultBinary, args: ["mcp"]});
  assert.deepEqual(browser.serverInfo, {
    protocolVersion: "2025-11-25", serverInfo: {name: "offline", version: "1.0"}, capabilities: {tools: {}}
  });
  assert.deepEqual(browser.tools.map(tool => tool.name), ["dashdom_navigate", "fixture_extension"]);
  assert.equal(browser.tools[1].description, "Extra metadata");
  assert.deepEqual(browser.tools[0].inputSchema.properties.view.enum, ["overview"]);
  const [one, two] = await Promise.all([browser.tab("one").read(origins[0]), browser.tab("two").close()]);
  assert.deepEqual(one, {url: origins[0], view: "overview", session_id: "one"});
  assert.deepEqual(two, {session_id: "two"});
  const article = await browser.tab("one").read(origins[0], {view: undefined});
  assert.equal(article.view, "overview");
  await assert.rejects(browser.tab().clickOnce("submit", "button", "Pay", {revision: 1}),
    diagnostic("unsupported_revision"));
  assert.deepEqual(calls, []);
} finally {
  await browser.close();
}
const binary = "custom executable";
actionTools.push({name: "dashdom_click", inputSchema: {properties: {target: {}}}});
const scoped = await DashDOM.open(binary, {
  httpsOnly: true, allowOrigins: origins, profileDir: "my profile", profileOrigin: origins[0], persistKeys: ["theme"]
});
try {
  assert.deepEqual(launches.pop(), {binary, args: [
    "--https-only", "--allow-origin=" + origins[0], "--allow-origin=" + origins[1],
    "--profile-dir", "my profile", "--profile-origin", origins[0], "--persist-key", "theme", "mcp"
  ]});
  // A legacy worker can still click, but cannot promise revision checks.
  await assert.rejects(scoped.tab().clickOnce("submit", "button", "Pay", {revision: 1}),
    diagnostic("unsupported_revision"));
  assert.deepEqual(calls, []);
  await scoped.tab().click("button", "Pay");
  assert.deepEqual(calls.splice(0), [{name: "dashdom_click",
    arguments: {session_id: "default", target: {role: "button", name: "Pay"}}}]);
} finally {
  await scoped.close();
  actionTools.pop();
}
const local = await DashDOM.open(undefined, {allowPrivateNetwork: true, allowOrigins: ["http://127.0.0.1:8000"]});
try {
  assert.deepEqual(launches.pop(), {binary: defaultBinary,
    args: ["--allow-private-network", "--allow-origin=http://127.0.0.1:8000", "mcp"]});
} finally {
  await local.close();
}

const url = origins[0] + "/schedule";
actionTools.push({name: "dashdom_text"}, {name: "dashdom_click", inputSchema: {
  properties: {revision: {type: ["integer", "null"]}}
}});
const stale = {isError: true, structuredContent: {error: "Changed", diagnostic: {code: "stale_reference"}}};
const session = await DashDOM.open();
launches.pop();
try {
  const tab = session.tab("one");
  for (const fields of [null, [], {query: " "}, {query: "é".repeat(513)}, {query: "long", limit: 3},
    {limit: 0}, {limit: 4001}, {limit: 0.5}, {offset: -1}, {offset: 1}, {offset: 2 ** 53, revision: 9},
    {revision: null}, {revision: 0}, {revision: false}, {revision: 2 ** 53}, {session_id: "two"}]) {
    await assert.rejects(tab.textWindow(fields), TypeError);
  }
  assert.deepEqual(calls, []);
  const first = {url, revision: 4, text: "Old", offset: 0, total: 3, next_offset: null, match_offset: null};
  outcomes.push({structuredContent: first});
  assert.deepEqual(await tab.textWindow(), {restarted: false, page: first});
  assert.deepEqual(calls.pop(), {name: "dashdom_text", arguments: {session_id: "one", limit: 4000, offset: 0}});
  const next = {...first, text: "ld", offset: 1};
  outcomes.push({structuredContent: next});
  assert.deepEqual(await tab.textWindow({offset: 1, revision: 4}), {restarted: false, page: next});
  assert.deepEqual(calls.pop().arguments, {session_id: "one", offset: 1, limit: 4000, revision: 4});

  const query = "🍵   x";
  const updated = {...first, text: "🍵 x", revision: 5, match_offset: 0};
  const pinned = Object.freeze({query, limit: 3, offset: 1, revision: 4});
  outcomes.push(stale, {structuredContent: updated});
  assert.deepEqual(await tab.textWindow(pinned), {restarted: true, page: updated});
  assert.deepEqual(calls.splice(0), [
    {name: "dashdom_text", arguments: {session_id: "one", ...pinned}},
    {name: "dashdom_text", arguments: {session_id: "one", query, limit: 3, offset: 0}}
  ]);
  for (const [fields, replies, expected] of [
    [{}, [stale], diagnostic("stale_reference")],
    [pinned, [stale, stale], diagnostic("stale_reference")],
    [pinned, [{isError: true, structuredContent: {error: "stale_reference"}}], /stale_reference/],
    [pinned, [{isError: true, structuredContent: {diagnostic: {code: "timeout"}}}], diagnostic("timeout")],
    [pinned, [{structuredContent: updated}], diagnostic("revision_mismatch")],
    [pinned, [{structuredContent: {}}], diagnostic("revision_mismatch")]
  ]) {
    outcomes.push(...replies);
    await assert.rejects(tab.textWindow(fields), expected);
    assert.equal(calls.splice(0).length, replies.length);
  }

  const opts = {revision: 5};
  for (const fields of [undefined, {}, null, {revision: true}, {revision: 0}, {revision: -1},
    {revision: 1.5}, {revision: 2 ** 53}, {...opts, view: "invalid"}, {...opts, capture_popup: true}]) {
    await assert.rejects(tab.clickOnce("submit", "button", "Pay", fields), TypeError);
  }
  for (const id of ["", "a".repeat(129), "a/b", 3])
    await assert.rejects(tab.clickOnce(id, "button", "Pay", opts), TypeError);
  for (const [role, label] of [["unknown", "Pay"], ["button", " "], ["button", "é".repeat(513)]])
    await assert.rejects(tab.clickOnce("submit", role, label, opts), TypeError);
  assert.deepEqual(calls, []);
  const pending = tab.clickOnce("submit", "button", "Pay", opts);
  await assert.rejects(session.tab("two").clickOnce("submit", "button", "Pay", opts), diagnostic("duplicate_action"));
  await pending;
  await tab.close();
  await assert.rejects(session.tab("one").clickOnce("submit", "link", "New", opts), diagnostic("duplicate_action"));
  assert.deepEqual(calls.splice(0), [{name: "dashdom_click", arguments: {
    session_id: "one", target: {role: "button", name: "Pay"}, revision: 5, view: "overview"
  }}]);
  outcomes.push(stale);
  await assert.rejects(tab.clickOnce("old", "button", "Pay", {...opts, view: "text"}), diagnostic("stale_reference"));
  await assert.rejects(tab.clickOnce("old", "button", "Pay", opts), diagnostic("duplicate_action"));
  assert.equal(calls.length, 1);
  assert.equal(calls.pop().arguments.view, "text");
  for (let i = 0; i < 1022; ++i) await tab.clickOnce("item-" + i, "button", "Pay", opts);
  await assert.rejects(tab.clickOnce("last", "button", "Pay", opts), diagnostic("action_limit"));
  await assert.rejects(tab.clickOnce("submit", "button", "Pay", opts), diagnostic("duplicate_action"));
  assert.equal(calls.splice(0).length, 1022);
} finally {
  await session.close();
}

// A separate browser has its own ID set. An uncertain outcome still consumes the ID.
const disconnected = await DashDOM.open();
launches.pop();
try {
  const send = () => disconnected.tab().clickOnce("submit", "button", "Pay", {revision: 1});
  outcomes.push(lostReply);
  await assert.rejects(send(), /exited before replying/);
  await assert.rejects(send(), diagnostic("duplicate_action"));
  assert.equal(calls.length, 1);
  assert.equal(outcomes.length, 0);
} finally {
  await disconnected.close();
}

for (const fields of [{url}, {javascript: true}, {session_id: "two"}, {allowPrivateNetwork: true},
  {binary}, {allowOrigins: origins}, {httpsOnly: true}, null, [], {index: 0}, {offset: 2 ** 53},
  {format: "table", query: "name"}, {format: "article", selector: "h1"}, {format: "table", index: -1},
  {format: "article", limit: 21}, {limit: 4001}, {limit: true}, {offset: null}, {language: "fr\n"},
  {selector: "日".repeat(342)}, {query: "long", limit: 3}]) {
  await assert.rejects(readPage(url, fields), TypeError);
}
await assert.rejects(readPage("not-a-url"), TypeError);
for (const options of [{query: "Search"}, {profileDir: "prefs"}, {allowOrigins: []},
  {allowPrivateNetwork: "yes"}, null, []]) {
  await assert.rejects(readPage(url, {}, options), TypeError);
}
assert.deepEqual(launches, []);
const defaults = {url, format: "page", offset: 0};
assert.deepEqual(await readPage(url), defaults);
assert.deepEqual(launches.pop(), {binary: defaultBinary, args: ["mcp", "--access", "reader"]});
assert.equal(active.size, 0);
const fields = {format: "table", index: 1, language: "fr", offset: 3, limit: 5};
const policy = {binary, httpsOnly: true, allowOrigins: [origins[0]], allowPrivateNetwork: true};
assert.deepEqual(await readPage(url, fields, policy), {url, ...fields});
assert.deepEqual(launches.pop(), {binary, args: [
  "--allow-private-network", "--https-only", "--allow-origin=" + origins[0], "mcp", "--access", "reader"
]});
assert.deepEqual(reads, [
  {name: "dashdom_read", arguments: defaults},
  {name: "dashdom_read", arguments: {url, ...fields}}
]);
assert.equal(active.size, 0);
await assert.rejects(readPage(url, {query: "fail"}), error =>
  error instanceof DashDOMError && error.diagnostic.code === "limit");
await assert.rejects(readPage(url, {query: "missing"}), /Missing structured reader/);
assert.equal(active.size, 0);
assert.equal(reads.length, 4);
readerName = "other";
await assert.rejects(readPage(url), /only dashdom_read/);
readerName = "dashdom-reader";
const other = {name: "dashdom_navigate"};
const changed = {...schema, properties: {...schema.properties, javascript: {}}};
for (const list of [{tools: []}, {tools: [other]}, {tools: [...onlyReader.tools, other]},
  {...onlyReader, nextCursor: "more"}, {tools: [{...tool, inputSchema: changed}]},
  {tools: [{...tool, annotations: {readOnlyHint: false, destructiveHint: false}}]}]) {
  advertised = list;
  await assert.rejects(readPage(url), DashDOMError);
  assert.equal(active.size, 0);
  assert.equal(reads.length, 4);
}

// Drive deadlines without sleeping. A peer can ignore EOF, accept SIGTERM
// without exiting, or leave pipes open after the final signal.
function peer({exitOn = "SIGKILL", stallInit = false} = {}) {
  const child = new EventEmitter();
  child.stdout = new PassThrough();
  child.frames = [];
  child.signals = [];
  child.ends = child.releases = 0;
  child.unref = () => child.releases++;
  child.kill = signal => {
    child.killed = true;
    child.signals.push(signal);
    if (signal === exitOn) child.emit("close");
    return true;
  };
  child.stdin = new Writable({
    write(data, encoding, done) {
      const frame = JSON.parse(data);
      child.frames.push(frame);
      if (!stallInit && ["initialize", "tools/list"].includes(frame.method)) {
        const result = reply(frame.method, frame.params, false);
        queueMicrotask(() => child.stdout.write(JSON.stringify({jsonrpc: "2.0", id: frame.id, result}) + "\n"));
      }
      done();
    },
    final(done) {
      child.ends++;
      if (exitOn === "EOF") child.emit("close");
      done();
    }
  });
  childProcess.spawn = () => child;
  syncBuiltinESMExports();
  return child;
}

const timers = new Map();
const fire = async ms => {
  const [timer, delay] = timers.entries().next().value ?? [];
  assert.equal(delay, ms);
  timers.delete(timer);
  timer();
  await new Promise(resolve => setImmediate(resolve));
};
const transport = code => error => diagnostic(code)(error) &&
  error.diagnostic.stage === "transport" && Boolean(error.diagnostic.hint);
const {setTimeout, clearTimeout} = globalThis;
globalThis.setTimeout = (callback, ms) => {
  timers.set(callback, ms);
  return callback;
};
globalThis.clearTimeout = callback => timers.delete(callback);
try {
  const clean = peer({exitOn: "EOF"});
  const closing = await DashDOM.open();
  const inflight = assert.rejects(closing.tab().network(), transport("transport_closed"));
  await Promise.all([closing.close(), closing.close(), inflight]);
  await assert.rejects(closing.tab().network(), transport("transport_closed"));
  assert.equal(clean.ends, 1);
  assert.deepEqual(clean.signals, []);
  assert.equal(clean.frames.length, 4);
  assert.equal(timers.size, 0);

  const reentrant = peer({exitOn: "EOF"});
  const nested = await DashDOM.open();
  const data = {toJSON() { void nested.close(); return 1; }};
  await assert.rejects(nested.tab().call("fixture_extension", {data}), transport("transport_closed"));
  await nested.close();
  assert.equal(reentrant.frames.length, 3);
  assert.equal(timers.size, 0);

  const slow = peer();
  const timed = await DashDOM.open();
  const pending = Promise.all([
    assert.rejects(timed.tab("one").textWindow({revision: 1}), transport("transport_timeout")),
    assert.rejects(timed.tab("two").click("button", "Check"), transport("transport_timeout"))
  ]);
  await fire(70000);
  await pending;
  assert.deepEqual(slow.signals, ["SIGTERM"]);
  const cleanup = Promise.all([timed.close(), timed.close()]);
  slow.stdout.write(JSON.stringify({jsonrpc: "2.0", id: slow.frames.at(-1).id, result: {}}) + "\n");
  await assert.rejects(timed.tab().network(), transport("transport_timeout"));
  await fire(500);
  await cleanup;
  assert.deepEqual(slow.signals, ["SIGTERM", "SIGKILL"]);
  assert.deepEqual(slow.frames.filter(f => f.method === "tools/call").map(f => f.params.name),
    ["dashdom_text", "dashdom_click"]);
  assert.equal(timers.size, 0);

  const stuck = peer({exitOn: null});
  const unresponsive = await DashDOM.open();
  const stopped = assert.rejects(unresponsive.close(), transport("transport_error"));
  await assert.rejects(unresponsive.tab().network(), transport("transport_closed"));
  assert.equal(stuck.ends, 1);
  assert.deepEqual(stuck.signals, []);
  await fire(3000);
  await fire(500);
  await fire(500);
  await stopped;
  await assert.rejects(unresponsive.close(), transport("transport_error"));
  assert.deepEqual(stuck.signals, ["SIGTERM", "SIGKILL"]);
  assert.equal(stuck.releases, 1);
  assert.ok(stuck.stdin.destroyed && stuck.stdout.destroyed);
  assert.equal(stuck.frames.length, 3);
  assert.equal(timers.size, 0);
  stuck.emit("exit", 0, null);
  await unresponsive.close(); // Late confirmation, without dispatching another signal.
  assert.equal(stuck.signals.length, 2);

  // An inherited stdout pipe can prevent close even after process exit.
  for (const exited of [
    child => child.emit("exit", 0, null),
    child => { child.exitCode = 0; },
    child => { child.signalCode = "SIGTERM"; }
  ]) {
    const inherited = peer({exitOn: null});
    const done = (await DashDOM.open()).close();
    exited(inherited);
    await fire(3000);
    await done;
    assert.deepEqual(inherited.signals, []);
    assert.equal(inherited.releases, 1);
    assert.ok(inherited.stdout.destroyed);
    assert.equal(timers.size, 0);
  }

  for (const interrupt of [
    child => child.stdout.write("invalid reply\n"),
    child => child.stdin.emit("error", new Error("broken pipe")),
    child => child.stdout.end()
  ]) {
    const broken = peer({exitOn: "SIGTERM"});
    const interrupted = await DashDOM.open();
    const request = assert.rejects(interrupted.tab().network(), transport("transport_error"));
    interrupt(broken);
    await request;
    await assert.rejects(interrupted.tab().network(), transport("transport_error"));
    await interrupted.close();
    assert.deepEqual(broken.signals, ["SIGTERM"]);
    assert.equal(broken.frames.length, 4);
    assert.equal(timers.size, 0);
  }

  // Automatic cleanup cannot mask an earlier error, even if no exit follows.
  const hung = peer({stallInit: true, exitOn: null});
  const once = assert.rejects(readPage(url), transport("transport_timeout"));
  await fire(70000);
  await fire(500);
  await fire(500);
  await once;
  assert.deepEqual(hung.signals, ["SIGTERM", "SIGKILL"]);
  assert.deepEqual(hung.frames.map(frame => frame.method), ["initialize"]);
  assert.equal(timers.size, 0);

  const old = peer({stallInit: true, exitOn: null});
  const opening = assert.rejects(DashDOM.open(), /Unsupported MCP protocol/);
  old.stdout.write(JSON.stringify({jsonrpc: "2.0", id: 1, result: {protocolVersion: "old"}}) + "\n");
  await new Promise(resolve => setImmediate(resolve));
  await fire(3000);
  await fire(500);
  await fire(500);
  await opening;
  assert.equal(old.frames.length, 1);
  assert.equal(timers.size, 0);

  // A successful one-shot read still requires a confirmed disposal.
  const retained = peer({stallInit: true, exitOn: null});
  const result = assert.rejects(readPage(url), transport("transport_error"));
  for (const reply of [
    {protocolVersion: "2025-11-25", serverInfo: {name: "dashdom-reader"}},
    onlyReader, {structuredContent: {text: "done"}}
  ]) {
    const id = retained.frames.at(-1).id;
    retained.stdout.write(JSON.stringify({jsonrpc: "2.0", id, result: reply}) + "\n");
    await new Promise(resolve => setImmediate(resolve));
  }
  assert.equal(retained.frames.at(-1).params.name, "dashdom_read");
  await fire(3000);
  await fire(500);
  await fire(500);
  await result;
  assert.equal(timers.size, 0);

  const orphan = peer({exitOn: null});
  const abandoned = await DashDOM.open();
  orphan.stdout.write("invalid reply\n");
  await fire(500);
  await fire(500);
  // The unobserved automatic cleanup must not have produced an unhandled rejection.
  await assert.rejects(abandoned.close(), transport("transport_error"));
  assert.equal(timers.size, 0);
} finally {
  globalThis.setTimeout = setTimeout;
  globalThis.clearTimeout = clearTimeout;
}
