"""Probe the real agent-browser CLI against DashDOM's local CDP bridge."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "cdp"))
import playwright_bridge
from matrix.run import board


async def probe(executable, binary, home):
    # Never reuse another application's daemon, cloud provider or browser profile.
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "PATH", "COMSPEC", "TEMP", "TMP")
           if k in os.environ}
    env.update(HOME=home, USERPROFILE=home, APPDATA=home, LOCALAPPDATA=home,
               AGENT_BROWSER_SOCKET_DIR=home, AGENT_BROWSER_NO_UPDATE_CHECK="1",
               DO_NOT_TRACK="1", AGENT_BROWSER_TELEMETRY_DISABLED="1")
    session = "dashdom-" + secrets.token_hex(6)
    results = {}

    async def command(name, *args, rejected_by=None):
        proc = await asyncio.create_subprocess_exec(
            executable, "--session", session, "--json", *args, cwd=home, env=env,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), 30)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        # Lifecycle metadata and diagnostics can contain the private WS address.
        row = json.loads(out)
        if rejected_by:
            if not proc.returncode or row["success"] or rejected_by not in row.get("error", ""):
                raise ValueError(f"{name}: expected unsupported CDP operation")
            results[name] = "unsupported"
            return None
        if proc.returncode or row["success"] is not True:
            raise ValueError(f"{name} failed")
        results[name] = "pass"
        return row["data"]

    async with board() as (origin, requests):
        async with playwright_bridge.endpoint(binary, allow_private_network=True) as address:
            url, title = origin + "/board", "Departures · G24"
            try:
                opened = await command("open", "--cdp", address, "open", url)
                actual_title = await command("get title", "get", "title")
                actual_url = await command("get url", "get", "url")
                body = await command("eval document.body.innerText", "eval", "document.body.innerText")
                tabs = (await command("tab list", "tab", "list"))["tabs"]
                if (opened["url"] != url or opened["title"] != title or actual_url["url"] != url
                        or actual_title["title"] != title or "Kyoto Osaka Nara" not in body["result"]
                        or len(tabs) != 1 or tabs[0]["url"] != url or not tabs[0]["active"]):
                    raise ValueError("wrong page data")
                await command("get text h1", "get", "text", "h1", rejected_by="Runtime.evaluate")
                await command("get count .stop", "get", "count", ".stop", rejected_by="Runtime.evaluate")
                await command("snapshot -i", "snapshot", "-i", rejected_by="DOM.enable")
                if (await command("reload", "reload"))["url"] != url:
                    raise ValueError("reload changed pages")
            finally:
                if not (await command("close", "close"))["closed"]:
                    raise ValueError("session did not close")
        if requests != [(b"GET", b"/board")] * 2:
            raise ValueError("unexpected request sequence")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent-browser", required=True, type=Path, help="Native agent-browser executable")
    parser.add_argument("--dashdom", required=True, type=Path)
    options = parser.parse_args()
    with TemporaryDirectory() as home:
        observations = asyncio.run(probe(options.agent_browser.resolve(strict=True),
                                         options.dashdom.resolve(strict=True), home))
    print(json.dumps(observations, indent=2))
