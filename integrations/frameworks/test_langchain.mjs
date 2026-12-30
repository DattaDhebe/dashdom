// Run with Node, optional framework dependencies and a matching local SDK.
import assert from "node:assert/strict";
import {once} from "node:events";
import {createServer} from "node:http";
import {resolve} from "node:path";

// Disable tracing before importing the framework. No model or API key is used.
for (const key of ["LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING",
  "LANGSMITH_TRACING_V2", "LANGCHAIN_VERBOSE"]) delete process.env[key];
process.env.OTEL_SDK_DISABLED = "true";
const {langchainTool} = await import("./langchain.mjs");
const {ToolInputParsingException} = await import("@langchain/core/tools");
const {z} = await import("zod");

const binary = process.argv[2] ? resolve(process.argv[2]) : undefined;
for (const allowOrigins of [undefined, [], [""], [null], "https://example.org", Array(65).fill("https://example.org")])
  assert.throws(() => langchainTool({allowOrigins}), TypeError);
for (const options of [{httpsOnly: 0}, {allowPrivateNetwork: "false"}, {binary: []}])
  assert.throws(() => langchainTool({allowOrigins: ["https://example.org"], ...options}), TypeError);

const servers = [];
const requests = [];
async function fixture(name, handler) {
  const server = createServer((request, response) => {
    requests.push([name, request.method, request.url]);
    handler(request, response);
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  servers.push(server);
  return "http://127.0.0.1:" + server.address().port;
}

try {
  const other = await fixture("other", (_, response) => response.end("out of scope"));
  const origin = await fixture("guide", (request, response) => {
    if (request.url === "/leave") {
      response.writeHead(302, {Location: other + "/redirected"}).end();
      return;
    }
    response.writeHead(200, {"Content-Type": "text/html; charset=utf-8"});
    response.end('<title>Schedule</title><h1>東京 → Kyoto</h1>' +
      '<script>document.querySelector("h1").textContent = "script ran"</script>');
  });
  const allowOrigins = [origin];
  const reader = langchainTool({allowOrigins, binary, httpsOnly: false, allowPrivateNetwork: true});
  allowOrigins[0] = other;
  assert.equal(reader.name, "dashdom_read");
  const schema = z.toJSONSchema(reader.schema);
  assert.deepEqual(Object.keys(schema.properties), ["url"]);
  assert.deepEqual(schema.required, ["url"]);
  assert.equal(schema.additionalProperties, false);
  const url = origin + "/board";
  for (const input of [{}, {url: 4}, {url, javascript: true}, {url, binary: "other"},
    {url, allowOrigins: [other]}, {url, allowPrivateNetwork: true}, {url, httpsOnly: false}])
    await assert.rejects(reader.invoke(input), ToolInputParsingException);
  assert.deepEqual(requests, []);

  const output = await reader.invoke({url});
  assert.equal(typeof output, "string");
  const page = JSON.parse(output);
  assert.equal(page.status, 200);
  assert.equal(page.url, url);
  assert.equal(page.title, "Schedule");
  assert.equal(page.headings[0].text, "東京 → Kyoto");
  assert.ok(page.text.includes("東京 → Kyoto"));
  assert.ok(!page.text.includes("script ran"));
  assert.deepEqual(requests, [["guide", "GET", "/board"]]);

  for (const target of [other + "/direct", origin + "/leave"])
    await assert.rejects(reader.invoke({url: target}), error => error.diagnostic?.code === "policy");
  assert.deepEqual(requests, [["guide", "GET", "/board"], ["guide", "GET", "/leave"]]);
  console.log("LangChain static read, URL-only schema and origin checks passed.");
} finally {
  await Promise.all(servers.map(server => new Promise(done => server.close(done))));
}
