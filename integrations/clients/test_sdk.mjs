// A disposable stdio peer checks launch policy and protocol without any network.
import assert from "node:assert/strict";
import childProcess from "node:child_process";
import {syncBuiltinESMExports} from "node:module";
import {dirname, join} from "node:path";
import {fileURLToPath} from "node:url";

const packaged = process.argv[2] === "--package";
const defaultBinary = packaged ? join(dirname(fileURLToPath(import.meta.url)),
  "node_modules", "dashdom", "native", process.platform + "-" + process.arch,
  process.platform === "win32" ? "dashdom.exe" : "dashdom") : "dashdom";
const peer = String.raw`
  const lines = require("node:readline").createInterface({input: process.stdin});
  lines.on("line", line => {
    const {id, method, params} = JSON.parse(line);
    if (!id) return;
    let result;
    if (method === "initialize") result = {
      protocolVersion: params.protocolVersion, serverInfo: {name: "offline", version: "1.0"},
      capabilities: {tools: {}}
    };
    else if (method === "tools/list") result = {tools: [
      {name: "dashdom_navigate", inputSchema: {properties: {view: {enum: ["overview"]}}}},
      {name: "fixture_extension", description: "Extra metadata", inputSchema: {type: "object"}}
    ]};
    else result = {structuredContent: params.arguments};
    console.log(JSON.stringify({jsonrpc: "2.0", id, result}));
  });
`;

const launches = [];
const spawn = childProcess.spawn;
childProcess.spawn = (binary, args, options) => {
  assert.equal(options.shell, false);
  launches.push({binary, args});
  return spawn(process.execPath, ["-e", peer], options);
};
syncBuiltinESMExports();
const {DashDOM, DashDOMError} = await import(packaged ? "dashdom" : "./dashdom.mjs");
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
