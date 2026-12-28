// Exercise the packaged browser through the official MCP SDK, without a model.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { once } from "node:events";
import { readFile, realpath } from "node:fs/promises";
import { createServer } from "node:http";
import { promisify } from "node:util";
import { call, withBrowser } from "./client.mjs";

if (!process.argv[2]) throw new Error("Supply the path to the DashDOM executable");
const command = await realpath(process.argv[2]);
const exercise = await readFile(new URL("../../docs/booking.html", import.meta.url));
const routes = await readFile(new URL("../../docs/routes.html", import.meta.url));
const timetable = await readFile(new URL("../../docs/routes.js", import.meta.url));
const stations = await readFile(new URL("../../docs/stops.js", import.meta.url));
const passage = "🌏".repeat(4300) + " 東京の時刻表 09:15";
const requests = [];
const submissions = [];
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
  } else if (request.url === "/routes.html" || request.url === "/routes.html?lang=es") {
    response.end(routes);
  } else if (request.url === "/routes.js" || request.url === "/stops.js") {
    response.setHeader("Content-Type", "text/javascript; charset=utf-8");
    response.end(request.url === "/routes.js" ? timetable : stations);
  } else if (request.url.startsWith("/booking.html?")) {
    response.end(exercise);
  } else if (request.url === "/keyboard") {
    response.end(`<!doctype html><html lang="ja"><form method="post" action="/reserve">
      <label>駅 <input name="station" value="東京"></label>
      <label><input type="radio" name="service" value="local" checked>普通</label>
      <label><input type="radio" name="service" value="express">急行</label>
      <button type="submit" name="action" value="book">予約</button>
    </form></html>`);
  } else if (request.url === "/reserve") {
    let body = "";
    request.setEncoding("utf8");
    request.on("data", chunk => { body += chunk; });
    request.on("end", () => {
      submissions.push(body);
      response.end("<!doctype html><p>予約完了</p>");
    });
  } else if (request.url === "/guide") {
    response.end(`<!doctype html><html lang="fr"><nav>Menu</nav>
      <article><h1>Départs</h1><p>Consultez <a href="/plan">le plan</a></p>
      <table><caption>Horaires</caption>
      <tr><th>Ville</th><th>Heure</th></tr>
      <tr><td>Montréal</td><td>10:15</td></tr><tr><td>Québec</td><td>14:00</td></tr>
      </table></article></html>`);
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
  let supportsText, supportsContent, supportsPress, supportsSelect;
  // Normal configuration must leave private destinations blocked.
  await withBrowser(command, async client => {
    const { tools } = await client.listTools();
    const expected = [
      "navigate", "snapshot", "controls", "changes", "extract", "fill", "click",
      "click_link", "wait", "go_back", "go_forward", "close_page", "close_session",
    ];
    // Keep historical archives testable while requiring keyboard support from v0.4.
    supportsPress = !/^0\.[1-3]\.\d+$/.test(client.getServerVersion()?.version)
      || tools.some(t => t.name === "dashdom_press");
    if (supportsPress) expected.push("press");
    supportsSelect = !/^0\.[1-4]\.\d+$/.test(client.getServerVersion()?.version)
      || tools.some(t => t.name === "dashdom_select");
    if (supportsSelect) expected.push("select");
    for (const name of expected) {
      const tool = tools.find(t => t.name === "dashdom_" + name);
      assert.equal(tool?.inputSchema.type, "object", name);
    }
    // The published v0.1.0 archives predate long-page reading.
    const text = tools.find(t => t.name === "dashdom_text");
    supportsText = Boolean(text);
    const content = tools.filter(t => ["dashdom_article", "dashdom_table"].includes(t.name));
    supportsContent = content.length > 0;
    if (supportsContent) {
      assert.equal(content.length, 2);
      for (const t of content) {
        assert.equal(t.annotations.readOnlyHint, true);
        assert.equal(t.annotations.openWorldHint, false);
      }
    }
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

  if (supportsContent) {
    const guide = url + "guide";
    const launch = async (...args) => JSON.parse((await promisify(execFile)(command, [
      "--allow-private-network", "navigate", guide, "--no-js", ...args,
    ], { timeout: 10000 })).stdout);
    const story = await launch("--article");
    const schedule = await launch("--table", "0", "--offset", "1", "--limit", "1");
    assert.equal(story.root, "article");
    assert.deepEqual(story.blocks.map(block => block.tag), ["h1", "p"]);
    assert.equal(story.blocks[1].links[0].href, url + "plan");
    assert.equal(schedule.caption, "Horaires");
    assert.deepEqual(schedule.columns, ["Ville", "Heure"]);
    assert.deepEqual(schedule.rows, [["Québec", "14:00"]]);
    await withBrowser(command, async client => {
      const { revision } = await call(client, "dashdom_navigate", { url: guide, view: "summary" });
      const article = await call(client, "dashdom_article", { revision });
      const table = await call(client, "dashdom_table", { revision, limit: 1 });
      const tail = await call(client, "dashdom_table", { revision, offset: table.next_offset });
      assert.deepEqual(article.blocks, story.blocks);
      assert.deepEqual(table.rows, [["Montréal", "10:15"]]);
      assert.deepEqual(tail.rows, schedule.rows);
      assert.equal(tail.next_offset, null);
    }, ["--allow-private-network", "mcp"]);
    assert.deepEqual(requests.splice(0), Array(3).fill(["GET", "/guide"]));
    console.log("Verified headings, links, table headers and row paging in the CLI and MCP");
  }

  if (supportsSelect) {
    await withBrowser(command, async client => {
      for (const [path, name, search, platform, empty] of [
        ["routes.html", "Route features", "Find trains", "Platform 3", "No search yet."],
        ["routes.html?lang=es", "Servicios de la ruta", "Buscar trenes", "Andén 3", "Aún no hay búsquedas."],
      ]) {
        const target = { role: "listbox", name };
        const start = await call(client, "dashdom_navigate", { url: url + path });
        const list = async () => (await call(client, "dashdom_controls", target)).controls[0];
        const result = async () => (await call(client, "dashdom_extract", {
          selector: "#result", text_only: true,
        })).texts[0];
        const initial = await list();
        assert.equal(initial.multiple, true);
        assert.equal(initial.selected_count, 0);
        const selected = await call(client, "dashdom_select", {
          target, revision: start.revision, values: ["step-free", "bike"], view: "summary",
        });
        assert.equal((await list()).selected_count, 2);
        const found = await call(client, "dashdom_click", {
          target: { role: "button", name: search }, revision: selected.revision,
        });
        assert.deepEqual(new URL(found.url).searchParams.getAll("features"), ["bike", "step-free"]);
        const expected = "G24 · 08:15 → 08:45 · " + platform;
        assert.equal(await result(), expected);
        const back = await call(client, "dashdom_go_back");
        assert.equal(back.url, start.url);
        assert.equal(await result(), empty);
        assert.equal((await list()).selected_count, 0);
        const next = await call(client, "dashdom_go_forward");
        assert.equal(next.url, found.url);
        assert.equal(await result(), expected);
        const restored = await list();
        assert.equal(restored.reference, initial.reference);
        assert.equal(restored.selected_count, 2);
        assert.deepEqual(requests.splice(0), [["GET", "/" + path], ["GET", "/routes.js"]]);
        const stops = path.includes("lang=es") ? "Ver paradas" : "Show stops";
        for (let i = 0; i < 2; i++) {
          await call(client, "dashdom_click", {target: {role: "button", name: stops}});
          await call(client, "dashdom_wait", {selector: "#stops", text: "River Square", timeout_ms: 3000});
        }
        assert.deepEqual(requests.splice(0), [["GET", "/stops.js"]]);
      }
    }, ["--allow-private-network", "mcp"]);
    console.log("Verified module imports, multi-select and in-page traversal in English and Spanish");
  }

  if (supportsPress) {
    await withBrowser(command, async client => {
      const start = await call(client, "dashdom_navigate", { url: url + "keyboard" });
      const press = (key, args) => call(client, "dashdom_press", { key, ...args });
      async function focused(page, name, checked) {
        const { controls, revision } = await call(client, "dashdom_controls");
        assert.equal(revision, page.revision);
        const radios = controls.filter(c => c.role === "radio");
        assert.deepEqual(radios.map(c => c.name), ["普通", "急行"]);
        assert.deepEqual(radios.map(c => c.checked), checked);
        const active = controls.filter(c => c.focused);
        assert.deepEqual(active.map(c => c.name), [name]);
        return { element_ref: active[0].reference, revision };
      }
      const tab = await press("Tab", { target: { role: "textbox", name: "駅" }, revision: start.revision });
      const first = await focused(tab, "普通", [true, false]);
      const second = await focused(await press("ArrowRight", first), "急行", [false, true]);
      const submit = await focused(await press("Tab", second), "予約", [false, true]);
      const confirmation = await press("Enter", submit);
      assert.equal(confirmation.url, url + "reserve");
      assert.equal(confirmation.text, "予約完了");
    }, ["--allow-private-network", "mcp"]);
    assert.deepEqual(requests.splice(0), [["GET", "/keyboard"], ["POST", "/reserve"]]);
    assert.deepEqual(submissions, ["station=%E6%9D%B1%E4%BA%AC&service=express&action=book"]);
    console.log("Verified keyboard focus, radio selection and one form POST through MCP");
    await withBrowser(command, async client => {
      for (const [lang, field, seat, count] of [
        ["en", "Passenger nickname", "Window", "Submissions"],
        ["es", "Apodo del pasajero", "Ventana", "Envíos"],
      ]) {
        const path = "booking.html?lang=" + lang;
        const target = { role: "textbox", name: field };
        const page = await call(client, "dashdom_navigate", { url: url + path });
        const name = await call(client, "dashdom_fill", { target, value: "Mira", revision: page.revision });
        const tab = await call(client, "dashdom_press", { target, key: "Tab", revision: name.revision });
        const choice = await call(client, "dashdom_click", {
          target: { role: "radio", name: seat }, revision: tab.revision,
        });
        await call(client, "dashdom_press", { target, key: "Enter", revision: choice.revision });
        const result = await call(client, "dashdom_extract", { selector: "#receipt", text_only: true });
        assert.deepEqual(result.texts, [`G24 · Mira · ${seat} · ${count}: 1`]);
        assert.deepEqual(requests.splice(0), [["GET", "/" + path]]);
      }
    }, ["--allow-private-network", "mcp"]);
    console.log("Verified both languages of the seat exercise with no outbound submission");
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
