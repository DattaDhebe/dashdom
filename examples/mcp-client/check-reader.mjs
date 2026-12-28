// node examples/mcp-client/check-reader.mjs path/to/dashdom
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { createServer } from "node:http";
import { readFile, realpath } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { call, withBrowser } from "./client.mjs";
import { publishBrowser } from "../../integrations/dashdom-reader/lib/browser.mjs";
import { serve } from "../../integrations/dashdom-reader/lib/stdio.mjs";

const binary = await realpath(process.argv[2]);
const self = fileURLToPath(import.meta.url);
const entry = fileURLToPath(new URL("../../integrations/dashdom-reader/server.mjs", import.meta.url));

// Only this fixture launches a development build against loopback. The
// shipped server has neither a private-network setting nor an executable override.
if (process.argv[3] === "fixture") {
  await serve(async () => spawn(binary,
    process.argv[4] === "loopback" ? ["--allow-private-network", "mcp"] : ["mcp"],
    { windowsHide: true, stdio: ["pipe", "pipe", "ignore"] }));
} else {
  // Simulate Windows sharing violations without touching a real browser cache.
  const controller = new AbortController();
  const locked = Object.assign(new Error("locked"), { code: "EPERM" });
  let attempts = 0;
  const missing = self + ".not-an-install";
  await publishBrowser("", missing, controller.signal, async () => {
    if (++attempts < 3) throw locked;
  });
  assert.equal(attempts, 3);
  await assert.rejects(publishBrowser("", missing, controller.signal, async () => {
    attempts++;
    throw new Error("permanent error");
  }), /permanent error/);
  assert.equal(attempts, 4);
  await assert.rejects(publishBrowser("", missing, controller.signal, async () => {
    attempts++;
    controller.abort();
    throw locked;
  }), { name: "AbortError" });
  assert.equal(attempts, 5);

  await withBrowser(process.execPath, async client => {
    const { tools } = await client.listTools();
    assert.deepEqual(tools.map(t => t.name), ["dashdom_read"]);
    assert.equal(tools[0].annotations.readOnlyHint, true);
    assert.equal(tools[0].annotations.openWorldHint, true);
    assert.equal(tools[0].annotations.destructiveHint, false);
    await assert.rejects(call(client, "dashdom_click"), /only dashdom_read/i);
    for (const args of [
      { url: "file:///tmp" }, { url: "https://user@example.com" },
      { url: "https://example.com/?access_token=sample" },
      { url: "https://example.com/", javascript: true },
      { url: "https://example.com/", selector: " " },
      { url: "https://example.com/", query: " " },
      { url: "https://example.com/", query: "東京", limit: 1 },
      { url: "https://example.com/", offset: -1 },
      { url: "https://example.com/", limit: 4001 },
      { url: "https://example.com/", format: "unknown" },
      { url: "https://example.com/", format: "article", limit: 21 },
      { url: "https://example.com/", format: "article", query: "ignored" },
      { url: "https://example.com/", format: "table", selector: "td" },
      { url: "https://example.com/", format: "table", index: -1 },
      { url: "https://example.com/", format: "page", index: 1 },
    ]) {
      const result = await client.callTool({ name: "dashdom_read", arguments: args });
      assert.equal(result.isError, true);
    }
  }, [entry]);

  const practice = await readFile(new URL("../../docs/reading.html", import.meta.url));
  const requests = [];
  const server = createServer((req, res) => {
    requests.push([req.method, req.url, req.headers.cookie, req.headers["accept-language"]]);
    res.writeHead(req.url === "/gone" ? 404 : 200, {
      "Content-Type": "text/html; charset=utf-8",
      "Set-Cookie": "demo=1; Path=/",
      Connection: "close",
    });
    if (req.url === "/practice") return res.end(practice);
    if (req.url === "/guide") {
      res.end(`<!doctype html><html lang="ja"><title>Trains</title>
        <nav>Menu</nav><main><article><h1>列車</h1>
        <p>See <a href="/details">時刻表</a></p><p>${"a".repeat(1001)}</p>
        <table><caption>行先</caption><tr><th>駅</th><th>発</th></tr>
        <tr><td>東<b>京</b></td><td>09:15</td></tr><tr><td>大阪</td><td>10:05</td></tr>
        </table><table><tr><td>Second</td></tr></table>
        <script>fetch('/side-effect')</script></article></main></html>`);
      return;
    }
    res.end(`<!doctype html><html lang="ja"><title>Routes</title>
      <h1>東京</h1><h2>Trains</h2><p class="time">09:15</p>
      <a href="/details">Station</a><input value="do-not-return">
      <script>fetch('/side-effect',{method:'POST'})</script>
      <p>${"a".repeat(4500)} 🚆 目的地 東京 目的地 大阪</p></html>`);
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const url = "http://127.0.0.1:" + server.address().port + "/";
  try {
    await withBrowser(process.execPath, async client => {
      await assert.rejects(call(client, "dashdom_read", { url }), /could not read/i);
      assert.deepEqual(requests, []);
    }, [self, binary, "fixture"]);
    await withBrowser(process.execPath, async client => {
      const read = args => call(client, "dashdom_read", { url, language: "ja-JP", ...args });
      const page = await read({ selector: ".time" });
      assert.deepEqual([page.url, page.status, page.title, page.lang], [url, 200, "Routes", "ja"]);
      assert.match(page.text, /東京/);
      assert.deepEqual(page.headings.map(h => h.text), ["東京", "Trains"]);
      assert.deepEqual(page.links, [{ tag: "a", text: "Station", href: url + "details" }]);
      assert.deepEqual(page.matches, [{ tag: "p", text: "09:15" }]);
      assert.ok(page.limited.includes("text"));
      assert.doesNotMatch(JSON.stringify(page), /do-not-return|side-effect/);
      assert.deepEqual(requests, [["GET", "/", undefined, "ja-JP"]]);
      await assert.rejects(read({ url: url + "gone" }), /HTTP 404/);
      assert.deepEqual(requests[1], ["GET", "/gone", undefined, "ja-JP"]);
      const second = await read({});
      assert.equal(second.matches, undefined);
      assert.deepEqual(requests[2], ["GET", "/", undefined, "ja-JP"]);
      assert.equal(second.next_offset, 4000);
      const tail = await read({ offset: second.next_offset });
      assert.equal(tail.offset, 4000);
      assert.equal(tail.next_offset, null);
      assert.equal([...(second.text + tail.text)].length, second.total);
      assert.ok(!tail.limited.includes("text"));
      const query = "目的地";
      const match = await read({ query, limit: 12 });
      assert.ok(match.match_offset > 4000);
      assert.match(match.text, /目的地 東京/);
      assert.ok(match.next_offset > match.match_offset);
      const last = await read({ query, offset: match.next_offset, limit: 9 });
      assert.equal(last.match_offset, match.next_offset);
      assert.equal(last.next_offset, null);
      assert.match(last.text, /目的地 大阪$/);
      const absent = await read({ query: "do-not-return" });
      assert.equal(absent.text, "");
      assert.equal(absent.match_offset, null);
      assert.equal(absent.next_offset, null);
      await assert.rejects(read({ offset: second.total + 1 }), /offset/i);
      assert.deepEqual(requests.slice(3), Array(5).fill(["GET", "/", undefined, "ja-JP"]));
      const guide = options => read({ url: url + "guide", ...options });
      const article = await guide({ format: "article", limit: 2 });
      assert.equal(article.title, "Trains");
      assert.equal(article.root, "article");
      assert.equal(article.revision, undefined);
      assert.deepEqual(article.blocks.map(b => b.tag), ["h1", "p"]);
      assert.deepEqual(article.blocks[1].links, [{ text: "時刻表", href: url + "details" }]);
      assert.equal(article.next_offset, 2);
      assert.deepEqual(article.limited, ["blocks"]);
      const end = await guide({ format: "article", offset: article.next_offset });
      assert.equal(end.blocks[0].truncated, true);
      assert.deepEqual(end.limited, ["content"]);
      const table = await guide({ format: "table", limit: 1 });
      assert.equal(table.table_count, 2);
      assert.equal(table.caption, "行先");
      assert.deepEqual(table.columns, ["駅", "発"]);
      assert.deepEqual(table.rows, [["東京", "09:15"]]);
      assert.deepEqual(table.limited, ["rows"]);
      const rest = await guide({ format: "table", offset: table.next_offset });
      assert.deepEqual(rest.rows, [["大阪", "10:05"]]);
      assert.equal(rest.next_offset, null);
      const other = await guide({ format: "table", index: 1 });
      assert.deepEqual(other.rows, [["Second"]]);
      await assert.rejects(guide({ format: "table", index: 2 }), /no visible html table/i);
      assert.deepEqual(requests.slice(8), Array(6).fill(["GET", "/guide", undefined, "ja-JP"]));

      // Solve the published challenge from the article and schedule alone.
      const exercise = format => read({ url: url + "practice", format, language: "en" });
      const rule = await exercise("article");
      const prose = rule.blocks.map(block => block.text).join(" ");
      assert.doesNotMatch(prose, /G24/);
      const transfer = Number(prose.match(/at least (\d+) minutes/)[1]);
      const minutes = time => {
        const [h, m] = time.split(":").map(Number);
        return h * 60 + m;
      };
      const cutoff = minutes(prose.match(/(\d\d:\d\d) ferry/)[1]) - transfer;
      const timetable = await exercise("table");
      assert.deepEqual(timetable.columns, ["Train", "Weekday / Departs", "Weekday / Arrives", "Platform"]);
      const eligible = timetable.rows.filter(row => minutes(row[2]) <= cutoff);
      eligible.sort((a, b) => minutes(b[1]) - minutes(a[1]));
      assert.deepEqual(eligible[0], ["G24", "08:15", "08:45", "3"]);
      assert.deepEqual(requests.slice(14), Array(2).fill(["GET", "/practice", undefined, "en"]));
    }, [self, binary, "fixture", "loopback"]);
  } finally {
    server.close();
  }
  console.log("Verified page reads, search, article and table paging, timetable exercise, fresh tabs and network policy.");
}
