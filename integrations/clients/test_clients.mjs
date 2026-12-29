// Launched by test_clients.py in an isolated temporary directory.
import assert from "node:assert/strict";
import {readFile, writeFile} from "node:fs/promises";
import {DashDOM} from "./dashdom.mjs";

async function live(binary, origin) {
  const browser = await DashDOM.open(binary, {allowPrivateNetwork: true});
  try {
    const pages = await browser.restoreProfile("live-python.json");
    assert.equal(pages.get("one").control_total, 2);
    const tab = browser.tab("one");
    await tab.wait("#status", {text: "ready"});
    await tab.call("dashdom_fill", {
      target: {role: "textbox", name: "Passenger"}, value: "private-node-input"
    });
    assert.match((await tab.click("button", "Choose")).text, /chosen/);
    const second = browser.tab("two");
    const page = await second.read(origin + "/b?token=private-node#private-node", {idle_ms: 100});
    assert.equal(page.control_total, 2);
    assert.match((await second.wait("#status", {text: "ready"})).text, /ready/);
    const stored = JSON.parse(await readFile("live-python.json", "utf8")).tabs.at(-1);
    assert.equal(stored.language, "fr");
    assert.equal(stored.javascript, false);
    const flow = browser.tab("workflow");
    const result = await flow.workflow(origin + "/search", "#status", {
      language: "ja", wait_selector: "#status", wait_text: "ready"
    });
    assert.deepEqual(result.texts, ["ready"]);
    assert.deepEqual((await flow.network()).events, []);
    await assert.rejects(tab.read(origin.replace("://", "://user:private-password@")));
    await browser.saveProfile("live-node.json");
    assert.doesNotMatch(await readFile("live-node.json", "utf8"), /private-/);
  } finally {
    await browser.close();
  }
}

if (process.argv[3]) await live(process.argv[2], process.argv[3]);
else await offline(process.argv[2]);

async function offline(binary) {
  const browser = await DashDOM.open(binary);
  try {
    const restored = await browser.restoreProfile("python.json");
    assert.equal(restored.get("research").args.javascript, false);
    const tab = browser.tab("two");
    const page = await tab.read("https://example.test/news?key=secret#secret", {idle_ms: 100});
    assert.equal(page.args.view, "overview");
    assert.equal(page.args.idle_ms, 100);
    assert.equal((await tab.click("button", "Save")).args.target.name, "Save");
    assert.equal((await tab.wait("h1")).args.selector, "h1");
    await assert.rejects(tab.call("dashdom_invalid"), e => e.diagnostic.code === "test");
    await assert.rejects(tab.call("dashdom_snapshot", {session_id: "research"}));
    await browser.saveProfile("node.json");
    const raw = await readFile("node.json", "utf8");
    assert.ok(!raw.includes("secret"));
    const data = JSON.parse(raw);
    data.tabs[0].url = "https://user:password@example.test/";
    await writeFile("bad.json", JSON.stringify(data));
    await assert.rejects(browser.restoreProfile("bad.json"));
    await assert.rejects(browser.saveProfile("node.json"));
    await tab.close();
  } finally {
    await browser.close();
  }
}
