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
            # After Shift+Tab, both Tab and Shift are released on Query.
            self.assertEqual(await page.locator("#events").text_content(),
                             "focus keydown blur focus keyup keyup blur ")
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

    async def test_shift_transitions_and_held_text_input(self):
        html = b"""<input><output></output><script>
            const input = document.querySelector("input"), keys = document.querySelector("output");
            for (const type of ["keydown", "keyup"]) input.addEventListener(type, e => {
                keys.textContent += [type,e.code,e.location,e.getModifierState("Shift"),e.repeat].join(":") + "|";
            });
            </script>"""
        async with self.page(html) as page:
            field = page.locator("input")
            await field.focus()
            await page.keyboard.down("ShiftRight")
            await page.keyboard.down("ShiftRight")
            await page.keyboard.press("a")
            await page.keyboard.up("ShiftRight")
            await page.keyboard.press("b")
            self.assertEqual(await page.locator("output").text_content(),
                             "keydown:ShiftRight:2:true:false|keydown:ShiftRight:2:true:true|"
                             "keydown:KeyA:0:true:false|keyup:KeyA:0:true:false|"
                             "keyup:ShiftRight:2:false:false|"
                             "keydown:KeyB:0:false:false|keyup:KeyB:0:false:false|")

    async def test_dispatch_is_bounded_revision_checked_and_preserves_focus(self):
        html = b"""<input><div><button id="board">Send</button><button disabled>Off</button></div>
            <output></output><script>
            document.querySelector("div").addEventListener("train:arrival", e => {
                document.querySelector("output").textContent +=
                    [e.target.id,e.bubbles,e.cancelable,e.composed,e.isTrusted].join(":") + "|";
            });
            </script>"""
        async with self.page(html) as page:
            field, signal = page.locator("input"), page.locator("#board")
            await field.focus()
            cdp = await page.context.new_cdp_session(page)
            controls = await cdp.send("DashDOM.controls", {"role": "button", "name": "Send"})
            identity = {"element_ref": controls["controls"][0]["reference"],
                        "revision": controls["revision"], "action": "dispatch_event"}
            for invalid in ("", "bad name", "x" * 65):
                with self.assertRaises(Error):
                    await cdp.send("DashDOM.interact", {**identity, "text": invalid})
            with self.assertRaises(Error):
                await cdp.send("DashDOM.interact", {"action": "dispatch_event", "text": "train:arrival"})
            for locator, options in ((signal, {"detail": 7}), (signal, {"bubbles": False}),
                                     (page.locator("button"), {}), (page.locator("[disabled]"), {})):
                with self.assertRaises(Error):
                    await locator.dispatch_event("train:arrival", options)
            await signal.dispatch_event("train:arrival")
            await expect(field).to_be_focused()
            with self.assertRaises(Error):
                await cdp.send("DashDOM.interact", {**identity, "text": "train:arrival"})
            await cdp.detach()
            self.assertEqual(await page.locator("output").text_content(), "board:true:true:true:false|")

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
