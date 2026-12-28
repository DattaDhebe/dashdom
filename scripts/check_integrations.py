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
    listing, = marketplace["plugins"]
    plugin = Path("integrations/dashdom")
    if listing["name"] != "dashdom" or listing["source"] != "./" + plugin.as_posix():
        raise ValueError("Marketplace entry does not point to the DashDOM plugin")
    for path in [plugin / "plugin.json", plugin / ".claude-plugin/plugin.json", "gemini-extension.json"]:
        manifest = read(path)
        if manifest["name"] != listing["name"] or manifest["version"] != release["version"]:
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
    print("Verified marketplace, plugin manifests, skill path, launch commands and AI catalog")


if __name__ == "__main__":
    main()
