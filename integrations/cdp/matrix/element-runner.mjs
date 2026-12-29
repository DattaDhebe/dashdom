// Playwright's public toMatchAriaSnapshot matcher requires a running test.
// Give it one temporary spec. Endpoint details stay out of arguments and logs.
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, isAbsolute, join, resolve } from "node:path";
import { spawnSync } from "node:child_process";
import { observe } from "./elements.mjs";

const load = createRequire(import.meta.url);

function testPackage() {
  const directory = process.env.DASHDOM_PLAYWRIGHT_TEST;
  if (!directory || !isAbsolute(directory)) return null;
  try {
    const { name, version } = load(join(directory, "package.json"));
    return name === "@playwright/test" && version === "1.66.1" ? directory : null;
  } catch {
    return null;
  }
}

async function run(payload) {
  if (payload.suite !== "elements") throw Error("Unexpected matrix suite");
  const directory = testPackage();
  if (!directory) {
    // Keep non-assertion observations when the matching test package is absent.
    return observe(load(payload.packageDir).chromium, payload.endpoint, payload.origin);
  }
  const root = resolve(tmpdir());
  const workspace = mkdtempSync(join(root, "dashdom-elements-"));
  const options = { flag: "wx", mode: 0o600 };
  try {
    const source = new URL("./elements.mjs", import.meta.url).href;
    const spec = [
      'const { test, chromium } = require(process.env.DASHDOM_PLAYWRIGHT_TEST);',
      'const { readFileSync, writeFileSync } = require("node:fs");',
      'test("local element contracts", async () => {',
      '  const input = JSON.parse(readFileSync("input.json", "utf8"));',
      '  const { observe } = await import(' + JSON.stringify(source) + ');',
      '  const result = await observe(chromium, input.endpoint, input.origin);',
      '  writeFileSync("observed.json", JSON.stringify(result), { flag: "wx", mode: 0o600 });',
      '});'
    ];
    writeFileSync(join(workspace, "elements.spec.cjs"), spec.join("\n"), options);
    writeFileSync(join(workspace, "input.json"), JSON.stringify(payload), options);
    const child = spawnSync(process.execPath, [
      join(directory, "cli.js"), "test", "elements.spec.cjs", "--workers=1",
      "--reporter=line", "--update-snapshots=none", "--timeout=76000", "--output=artifacts"
    ], { cwd: workspace, windowsHide: true, stdio: "ignore", timeout: 79000 });
    if (child.status !== 0) throw Error("Element suite did not finish");
    return JSON.parse(readFileSync(join(workspace, "observed.json"), "utf8"));
  } finally {
    if (dirname(workspace) === root) rmSync(workspace, { recursive: true, force: true });
  }
}

try {
  const result = await run(JSON.parse(readFileSync(0, "utf8")));
  process.stdout.write(JSON.stringify(result));
} catch {
  process.exitCode = 1;
}
