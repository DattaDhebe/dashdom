"""Check that agent clients launch the same browser as the published MCP bundle."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads((ROOT / path).read_bytes())


def main():
    release = read("server.json")
    catalog = read("docs/.well-known/ai-catalog.json")
    entry, = catalog["entries"]
    if entry["data"] != release or entry["version"] != release["version"]:
        raise ValueError("The AI catalog differs from the published MCP record")

    marketplace = read(".claude-plugin/marketplace.json")
    listings = marketplace["plugins"]
    if sorted(item["name"] for item in listings) != ["dashdom", "dashdom-reader"]:
        raise ValueError("Expected the full browser and the read-only plugin")
    for listing in listings:
        if listing["source"] != "./integrations/" + listing["name"]:
            raise ValueError(f"Unexpected source for {listing['name']}")
    plugin = Path("integrations/dashdom")
    for path in [plugin / "plugin.json", plugin / ".claude-plugin/plugin.json", "gemini-extension.json"]:
        manifest = read(path)
        if manifest["name"] != "dashdom" or manifest["version"] != release["version"]:
            raise ValueError(f"Unexpected integration identity in {path}")
    for path in [plugin / "mcp.json", plugin / ".mcp.json", "gemini-extension.json"]:
        servers = read(path)["mcpServers"]
        if tuple(servers) != ("dashdom",):
            raise ValueError(f"Unexpected server list in {path}")
        spec = servers["dashdom"]
        if spec.pop("type", "stdio") != "stdio" or spec != {"command": "dashdom", "args": ["mcp"]}:
            raise ValueError(f"Unexpected launch command in {path}")
    if not (ROOT / plugin / "skills/dashdom/SKILL.md").is_file():
        raise ValueError("Missing DashDOM skill")
    reader = Path("integrations/dashdom-reader")
    reader_version = read(reader / "plugin.json")["version"]
    for folder, config, variable in [(".", "mcp.json", "PLUGIN_ROOT"),
                                     (".claude-plugin", ".mcp.json", "CLAUDE_PLUGIN_ROOT")]:
        manifest = read(reader / folder / "plugin.json")
        if manifest["name"] != reader.name or manifest["version"] != reader_version:
            raise ValueError(f"Incorrect plugin identity in {folder}")
        expected = {"command": "node", "args": ["${" + variable + "}/server.mjs"]}
        if config == "mcp.json":
            expected["type"] = "stdio"
        if read(reader / config)["mcpServers"] != {reader.name: expected}:
            raise ValueError(f"Unexpected reader command in {config}")
    for path in ["server.mjs", "lib/browser.mjs", "lib/read.mjs", "lib/stdio.mjs",
                 "skills/dashdom-reader/SKILL.md"]:
        if not (ROOT / reader / path).is_file():
            raise ValueError(f"Missing reader file {path}")
    for path, version in [("lib/browser.mjs", release["version"]), ("lib/read.mjs", reader_version)]:
        if f"'{version}'" not in (ROOT / reader / path).read_text(encoding="utf-8"):
            raise ValueError(f"Outdated reader version in {path}")
    print("Verified marketplace, plugin manifests, skills, launch commands and AI catalog")


if __name__ == "__main__":
    main()
