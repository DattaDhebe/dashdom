// Verify two isolated tabs through an independent MCP client on a loopback fixture.
import assert from "node:assert/strict";
import { once } from "node:events";
import { createServer } from "node:http";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { call, withBrowser } from "../../examples/mcp-client/client.mjs";

const [python, binary] = process.argv.slice(2);
if (!python || !binary) throw new Error("Supply the Python interpreter and DashDOM executable");
const server = createServer((_, reply) => {
  reply.setHeader("Content-Type", "text/html; charset=UTF-8");
  reply.setHeader("Content-Security-Policy", "default-src 'none'; script-src 'nonce-Live'");
  reply.end(`<!doctype html>
    <main><h1>Waiting</h1><label>Station<input></label><button>Go</button></main>
    <script nonce="Live">
      document.querySelector("button").onclick = () => {
        document.querySelector("h1").textContent = document.querySelector("input").value;
      };
    </script>`);
});
server.listen(0, "127.0.0.1");
await once(server, "listening");

try {
  const url = "http://127.0.0.1:" + server.address().port;
  const broker = fileURLToPath(new URL("serve.py", import.meta.url));
  await withBrowser(python, async client => {
    const { tools } = await client.listTools();
    assert.ok(tools.some(tool => tool.name === "dashdom_extract" && tool.inputSchema.properties.locator));
    const tab = (session_id, name, args = {}) =>
      call(client, "dashdom_" + name, { ...args, session_id });
    const heading = async name =>
      (await tab(name, "extract", { selector: "h1", locator: true })).elements[0].text;
    const first = await tab("first", "navigate", { url });
    const second = await tab("second", "navigate", { url });
    assert.notEqual(first.revision, second.revision);
    await tab("first", "fill", { target: { role: "textbox", name: "Station" }, value: "Kyoto" });
    await tab("first", "click", { target: { role: "button", name: "Go" } });
    assert.equal(await heading("first"), "Kyoto");
    assert.equal(await heading("second"), "Waiting");
    await tab("first", "close_session");
    assert.equal(await heading("second"), "Waiting");
    console.log("Verified two workers, a nonce-protected form and independent session cleanup");
  }, ["-B", broker, "--dashdom", resolve(binary), "--allow-private-network"]);
} finally {
  server.close();
}
