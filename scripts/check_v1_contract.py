"""Check the v1 CLI and MCP compatibility floor against a local DashDOM executable."""

import argparse
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import subprocess
import sys
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "integrations" / "clients"))
from dashdom import DashDOM
from fixture_http import LoopbackServer


# Frozen from tools/list on v0.9.0. Never regenerate from the candidate.
BASELINE = json.loads(Path(__file__).with_name("v1_contract.json").read_bytes())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unpack(node, definitions):
    """Resolve the local references, nullable types and string unions emitted by DashDOM."""
    if "$ref" in node:
        prefix, key = node["$ref"].rsplit("/", 1)
        require(prefix == "#/$defs" and key in definitions, "Invalid schema reference")
        node = {**definitions[key], **{k: v for k, v in node.items() if k != "$ref"}}
    union = node.get("anyOf", node.get("oneOf"))
    if union:
        branches = [unpack(child, definitions) for child in union]
        nonnull = [child for child in branches if child["type"] != "null"]
        if len(nonnull) == 1:
            result = dict(nonnull[0])
        else:
            require(all(c["type"] == "string" and "enum" in c for c in nonnull),
                    "Unsupported schema union")
            result = dict(type="string", enum=[v for child in nonnull for v in child["enum"]])
        if len(nonnull) < len(branches):
            result["type"] = [result["type"], "null"]
        return {**result, **{k: v for k, v in node.items() if k not in ("anyOf", "oneOf")}}
    return dict(node, enum=[node["const"]]) if "const" in node else node


def types(schema):
    kind = schema.get("type")
    return set(kind) if isinstance(kind, list) else {kind}


def compare(old, new, path, definitions):
    new = unpack(new, definitions)
    require(types(old) <= types(new), f"{path}: argument type narrowed or changed")
    if "default" in old:
        require("default" in new and json.dumps(old["default"]) == json.dumps(new["default"]),
                f"{path}: changed default")
    if "enum" in new:
        require("enum" in old and set(old["enum"]) <= set(new["enum"]), f"{path}: narrower enum")
    for key in ("minimum", "maximum", "maxItems"):
        if key in new:
            require(key in old and (new[key] <= old[key] if key == "minimum" else new[key] >= old[key]),
                    f"{path}: narrower {key}")
    added = set(new.get("required", [])) - set(old.get("required", []))
    require(not added, f"{path}: newly required {sorted(added)}")
    for key, child in old.get("properties", {}).items():
        require(key in new.get("properties", {}), f"{path}.{key}: missing argument")
        compare(child, new["properties"][key], f"{path}.{key}", definitions)
    if "items" in old:
        require("items" in new, f"{path}: missing item type")
        compare(old["items"], new["items"], path + "[]", definitions)


def check_tools(tools):
    schemas = {tool["name"]: tool["inputSchema"] for tool in tools}
    require(len(schemas) == len(tools), "Duplicate tool name")
    for name, old in BASELINE.items():
        require(name in schemas, f"{name}: missing tool")
        compare(old, schemas[name], name, schemas[name].get("$defs", {}))


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/robots.txt":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"User-agent: *\nAllow: /\n")
            return
        if self.path != "/":
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(b'<title>Fixture</title><h1>Static</h1><input aria-label="City" value="Tokyo">'
                         b'<button>Search</button><script>document.querySelector("h1").textContent="Trips"</script>')


def call(browser, name, *, error=None, **args):
    result = browser._request("tools/call", name="dashdom_" + name, arguments=args)
    data = result["structuredContent"]
    text, = result["content"]
    require(text["type"] == "text" and json.loads(text["text"]) == data, f"{name}: reply mismatch")
    require(result.get("isError", False) is (error is not None), f"{name}: unexpected error status")
    if error:
        diagnostic = data["diagnostic"]
        require((diagnostic["code"], diagnostic["stage"]) == error and
                all(isinstance(v, str) and v for v in (data["error"], diagnostic["hint"])),
                f"{name}: incompatible diagnostic")
    return data


def check_snapshot(full, url):
    require(full["url"] == url and full["status"] == 200 and full["title"] == "Fixture"
            and full["text"] == "Trips Search" and type(full["revision"]) is int,
            "navigate: default full view changed")
    field, button = full["elements"]
    require(field["value"] == "Tokyo" and button["text"] == "Search" and
            all(isinstance(el["reference"], str) and el["reference"] for el in (field, button)),
            "navigate: full control records changed")


def cli(binary, *args, error=False):
    # Private access is limited to our own fixture. The policy probe uses
    # the normal default so a regression cannot reach a third-party host.
    flags = ["--json-errors"] if error else ["--allow-private-network"]
    result = subprocess.run([binary, *flags, *args], capture_output=True, timeout=15)
    if error:
        require(result.returncode == 1 and not result.stdout, "Expected CLI error on stderr")
        raw = result.stderr
    else:
        require(result.returncode == 0, "CLI command failed")
        raw = result.stdout
    data = json.loads(raw)
    require(isinstance(data, dict), "CLI must return one JSON object")
    return data


def check_cli(binary, url):
    def navigate(*flags):
        data = cli(binary, "navigate", url, *flags)
        require(data["url"] == url, "navigate: missing source URL")
        return data

    full = navigate()
    check_snapshot(full, url)
    heading, = navigate("--no-js", "--extract", "h1")["elements"]
    require(heading["tag"] == "h1" and heading["text"] == "Static", "CLI static extraction changed")
    start = navigate("--text", "--limit", "5")
    end = navigate("--text", "--offset", "5")
    require((start["offset"], start["next_offset"], end["offset"], end["next_offset"]) == (0, 5, 5, None)
            and start["total"] == end["total"] == len(full["text"])
            and start["text"] == "Trips" and start["text"] + end["text"] == full["text"],
            "CLI text continuation changed")
    overview = navigate("--overview")
    require(overview["control_total"] == 2 and [c["role"] for c in overview["controls"]] == ["textbox", "button"]
            and "Tokyo" not in json.dumps(overview), "CLI overview controls changed")
    crawl = cli(binary, "crawl", url, "--max-pages", "1", "--delay-ms", "0", "--retries", "0")
    page, = crawl["pages"]
    require(crawl["robots_status"] == 200 and crawl["truncated"] is False and page["url"] == url
            and page["status"] == 200 and page["depth"] == 0 and page["text"] == "Static Search",
            "CLI static crawl changed")
    blocked = cli(binary, "navigate", url + "?token=fixture-secret", error=True)
    diagnostic = blocked["diagnostic"]
    require((diagnostic["code"], diagnostic["stage"]) == ("policy", "request")
            and isinstance(diagnostic["hint"], str) and diagnostic["hint"]
            and "fixture-secret" not in json.dumps(blocked), "CLI policy diagnostic changed")


def check_replies(browser, url):
    call(browser, "snapshot", error=("no_page", "navigation"))
    full = call(browser, "navigate", url=url)
    check_snapshot(full, url)
    field, button = full["elements"]
    common = {"url": url, "revision": full["revision"]}
    for view in ("summary", "text", "refs"):
        data = call(browser, "wait", selector="h1", view=view)
        require(common.items() <= data.items(), f"{view}: source or revision changed")
        require("Tokyo" not in json.dumps(data), f"{view}: exposed an editable value")
        if view == "text":
            require(data["text"] == full["text"] and data["title"] == full["title"], "Missing text")
        elif view == "refs":
            require([el["reference"] for el in data["elements"]] == [field["reference"], button["reference"]],
                    "Missing references")
        else:
            require(not {"elements", "text", "title"}.intersection(data), "Expected a compact summary")
    require(call(browser, "extract", selector="h1")["elements"][0]["text"] == "Trips",
            "extract: default result changed")
    require(call(browser, "workflow", url=url, selector="h1")["texts"] == ["Trips"],
            "workflow: expected one text")
    call(browser, "click", element_ref=button["reference"], error=("stale_reference", "interaction"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    binary = parser.parse_args().binary.resolve(strict=True)
    with DashDOM(binary, allow_private_network=True) as browser:
        check_tools(browser.tools)
        with LoopbackServer(Fixture) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/"
                check_replies(browser, url)
                check_cli(binary, url)
            finally:
                server.shutdown()
                thread.join()
        print(f"Verified {len(BASELINE)} MCP tools, full and compact replies, CLI reads, crawl and diagnostics.")


if __name__ == "__main__":
    main()
