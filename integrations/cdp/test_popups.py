"""Local Playwright popup activation, navigation and cleanup checks."""

import argparse
import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from playwright.async_api import Error

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_frames as fixtures
from dashdom import DashDOM
from playwright_bridge import Browser, FrameTree, ProtocolError


class PopupTests(fixtures.HttpFixture):
    async def test_mcp_capture_is_opt_in_and_does_not_fetch_a_second_document(self):
        routes = {
            "/": ("", '<a href="/receipt" target="_blank">Receipt</a>'),
            "/receipt": ("", "<title>Receipt</title>"),
        }

        def visit():
            with DashDOM(fixtures.BINARY, allow_private_network=True) as browser:
                tab = browser.tab()
                tab.call("dashdom_navigate", url=self.origin + "/", javascript=False)
                target = {"role": "link", "name": "Receipt"}
                captured = tab.call("dashdom_click", target=target, capture_popup=True)
                self.assertEqual(captured["url"], self.origin + "/")
                self.assertEqual(captured["popup_url"], self.origin + "/receipt")
                ordinary = tab.call("dashdom_click", target=target)
                self.assertEqual(ordinary["url"], self.origin + "/receipt")
                self.assertNotIn("popup_url", ordinary)

        async with self.page(routes):
            await asyncio.to_thread(visit)
            self.assertEqual(self.requests, ["/", "/", "/receipt"])

    async def test_blank_target_starts_with_fresh_state_and_no_script_opener(self):
        routes = {
            "/": ("", """<a href="/receipt" target="_blank">Receipt</a>
                <button>Check</button><output></output><script>
                localStorage.setItem("name", "parent");
                sessionStorage.setItem("tab", "main");
                document.cookie = "mode=parent";
                document.querySelector("button").onclick = () => {
                  document.querySelector("output").textContent = [
                    localStorage.getItem("name"),sessionStorage.getItem("tab"),document.cookie
                  ].join("|");
                };</script>"""),
            "/receipt": ("", """<title>Receipt</title><output></output>
                <a href="/nested" target="_blank">Nested</a><script>
                document.querySelector("output").textContent = [
                  window.opener === null, localStorage.getItem("name") === null,
                  sessionStorage.getItem("tab") === null, document.cookie === ""
                ].join("|");
                localStorage.setItem("name", "child");
                sessionStorage.setItem("tab", "new");
                document.cookie = "mode=child";
                </script>"""),
        }
        async with self.page(routes) as page:
            async with page.expect_popup(timeout=6000) as opened:
                await page.locator("a").click()
            child = await opened.value
            child.set_default_timeout(6000)
            await child.wait_for_load_state()
            self.assertEqual(await child.locator("output").text_content(), "true|true|true|true")
            self.assertEqual(await child.opener(), page)
            self.assertEqual(child.context, page.context)
            await child.locator("a").click()
            self.assertEqual(child.url, self.origin + "/receipt")
            self.assertEqual(len(page.context.pages), 2)
            with self.assertRaises(Error):
                await child.goto(self.other + "/cross")
            await child.close()
            self.assertEqual(page.context.pages, [page])
            await page.locator("button").click()
            self.assertEqual(await page.locator("output").text_content(), "parent|main|mode=parent")
            self.assertEqual(self.requests, ["/", "/receipt"])

    async def test_one_open_per_click_and_no_background_or_synthetic_activation(self):
        routes = {
            "/": ("", """<button>Open</button><script>
                window.open("/startup");
                document.querySelector("button").onclick = () => {
                  window.open("/first", "_blank", "noopener");
                  window.open("/second");
                  Promise.resolve().then(() => window.open("/later"));
                };</script>"""),
            "/first": ("", "<title>First</title>"),
        }
        async with self.page(routes) as page:
            await page.locator("button").dispatch_event("click")
            self.assertEqual(page.context.pages, [page])
            async with page.context.expect_page(timeout=6000) as opened:
                await page.locator("button").click()
            child = await opened.value
            await child.wait_for_load_state(timeout=6000)
            self.assertEqual(await child.title(), "First")
            self.assertEqual(self.requests, ["/", "/first"])
            await page.close()
            self.assertIsNone(await child.opener())
            self.assertEqual(await child.title(), "First")
            await child.close()

    async def test_cancelled_and_blocked_links_never_replace_the_parent(self):
        routes = {
            "/": ("", """<title>Main</title>
                <a href="/cancelled" target="_blank" id="cancel">Cancel</a>
                <a href="@other/direct" target="_blank" id="foreign">Foreign</a>
                <a href="/filtered?q=example" target="_blank" id="query">Query</a>
                <a href="/redirect" target="_blank" id="redirect">Redirect</a>
                <script>document.querySelector("#cancel").onclick = e => e.preventDefault();</script>"""),
            "/redirect": ("Location: @other/landing\r\n", ""),
        }
        async with self.page(routes) as page:
            for name in ("cancel", "foreign", "query", "redirect"):
                with self.subTest(name=name):
                    await page.locator("#" + name).click()
                    self.assertEqual(page.context.pages, [page])
                    self.assertEqual(page.url, self.origin + "/")
                    self.assertEqual(await page.title(), "Main")
            self.assertEqual(self.requests, ["/", "/redirect"])


class PopupLimits(unittest.IsolatedAsyncioTestCase):
    async def test_capacity_includes_pending_workers_and_limits_each_opener(self):
        browser = Browser(Mock(), "test", None)
        opener = SimpleNamespace(target="parent", context="default", tree=FrameTree,
                                 url="http://127.0.0.1/", opener_id=None)
        browser.pages["parent"] = opener
        browser.pages.update({i: SimpleNamespace(opener_id="parent") for i in range(4)})
        await browser.popup(opener, opener.url)
        browser.opening = 27
        with self.assertRaises(ProtocolError):
            await browser.new_target("default")
        browser.spawn.assert_not_called()

    async def test_cancelled_announcement_releases_worker_and_target(self):
        worker = Mock(tools=[])
        socket = SimpleNamespace(send=AsyncMock(side_effect=asyncio.CancelledError))
        browser = Browser(lambda: worker, "test", socket)
        with self.assertRaises(asyncio.CancelledError):
            await browser.new_target("default")
        self.assertEqual((browser.opening, browser.pages, browser.sessions), (0, {}, {}))
        worker.close.assert_called_once_with()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", required=True, type=Path)
    params, extra = parser.parse_known_args()
    fixtures.BINARY = params.dashdom.resolve(strict=True)
    unittest.main(argv=[sys.argv[0], *extra])
