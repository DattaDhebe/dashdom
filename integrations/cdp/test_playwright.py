"""Drive the DashDOM MCP engine through the installed Playwright CDP client."""

import argparse
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import sys
import unittest

from playwright.async_api import async_playwright, Error

sys.path.insert(0, str(Path(__file__).resolve().parent))
import playwright_bridge as bridge

BINARY = None


class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []

        async def serve(reader, writer):
            request = await reader.readuntil(b"\r\n\r\n")
            self.requests.append(request.split()[1])
            page = b"""<!doctype html><title>Timetable</title>
              <h1>Stations</h1><input aria-label='Stop'><button>Choose</button>
              <select multiple aria-label="Size">
                <option value="s">Small</option><option value="l">Large</option>
              </select>
              <p id='answer'>Loading</p>
              <table><tr><th>Route</th></tr><tr><td>G24</td></tr></table>
              <script>
                const out = document.getElementById('answer');
                out.textContent = localStorage.getItem('saved') || 'Ready';
                document.querySelector('button').onclick = () => {
                  const value = document.querySelector('input').value;
                  localStorage.setItem('saved', value);
                  document.title = value;
                  out.textContent = value;
                  history.pushState({}, '', '/chosen');
                };
              </script>"""
            status = {b"/missing": b"404 Not Found", b"/static": b"202 Accepted"}.get(
                self.requests[-1], b"200 OK")
            writer.write(b"HTTP/1.1 " + status + b"\r\nConnection: close\r\nContent-Type: text/html\r\n"
                         + f"Content-Length: {len(page)}\r\n\r\n".encode() + page)
            await writer.drain()
            writer.close()

        self.server = await asyncio.start_server(serve, "127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}/"

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()

    @asynccontextmanager
    async def browser(self, local=False):
        async with bridge.endpoint(BINARY, allow_private_network=local) as address, async_playwright() as pw:
            browser = await pw.chromium.connect_over_cdp(address, timeout=10000)
            try:
                yield browser
            finally:
                await browser.close()

    async def test_navigate_and_act(self):
        async with self.browser(local=True) as browser:
            context = browser.contexts[0]
            page = await context.new_page()
            page.set_default_timeout(5000)
            response = await page.goto(self.url)
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers, {})
            self.assertEqual(page.url, self.url)
            self.assertEqual(await page.title(), "Timetable")
            self.assertIn("Ready", await page.evaluate("document.body.innerText"))
            cdp = await context.new_cdp_session(page)
            result = await cdp.send("DashDOM.extract", {"selector": "h1, #answer"})
            self.assertEqual(result["texts"], ["Stations", "Ready"])
            self.assertEqual((await cdp.send("DashDOM.table"))["rows"], [["G24"]])
            self.assertIn("Stations", (await cdp.send("DashDOM.text"))["text"])
            self.assertGreater((await cdp.send("DashDOM.article"))["total"], 0)
            await cdp.send("DashDOM.select", {"target": {"role": "listbox", "name": "Size"},
                                             "values": ["s", "l"]})
            sizes = await cdp.send("DashDOM.controls", {"role": "listbox"})
            self.assertEqual(sizes["controls"][0]["selected_count"], 2)
            await cdp.send("DashDOM.fill", {"target": {"role": "textbox", "name": "Stop"}, "value": "Kyoto"})
            await cdp.send("DashDOM.press", {"target": {"role": "textbox", "name": "Stop"}, "key": "Tab"})
            buttons = await cdp.send("DashDOM.controls", {"role": "button"})
            self.assertEqual(buttons["total"], 1)
            self.assertTrue(buttons["controls"][0]["focused"])
            await cdp.send("DashDOM.click", {"element_ref": buttons["controls"][0]["reference"],
                                            "revision": buttons["revision"]})
            self.assertEqual(await page.title(), "Kyoto")
            self.assertEqual(page.url, self.url + "chosen")
            await cdp.send("DashDOM.wait", {"selector": "#answer", "text": "Kyoto"})
            self.assertNotIn("elements", await cdp.send("DashDOM.back"))
            self.assertEqual(page.url, self.url)
            self.assertNotIn("elements", await cdp.send("DashDOM.forward"))
            self.assertEqual(page.url, self.url + "chosen")
            await cdp.detach()
            await page.goto(self.url + "next")
            self.assertIn("Kyoto", await page.evaluate("document.body.innerText"))
            other = await browser.new_page()
            await other.goto(self.url)
            self.assertIn("Ready", await other.evaluate("document.body.innerText"))
            await other.close()
            await page.close()
            self.assertEqual(context.pages, [])
            self.assertEqual(self.requests, [b"/", b"/next", b"/"])

    async def test_static_status_and_unsupported_calls(self):
        async with self.browser(local=True) as browser:
            context = await browser.new_context(java_script_enabled=False)
            page = await context.new_page()
            page.set_default_timeout(5000)
            response = await page.goto(self.url + "static", wait_until="domcontentloaded")
            self.assertEqual(response.status, 202)
            self.assertIn("Loading", await page.evaluate("document.body.innerText"))
            with self.assertRaises(Error):
                await page.evaluate("document.title = 'Oops'")
            session = await context.new_cdp_session(page)
            for method, params in (
                ("Runtime.evaluate", {"expression": "document.cookie"}),
                ("Page.addScriptToEvaluateOnNewDocument", {"source": "document.title = 'Oops'"}),
                ("DashDOM.extract", {"selector": "h1", "session_id": "another"}),
                ("DashDOM.click", {"target": {"role": "button", "name": "Missing"}}),
                ("Page.navigate", {"url": "file:///private"}),
                ("Page.navigate", {"url": self.url.replace("://", "://user@")}),
            ):
                with self.subTest(method=method), self.assertRaises(Error):
                    await session.send(method, params)
            self.assertEqual(await page.title(), "Timetable")
            with self.assertRaises(Error):
                await page.goto(self.url + "missing")
            self.assertEqual(self.requests, [b"/static", b"/missing"])
            await context.close()
            self.assertTrue(page.is_closed())

    async def test_network_policy(self):
        async with self.browser() as browser:
            page = await browser.contexts[0].new_page()
            with self.assertRaises(Error):
                await page.goto(self.url, timeout=5000)
            self.assertEqual(self.requests, [])
            self.assertEqual(page.url, "about:blank")
            await page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", required=True, type=Path)
    params, other = parser.parse_known_args()
    BINARY = params.dashdom.resolve(strict=True)
    unittest.main(argv=[sys.argv[0], *other])
