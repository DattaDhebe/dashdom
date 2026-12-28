// Exercise the packaged browser through the official MCP SDK, without a model.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { once } from "node:events";
import { realpath } from "node:fs/promises";
import { createServer } from "node:http";
import { promisify } from "node:util";
import { call, withBrowser } from "./client.mjs";

if (!process.argv[2]) throw new Error("Supply the path to the DashDOM executable");
const command = await realpath(process.argv[2]);
const passage = "🌏".repeat(4300) + " 東京の時刻表 09:15";
const requests = [];
const server = createServer((request, response) => {
  requests.push([request.method, request.url]);
  response.setHeader("Connection", "close");
  response.setHeader("Content-Type", "text/html; charset=utf-8");
  if (request.url === "/") {
    response.end(`<!doctype html><html lang="ja"><title>City</title>
      <form action="/find"><label for="city">都市</label>
      <input id="city" name="q"><button>検索</button></form></html>`);
  } else if (request.url === "/article") {
    response.end(`<!doctype html><html lang="ja"><p>${passage}</p></html>`);
  } else if (request.url === "/find?q=%E6%9D%B1%E4%BA%AC") {
    response.end(`<!doctype html><output></output><script>
      setTimeout(() => {
        const out = document.querySelector("output");
        out.textContent = "東京";
        out.id = "ready";
      }, 10);
    </script>`);
  } else {
    response.writeHead(404).end();
  }
});
server.listen(0, "127.0.0.1");
await once(server, "listening");
const url = `http://127.0.0.1:${server.address().port}/`;

try {
  let supportsText;
  // Normal configuration must leave private destinations blocked.
  await withBrowser(command, async client => {
    const { tools } = await client.listTools();
    const expected = [
      "navigate", "snapshot", "controls", "changes", "extract", "fill", "click",
      "click_link", "wait", "go_back", "go_forward", "close_page", "close_session",
    ];
    for (const name of expected) {
      const tool = tools.find(t => t.name === "dashdom_" + name);
      assert.equal(tool?.inputSchema.type, "object", name);
    }
    // The published v0.1.0 archives predate long-page reading.
    const text = tools.find(t => t.name === "dashdom_text");
    supportsText = Boolean(text);
    if (supportsText) {
      assert.equal(text.annotations.readOnlyHint, true);
      assert.equal(text.annotations.openWorldHint, false);
    }
    console.log(`Negotiated MCP ${client.getNegotiatedProtocolVersion()}, found ${tools.length} tools`);
    await assert.rejects(call(client, "dashdom_navigate", { url }), /blocked/i);
    assert.deepEqual(requests, []);
  });

  // Only the local fixture checks use the private network flag.
  const { stdout } = await promisify(execFile)(command, [
    "--allow-private-network", "navigate", url, "--no-js", "--extract", "title",
  ], { timeout: 10000 });
  const page = JSON.parse(stdout);
  assert.equal(page.url, url);
  assert.equal(page.elements[0].text, "City");
  assert.deepEqual(requests.splice(0), [["GET", "/"]]);
  console.log("Verified one-shot CLI JSON extraction");

  if (supportsText) {
    const article = url + "article";
    const { stdout } = await promisify(execFile)(command, [
      "--allow-private-network", "navigate", article, "--no-js", "--find", "時刻表", "--limit", "18",
    ], { timeout: 10000 });
    const result = JSON.parse(stdout);
    assert.equal(result.match_offset, 4304);
    assert.equal(result.total, [...passage].length);
    assert.match(result.text, /東京の時刻表 09:15/);
    await withBrowser(command, async client => {
      const initial = await call(client, "dashdom_navigate", { url: article, javascript: false });
      assert.equal(initial.text, "🌏".repeat(4000) + "…");
      const first = await call(client, "dashdom_text", { revision: initial.revision });
      const rest = await call(client, "dashdom_text", { offset: first.next_offset, revision: first.revision });
      assert.equal(first.text + rest.text, passage);
      assert.equal(rest.next_offset, null);
      const found = await call(client, "dashdom_text", { query: "時刻表", limit: 18 });
      assert.equal(found.text, result.text);
      assert.equal(found.match_offset, result.match_offset);
    }, ["--allow-private-network", "mcp"]);
    assert.deepEqual(requests.splice(0), [["GET", "/article"], ["GET", "/article"]]);
    console.log("Verified Unicode paging and literal find through the CLI and MCP");
  }

  await withBrowser(command, async client => {
    const session_id = "fixture";
    const run = (name, args = {}) => call(client, "dashdom_" + name, { session_id, ...args });
    const start = await run("navigate", { url, view: "summary" });
    const field = { role: "textbox", name: "都市" };
    const { controls } = await run("controls", field);
    assert.equal(controls.length, 1);
    assert.equal(controls[0].name, field.name);
    const filled = await run("fill", {
      target: field, value: "東京", revision: start.revision, view: "summary",
    });
    await run("click", {
      target: { role: "button", name: "検索" }, revision: filled.revision, view: "summary",
    });
    await run("wait", { selector: "#ready", timeout_ms: 3000, view: "summary" });
    const answer = await run("extract", { selector: "#ready", text_only: true });
    assert.deepEqual(answer.texts, ["東京"]);
    assert.deepEqual(requests, [["GET", "/"], ["GET", "/find?q=%E6%9D%B1%E4%BA%AC"]]);
    assert.deepEqual(await run("close_session"), { session_id, closed: true });
    await assert.rejects(run("snapshot"), /no links or content/);
  }, ["--allow-private-network", "mcp"]);
  console.log("Verified default network policy, form, single submission, async result and session cleanup");
} finally {
  server.close();
}
