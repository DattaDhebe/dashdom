// Keep the ephemeral endpoint off process command lines.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
const suites = new Set(["smoke", "controls", "elements", "journey", "windows", "shadow"]);
try {
  const { suite, endpoint, origin, packageDir } = JSON.parse(readFileSync(0, "utf8"));
  if (!suites.has(suite)) throw Error("Unknown matrix group");
  const { chromium } = createRequire(import.meta.url)(packageDir);
  const { observe } = await import("./" + suite + ".mjs");
  const result = await observe(chromium, endpoint, origin);
  process.stdout.write(JSON.stringify(result));
} catch {
  process.exitCode = 1;
}
