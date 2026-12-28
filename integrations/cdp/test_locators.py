"""Exercise unmodified Playwright Locator and expect APIs over real CDP and MCP."""
import argparse
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import sys
import unittest

from playwright.async_api import Error, async_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from playwright_bridge import endpoint

BINARY = None
PAGE = b"""<!doctype html><title>Routes</title><main>
  <h1>Stations</h1>
  <img alt="Station map" title="Local map">
  <label for="destination">Destination</label>
  <input id="destination" placeholder="Search stations">
  <button>Choose</button>
  <label><input type="checkbox">Notify me</label>
  <select multiple aria-label="Size">
    <option value="s">Small</option><option value="l">Large</option>
  </select>
  <ul><li class="stop first">Kyoto</li><li class="stop">Osaka</li></ul>
  <p hidden id="private">Hidden note</p>
  <p id="answer" data-testid="status">Loading</p>
  <button disabled>Cancel</button>
  <script>
    document.querySelector("button").onclick = () => {
      document.getElementById("answer").textContent = document.getElementById("destination").value;
      history.pushState({}, "", "/chosen");
    };
  </script>
</main>"""


class LocatorFixture(unittest.IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def page(self, html=PAGE):
        requests = []

        async def serve(reader, writer):
            request = await reader.readuntil(b"\r\n\r\n")
            requests.append(request.split()[1])
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: text/html\r\n"
                         + f"Content-Length: {len(html)}\r\n\r\n".encode() + html)
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        origin = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        async with server, endpoint(BINARY, allow_private_network=True) as address, async_playwright() as pw:
            browser = await pw.chromium.connect_over_cdp(address, timeout=20000)
            try:
                page = await browser.contexts[0].new_page()
                page.set_default_timeout(5000)
                await page.goto(origin + "/")
                yield page
                self.assertEqual(requests, [b"/"])
            finally:
                await browser.close()


class NativeLocators(LocatorFixture):
    async def test_reads_states_and_strictness(self):
        async with self.page() as p:
            heading = p.get_by_role("heading", name="Stations", level=1)
            self.assertEqual(await heading.inner_text(), "Stations")
            await expect(heading).to_be_visible()
            self.assertEqual(await p.get_by_text("Stations", exact=True).count(), 1)
            self.assertEqual(await p.get_by_alt_text("Station map").get_attribute("title"), "Local map")
            self.assertEqual(await p.get_by_title("Local map").count(), 1)
            self.assertEqual(await p.get_by_test_id("status").text_content(), "Loading")
            await expect(p.get_by_test_id("status")).to_have_attribute("id", "answer")
            self.assertIsNone(await p.get_by_test_id("status").get_attribute("title"))
            items = p.locator("main").get_by_role("listitem")
            await expect(items).to_have_count(2)
            self.assertEqual(await items.nth(0).inner_text(), "Kyoto")
            self.assertEqual(await items.last.inner_text(), "Osaka")
            self.assertEqual(await items.all_inner_texts(), ["Kyoto", "Osaka"])
            self.assertEqual(await items.all_text_contents(), ["Kyoto", "Osaka"])
            self.assertEqual(await items.filter(has_text="OSAK").count(), 1)
            self.assertEqual(await items.filter(has_not_text="osaka").inner_text(), "Kyoto")
            self.assertEqual(await items.and_(p.get_by_text("Kyoto")).count(), 1)
            self.assertEqual(await items.last.or_(items.first).all_inner_texts(), ["Kyoto", "Osaka"])
            self.assertEqual(await p.locator("ul").filter(has=p.get_by_text("Kyoto")).count(), 1)
            await expect(items).to_have_text(["Kyoto", "Osaka"])
            self.assertTrue(await p.locator("#private").is_hidden())
            self.assertFalse(await p.locator(".missing").is_visible())
            await p.locator(".missing").wait_for(state="detached")
            self.assertTrue(await p.get_by_role("button", name="Cancel").is_disabled())
            await expect(p.get_by_role("button", name="Cancel")).to_be_disabled()
            with self.assertRaisesRegex(Error, "strict mode violation"):
                await p.locator("button").click(timeout=1200)
            self.assertEqual(await p.locator("#answer").text_content(), "Loading")

    async def test_element_reads_and_assertions(self):
        async with self.page() as p:
            await expect(p).to_have_title("Routes", timeout=1200)
            await expect(p).to_have_url(p.url, timeout=1200)
            items = p.locator("li").describe("Cities")
            self.assertEqual(await items.count(), 2)
            await expect(items).to_have_class(["stop first", "stop"])
            await expect(items.first).to_contain_class("first")
            await expect(items.first).to_have_role("listitem")
            await expect(p.locator("h1")).to_have_accessible_name("Stations")
            self.assertEqual(await items.first.evaluate("el => el.textContent"), "Kyoto")
            self.assertEqual(await items.evaluate_all("rows => rows.map(el => el.className)"),
                             ["stop first", "stop"])
            handles = await items.element_handles()
            self.assertEqual(await handles[-1].evaluate("el => el.tagName"), "LI")
            self.assertEqual(await asyncio.wait_for(handles[-1].inner_text(), 2), "Osaka")
            await p.get_by_label("Destination").fill("Tokyo")
            with self.assertRaisesRegex(Error, "Stale locator handle"):
                await asyncio.wait_for(handles[-1].inner_text(), 2)
            for handle in handles:
                await handle.dispose()
            with self.assertRaises(Error):
                await items.first.evaluate("el => el.remove()", timeout=800)
            self.assertEqual(await items.count(), 2)

    async def test_accessibility_and_live_references(self):
        async with self.page() as p:
            full = await p.aria_snapshot(timeout=1500)
            self.assertIn('heading "Stations" [level=1]', full)
            self.assertNotIn("Hidden note", full)
            self.assertNotIn("querySelector", full)
            part = await p.locator("ul").aria_snapshot(timeout=1500)
            self.assertIn("Kyoto", part)
            self.assertNotIn("Destination", part)
            tree = await p.locator("main").aria_snapshot_json(mode="ai", timeout=1500)
            self.assertEqual(tree[0]["role"], "main")
            item = next(n for n in tree[0]["children"] if n.get("name") == "Destination")
            field = p.locator("aria-ref=" + item["ref"])
            await field.fill("Kyoto")
            self.assertEqual(await p.get_by_label("Destination").input_value(), "Kyoto")
            with self.assertRaisesRegex(Error, "Stale accessibility reference"):
                await field.count()

    async def test_private_and_unsupported_reads(self):
        html = b'<main><input type="password" value="test-only"><textarea name="password">test-only</textarea></main>'
        async with self.page(html) as p:
            self.assertNotIn("test-only", await p.locator("main").text_content())
            self.assertIsNone(await p.locator("input").get_attribute("value"))
            with self.assertRaisesRegex(Error, "input value is unavailable"):
                await p.locator("input").input_value()
            self.assertEqual(await p.locator("xpath=//input").count(), 1)
            self.assertIsNone(await p.locator("xpath=//input").get_attribute("value"))

    async def test_unsupported_actions_leave_state_unchanged(self):
        async with self.page() as p:
            await p.get_by_label("Destination").fill("Kyoto")
            with self.assertRaises(Error):
                await p.get_by_role("button", name="Choose").click(trial=True, force=True, timeout=800)
            with self.assertRaises(Error):
                await p.get_by_role("button", name="Cancel").click(timeout=300)
            self.assertEqual(await p.locator("#answer").text_content(), "Loading")

    async def test_actions_and_live_results(self):
        async with self.page() as p:
            field = p.get_by_label("Destination")
            await field.wait_for()
            self.assertTrue(await field.is_editable())
            await field.fill("Osaka")
            self.assertEqual(await p.get_by_placeholder("Search stations").input_value(), "Osaka")
            await field.clear()
            await field.fill("Kyoto")
            await expect(field).to_have_value("Kyoto")
            select = p.get_by_role("listbox", name="Size")
            self.assertEqual(await select.select_option(["s", "l"]), ["s", "l"])
            self.assertEqual(await select.select_option(label="Large"), ["l"])
            await expect(select).to_have_values(["l"])
            self.assertEqual(await p.get_by_role("option", selected=True).inner_text(), "Large")
            self.assertEqual(await select.select_option(index=0), ["s"])
            self.assertEqual(await p.get_by_role("option", selected=True).inner_text(), "Small")
            box = p.get_by_role("checkbox", name="Notify me")
            self.assertFalse(await box.is_checked())
            await box.check()
            await box.check()
            await expect(box).to_be_checked()
            await box.uncheck()
            self.assertFalse(await box.is_checked())
            await field.press("Tab")
            button = p.get_by_role("button", name="Choose", exact=True)
            self.assertTrue(await button.is_enabled())
            await button.click(trial=True)
            self.assertEqual(await p.locator("#answer").text_content(), "Loading")
            await button.click()
            await expect(p.get_by_test_id("status")).to_have_text("Kyoto")
            self.assertTrue(p.url.endswith("/chosen"))

    async def test_pagination_and_live_wait(self):
        html = b"<main>" + b"<p>First</p>" * 105 + b"""<p>Last</p>
            <script>setTimeout(() => {
              const element = document.createElement('button');
              element.textContent = 'Ready';
              document.querySelector('main').appendChild(element);
            }, 250);</script></main>"""
        async with self.page(html) as p:
            await p.get_by_role("button", name="Ready").wait_for(state="attached")
            self.assertEqual(await p.locator("p").count(), 106)
            self.assertEqual(await p.locator("p").last.inner_text(), "Last")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", required=True, type=Path)
    params, extra = parser.parse_known_args()
    BINARY = params.dashdom.resolve(strict=True)
    unittest.main(argv=[sys.argv[0], *extra])
