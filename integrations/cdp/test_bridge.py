"""Exercise the real loopback WebSocket protocol without visiting public sites."""

import argparse
import asyncio
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock

from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge

BINARY = None


async def call(ws, method, **params):
    await ws.send(json.dumps({"id": 7, "method": method, "params": params}))
    reply = json.loads(await asyncio.wait_for(ws.recv(), timeout=40))
    if reply.get("id") != 7:
        raise AssertionError("Incorrect CDP request ID")
    return reply


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_navigation_read_and_event(self):
        state = dict(title="Timetable", text="東京", url="https://example.org/")
        load = AsyncMock(return_value=state)
        async with bridge.endpoint("test", load) as address:
            async with connect(address, proxy=None) as ws:
                info = await call(ws, "Browser.getVersion")
                self.assertEqual(info["result"]["product"], "DashDOM/test")
                await call(ws, "Page.enable")
                response = await call(ws, "Page.navigate", url=state["url"])
                self.assertIn("loaderId", response["result"])
                self.assertEqual(json.loads(await asyncio.wait_for(ws.recv(), 5))["method"],
                                 "Page.loadEventFired")
                for expr, field in bridge.READS.items():
                    response = await call(ws, "Runtime.evaluate", expression=expr, returnByValue=True)
                    self.assertEqual(response["result"]["result"]["value"], state[field])
                load.assert_awaited_once_with(state["url"])
            await asyncio.sleep(0)
            async with connect(address, proxy=None) as other:
                response = await call(other, "Runtime.evaluate", expression="document.title")
                self.assertEqual(response["error"]["code"], -32000)

    async def test_invalid_requests_do_not_load_or_execute(self):
        load = AsyncMock()
        async with bridge.endpoint("test", load) as address:
            async with connect(address, proxy=None) as ws:
                for url in ("file:///sample", "https://user@example.org/", "--help", None):
                    response = await call(ws, "Page.navigate", url=url)
                    self.assertEqual(response["error"]["code"], -32602)
                response = await call(ws, "Runtime.evaluate", expression="document.title.toUpperCase()")
                self.assertEqual(response["error"]["code"], -32602)
                response = await call(ws, "Browser.close")
                self.assertEqual(response["error"]["code"], -32601)
                load.assert_not_called()

    async def test_wrong_path_or_browser_origin_rejected(self):
        async with bridge.endpoint("test", AsyncMock()) as address:
            for url, origin in ((address + "x", None), (address, "http://localhost")):
                with self.assertRaises(InvalidStatus) as error:
                    async with connect(url, proxy=None, origin=origin):
                        self.fail("Unexpected connection")
                self.assertEqual(error.exception.response.status_code, 403)

    async def test_real_cli_refuses_private_navigation_before_connecting(self):
        if BINARY is None:
            self.skipTest("Pass --dashdom to exercise the native executable")
        contacted = asyncio.Event()

        def probe(reader, writer):
            contacted.set()
            writer.close()

        version = (await bridge.cli(BINARY, "--version")).strip()
        self.assertTrue(version.startswith("dashdom "))
        server = await asyncio.start_server(probe, "127.0.0.1", 0)
        async with server, bridge.endpoint(version.split()[1], lambda url: bridge.navigate(BINARY, url)) as address:
            async with connect(address, proxy=None) as ws:
                url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/"
                response = await call(ws, "Page.navigate", url=url)
                self.assertIn("errorText", response["result"])
                self.assertFalse(contacted.is_set())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    params, other = parser.parse_known_args()
    if params.dashdom:
        BINARY = params.dashdom.resolve(strict=True)
    unittest.main(argv=[sys.argv[0], *other])
