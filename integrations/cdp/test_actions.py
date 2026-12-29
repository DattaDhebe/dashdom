"""Unmodified Playwright focus, keyboard and selection calls on local pages."""

import argparse
from pathlib import Path
import sys
import unittest

from playwright.async_api import Error, expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_locators as fixtures
from playwright_bridge import endpoint

PAGE = b"""<!doctype html><title>Itinerary</title>
  <label for="query">Query</label><input id="query">
  <textarea aria-label="Notes" data-testid="notes"></textarea>
  <label><input type="checkbox">Send a reminder</label>
  <input id="fixed" readonly value="original">
  <div id="panel" tabindex="-1">Details</div>
  <output id="events"></output>
  <script>
    const query = document.getElementById("query");
    const events = document.getElementById("events");
    for (const name of ["focus", "blur", "keydown", "keyup", "input"]) {
      query.addEventListener(name, e => { events.textContent += e.type + " " });
    }
    query.addEventListener("beforeinput", e => {
      if (e.data === "X") e.preventDefault();
    });
  </script>"""


class NativeActions(fixtures.LocatorFixture):
    async def test_focus_blur_and_keyboard_navigation(self):
        async with self.page(PAGE) as page:
            query = page.get_by_label("Query")
            notes = page.get_by_label("Notes")
            await query.focus()
            await expect(query).to_be_focused()
            await page.keyboard.press("Tab")
            await expect(notes).to_be_focused()
            await page.keyboard.press("Shift+Tab")
            await expect(query).to_be_focused()
            await query.blur()
            await expect(query).not_to_be_focused()
            self.assertEqual(await page.locator("#events").text_content(),
                             "focus keydown blur focus keyup blur ")
            await page.locator("#panel").focus()
            await expect(page.locator("#panel")).to_be_focused()
            await page.locator("#panel").blur()
            await expect(page.locator("#panel")).not_to_be_focused()
            await page.get_by_role("checkbox").press("Space")
            await expect(page.get_by_role("checkbox")).to_be_checked()

    async def test_keyboard_events_and_selection(self):
        async with self.page(PAGE) as page:
            field = page.get_by_label("Query")
            await field.press_sequentially("KX")
            await expect(field).to_have_value("K")
            self.assertEqual(await page.locator("#events").text_content(),
                             "focus keydown input keyup keydown keyup ")
            await page.keyboard.type("y oto2!")
            await page.keyboard.press("Backspace")
            await expect(field).to_have_value("Ky oto2")
            await field.select_text()
            await page.keyboard.insert_text("京都 😀")
            await expect(field).to_have_value("京都 😀")
            await page.keyboard.press("ArrowLeft")
            await page.keyboard.press("Delete")
            await page.keyboard.type("!")
            await expect(field).to_have_js_property("value", "京都 !")
            await field.press("Control+a")
            await page.keyboard.press("Delete")
            await expect(field).to_have_value("")
            await field.press("k")
            await expect(field).to_have_value("k")
            await page.get_by_test_id("notes").press_sequentially("one\ntwo")
            await expect(page.get_by_test_id("notes")).to_have_value("one\ntwo")

    async def test_normalize_and_revision_scoped_edits(self):
        async with self.page(PAGE) as page:
            field = await page.get_by_label("Query").normalize()
            self.assertEqual(await field.get_attribute("id"), "query")
            notes = await page.get_by_label("Notes").normalize()
            self.assertEqual(await notes.get_attribute("data-testid"), "notes")
            self.assertEqual(await (await page.locator("input").nth(2).normalize()).input_value(), "original")
            cdp = await page.context.new_cdp_session(page)
            controls = await cdp.send("DashDOM.controls", {"role": "textbox", "name": "Query"})
            identity = {"element_ref": controls["controls"][0]["reference"], "revision": controls["revision"]}
            await cdp.send("DashDOM.interact", {**identity, "action": "focus"})
            await cdp.send("DashDOM.interact", {"action": "type", "text": "Osaka"})
            with self.assertRaises(Error):
                await cdp.send("DashDOM.interact", {**identity, "action": "insert_text", "text": "stale"})
            await expect(field).to_have_value("Osaka")
            await field.blur()
            with self.assertRaises(Error):
                await page.keyboard.insert_text("unfocused")
            await page.locator("#fixed").focus()
            await expect(page.locator("#fixed")).to_have_js_property("readOnly", True)
            with self.assertRaises(Error):
                await page.keyboard.insert_text("unwanted")
            await expect(page.locator("#fixed")).to_have_value("original")
            await cdp.detach()

    async def test_incompatible_worker_modes(self):
        conflicts = (
            {"image": "local-image", "linux_sandbox": True},
            {"image": "local-image", "windows_job": True},
            {"linux_sandbox": True, "windows_job": True},
        )
        for options in conflicts:
            with self.subTest(options=options), self.assertRaisesRegex(ValueError, "native worker policy"):
                async with endpoint(fixtures.BINARY, **options):
                    self.fail("Conflicting backends must be rejected before startup")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", required=True, type=Path)
    params, extra = parser.parse_known_args()
    fixtures.BINARY = params.dashdom.resolve(strict=True)
    unittest.main(argv=[sys.argv[0], *extra])
