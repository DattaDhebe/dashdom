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
    {name: "fixture_extension", description: "Extra metadata", inputSchema: {type: "object"}}
  ]};
  assert.equal(method, "tools/call");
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
        queueMicrotask(() => child.stdout.write(JSON.stringify({jsonrpc: "2.0", id, result}) + "\n"));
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
} finally {
  await browser.close();
}
const binary = "custom executable";
const scoped = await DashDOM.open(binary, {
  httpsOnly: true, allowOrigins: origins, profileDir: "my profile", profileOrigin: origins[0], persistKeys: ["theme"]
});
try {
  assert.deepEqual(launches.pop(), {binary, args: [
    "--https-only", "--allow-origin=" + origins[0], "--allow-origin=" + origins[1],
    "--profile-dir", "my profile", "--profile-origin", origins[0], "--persist-key", "theme", "mcp"
  ]});
} finally {
  await scoped.close();
}
const local = await DashDOM.open(undefined, {allowPrivateNetwork: true, allowOrigins: ["http://127.0.0.1:8000"]});
try {
  assert.deepEqual(launches.pop(), {binary: defaultBinary,
    args: ["--allow-private-network", "--allow-origin=http://127.0.0.1:8000", "mcp"]});
} finally {
  await local.close();
}

const url = origins[0] + "/schedule";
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
