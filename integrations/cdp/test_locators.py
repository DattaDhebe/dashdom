"""Exercise unmodified Playwright Locator and expect APIs over real CDP and MCP."""
import argparse
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import re
import sys
import unittest

from playwright.async_api import Error, async_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from playwright_bridge import endpoint
from locator_aria import match_snapshot
from locator_limits import LocatorError, Work
from locator_query import Query
from locator_values import property_read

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


class PropertyReads(unittest.TestCase):
    def test_python_and_node_bulk_text_projections(self):
        rows = [{"tag": "li", "attributes": {}, "text": city, "text_truncated": False}
                for city in ("Kyoto", "Osaka")]
        for source in ("ee => ee.map(e => e.innerText)", "(ee) => ee.map((e) => e.innerText)"):
            with self.subTest(source=source):
                self.assertEqual(property_read(rows, source, True), ["Kyoto", "Osaka"])
        for source in ("(ee => ee.map((e) => e.innerText)", "ee => ee.map(e) => e.innerText)",
                       "(ee) => other.map((e) => e.innerText)", "(ee) => ee.map((e) => other.innerText)",
                       "(ee) => ee.map((e, i) => e.innerText)", "(ee) => ee.map((e) => e.click())"):
            with self.subTest(source=source), self.assertRaises(LocatorError):
                property_read(rows, source, True)


class SnapshotLimits(unittest.TestCase):
    def test_template_limits_and_unknown_states(self):
        leaf = {"kind": "role", "role": "button"}
        nested = leaf
        for _ in range(13):
            nested = {"kind": "role", "role": "list", "children": [nested]}
        for spec in (nested, {**leaf, "children": [leaf] * 128},
                     {**leaf, "invalid": True}, {**leaf, "props": {"unsupported": "x"}},
                     {**leaf, "name": {"pattern": "(?=abc)"}}):
            with self.subTest(spec=spec), self.assertRaises(LocatorError):
                match_snapshot([], spec, Work())


class ScanLimits(unittest.IsolatedAsyncioTestCase):
    async def test_partial_results_never_hide_a_changed_revision_or_exhausted_budget(self):
        class Page:
            async def update_url(self, url):
                pass

            async def call(self, tool, **args):
                self.calls.append(args)
                offset = args.get("offset", 0)
                rows = [{"role": "button", "name": "Buy" if i == 0 else "Skip",
                         "visible": True, "tag": "button"} for i in range(offset, offset + 100)]
                return {"revision": 2 if offset and self.changed else 1, "url": "about:blank",
                        "elements": rows, "truncated": True, "next_offset": offset + 100}

        parsed = {"parts": [{"name": "internal:role", "source": 'button[name="Buy"s]'}]}
        for changed, expected, error in [(True, 2, "revision changed"), (False, 32, "scan limit exceeded")]:
            with self.subTest(changed=changed):
                page = Page()
                page.calls, page.changed = [], changed
                with self.assertRaisesRegex(LocatorError, error):
                    await Query(page).resolve(parsed)
                self.assertEqual(len(page.calls), expected)
                self.assertEqual(page.calls[0]["selector"], "button,input,[role]")
                self.assertEqual(page.calls[-1]["revision"], 1)
                self.assertEqual(page.calls[-1]["offset"], 100 * (expected - 1))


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

    async def test_aria_snapshot_assertions(self):
        async with self.page() as p:
            await expect(p).to_match_aria_snapshot("""
                - main:
                  - heading /Sta.*/ [level=1]
                  - textbox "Destination":
                    - /placeholder: Search stations
                  - checkbox "Notify me" [checked=false]
                  - button "Cancel" [disabled]
            """, timeout=1500)
            items = p.get_by_role("list")
            await expect(items).to_match_aria_snapshot("""
                - listitem: /Kyo.*/
                - listitem: Osaka
            """, timeout=1500)
            await expect(items).to_match_aria_snapshot("""
                - list:
                  - /children: equal
                  - listitem
                  - listitem
            """, timeout=1500)
            await expect(items).not_to_match_aria_snapshot("""
                - list:
                  - /children: deep-equal
                  - listitem
                  - listitem
            """, timeout=1500)
            await expect(items).not_to_match_aria_snapshot("- button", timeout=1500)
            await expect(p).not_to_match_aria_snapshot("- text: Hidden note", timeout=1500)
            await expect(p).not_to_match_aria_snapshot("- listitem: Osaka\n- listitem: Kyoto", timeout=1500)
            await p.get_by_label("Notify me").check()
            await expect(p).to_match_aria_snapshot('- checkbox "Notify me" [checked]', timeout=1500)
            with self.assertRaises(AssertionError):
                await expect(items).to_match_aria_snapshot("- listitem: Paris", timeout=380)
            with self.assertRaisesRegex(AssertionError, "Unsupported regular expression"):
                await expect(p).not_to_match_aria_snapshot("- heading /(?=Stations)/", timeout=700)

    async def test_form_properties_and_states(self):
        html = b"""<input readonly aria-label="Route"><fieldset disabled>
          <input aria-label="Code" required></fieldset>
          <select name="mode" aria-label="Options" multiple required>
            <option value="s">Small</option><option value="l">Large</option>
          </select>
          <div role="checkbox" aria-label="All" aria-checked="mixed"></div>
          <button aria-pressed="mixed">All routes</button>"""
        async with self.page(html) as p:
            await expect(p.get_by_label("Route")).to_be_editable(editable=False)
            field = p.get_by_label("Code")
            await expect(field).to_be_disabled()
            await expect(field).to_have_js_property("disabled", False)
            await expect(field).to_have_js_property("required", True)
            select = p.get_by_role("listbox")
            await expect(select).to_have_js_property("length", 2)
            await expect(select).to_have_js_property("multiple", True)
            await expect(select).to_have_js_property("selectedIndex", -1)
            await select.select_option(["l"])
            self.assertEqual(await select.evaluate("el => el.selectedIndex"), 1)
            await expect(select).to_match_aria_snapshot('- option "Large" [selected]')
            await select.select_option(["s", "l"])
            await expect(select).to_have_js_property("selectedIndex", 0)
            await expect(p.get_by_role("checkbox")).to_be_checked(indeterminate=True)
            await expect(p).to_match_aria_snapshot('- checkbox "All" [checked=mixed]')
            self.assertEqual(await p.get_by_role("checkbox", checked=False).count(), 0)
            self.assertEqual(await p.get_by_role("button", pressed=False).count(), 0)

    async def test_scoped_chains_filters_and_handles(self):
        html = b"""<main>
          <ul id="one"><li><span>A</span></li></ul>
          <ul id="two"><li><span>B</span></li><li><span>C</span></li></ul>
          <ul id="three"><li><span>D</span></li><li><span>E</span></li></ul>
          <button>Done</button>
        </main>"""
        async with self.page(html) as p:
            lists = p.locator("ul")
            second = p.get_by_role("listitem").nth(1)
            self.assertEqual(await lists.locator(second).all_inner_texts(), ["C", "E"])
            self.assertEqual(await lists.filter(has=second).count(), 2)
            self.assertEqual(await lists.filter(has_not=second).get_attribute("id"), "one")
            self.assertEqual(await lists.filter(has=p.locator("main").locator("li")).count(), 0)
            self.assertEqual(await lists.locator("> li").count(), 5)
            self.assertEqual(await lists.locator(":scope > span").count(), 0)
            self.assertEqual(await lists.locator(":scope > li span").count(), 5)
            self.assertEqual(await lists.locator(":scope").count(), 3)
            handle = await lists.nth(1).element_handle()
            scoped = await handle.query_selector("li")
            self.assertEqual(await asyncio.wait_for(scoped.text_content(), 2), "B")
            self.assertIsNone(await handle.query_selector("button"))
            await scoped.dispose()
            await handle.dispose()

    async def test_label_association_is_distinct_from_an_accessible_name(self):
        html = b"""<button>Route</button><input title="Route">
          <label for="native">Route</label><input id="native">
          <label>City <input id="first"><input id="other"></label>
          <span id="destination">Destination</span>
          <input id="aria" aria-labelledby="destination">"""
        async with self.page(html) as p:
            self.assertEqual(await p.get_by_role("button", name="Route").count(), 1)
            self.assertEqual(await p.get_by_label("Route").get_attribute("id"), "native")
            self.assertEqual(await p.get_by_label("City").get_attribute("id"), "first")
            self.assertEqual(await p.get_by_label("Destination").get_attribute("id"), "aria")

    async def test_private_and_unsupported_reads(self):
        html = b'<main><input type="password" value="test-only"><textarea name="password">test-only</textarea></main>'
        async with self.page(html) as p:
            self.assertNotIn("test-only", await p.locator("main").text_content())
            self.assertIsNone(await p.locator("input").get_attribute("value"))
            with self.assertRaisesRegex(Error, "input value is unavailable"):
                await p.locator("input").input_value()
            self.assertEqual(await p.locator("xpath=//input").count(), 1)
            self.assertIsNone(await p.locator("xpath=//input").get_attribute("value"))

    async def test_attribute_markers_and_input_defaults(self):
        html = b"""<form><input id=city value="" data-flag>
          <input id=train value=G24 data-flag=private><input id=stop>
          <input id=pin type=password value=private data-flag>
          <button type=reset>Restore</button></form>"""
        async with self.page(html) as page:
            city, train, stop = (page.locator("#" + key) for key in ("city", "train", "stop"))
            self.assertEqual(await city.get_attribute("DATA-FLAG"), "")
            self.assertIsNone(await city.get_attribute("data-other"))
            self.assertIsNone(await train.get_attribute("data-flag"))
            self.assertIsNone(await page.locator("#pin").get_attribute("data-flag"))
            self.assertIsNone(await page.locator("#pin").get_attribute("value"))
            await expect(city).to_have_attribute("data-flag", "")
            for field, default in ((city, ""), (train, "G24"), (stop, None)):
                await field.fill("Osaka")
                self.assertEqual(await field.get_attribute("value"), default)
                self.assertEqual(await field.input_value(), "Osaka")
            await expect(train).to_have_attribute("value", "G24")
            await page.get_by_role("button", name="Restore").click()
            self.assertEqual([await field.input_value() for field in (city, train, stop)], ["", "G24", ""])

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

    async def test_large_document_role_and_text_actions(self):
        html = (b"<main><div role='button'>Duplicate</div>" + b"<p>Long list entry</p>" * 1250
                + b"""<button>Duplicate</button><section><button id="buy">Choose</button></section>
                  <output id="out">Ready</output><script>
                  document.querySelector('#buy').onclick = () => {
                    document.querySelector('#out').textContent = 'Chosen';
                  };
                  </script></main>""")
        async with self.page(html) as p:
            duplicate = p.get_by_role("button", name="Duplicate")
            self.assertEqual(await duplicate.count(), 2)
            with self.assertRaisesRegex(Error, "strict mode violation"):
                await p.get_by_text("Duplicate", exact=True).click()
            with self.assertRaisesRegex(Error, "Locator scan limit exceeded"):
                await p.get_by_role("paragraph").count()
            chosen = p.get_by_text("Choose", exact=True)
            self.assertEqual(await chosen.get_attribute("id"), "buy")
            handle = await chosen.element_handle()
            await p.locator("section").get_by_role("button", name="Choose").click()
            self.assertEqual(await p.locator("#out").inner_text(), "Chosen")
            with self.assertRaisesRegex(Error, "Stale locator handle"):
                await handle.inner_text()
            await handle.dispose()

    async def test_truncated_leaf_cannot_be_ignored_as_a_possible_duplicate(self):
        html = b"<p>" + b"Z" * 5000 + b"Choose</p><button>Choose</button>"
        async with self.page(html) as p:
            with self.assertRaisesRegex(Error, "Text query exceeded the read limit"):
                await p.get_by_text("Choose").count()

    async def test_large_document_labels_cross_batches_and_scope(self):
        # Names refer to labels beyond the scope and on a different batch.
        rows = b"".join(f'<p id="row{i}"></p>'.encode() for i in range(1250))
        html = (b"""<section><input id="city"><input id="code" aria-labelledby="code-label">
                  <input title="City" id="unlabelled"></section><label>Platform""" + rows
                + b"""<input id="number"><input id="ignored" title="Platform"></label>
                  <label for="city">City</label><span id="code-label">Stop code</span>
                  <input aria-label="City" id="other"><input id="city" title="City">
                  <input id="missing" title="Stop code" aria-labelledby="absent">""")
        async with self.page(html) as p:
            self.assertEqual(await p.get_by_label("City", exact=True).count(), 2)
            with self.assertRaisesRegex(Error, "strict mode violation"):
                await p.get_by_label("City").fill("Wrong")
            await p.locator("section").get_by_label("City").fill("Kyoto")
            self.assertEqual(await p.locator("section input").first.input_value(), "Kyoto")
            self.assertEqual(await p.get_by_label(re.compile("^Stop code$")).get_attribute("id"), "code")
            self.assertEqual(await p.get_by_label("Platform").get_attribute("id"), "number")

    async def test_large_document_attribute_selectors(self):
        html = (b'<div data-testid="choice" title="Info"></div>'
                + b'<span data-testid="item" title="Other"></span>' * 1250
                + b"""<section><input placeholder="Search trains" data-testid="choice">
                    <img title="Info" alt="Route map"></section>""")
        async with self.page(html) as p:
            self.assertEqual(await p.get_by_test_id("choice").count(), 2)
            self.assertEqual(await p.get_by_title(re.compile("^info$", re.I)).count(), 2)
            await p.get_by_placeholder("Search trains").fill("G24")
            self.assertEqual(await p.locator("section").get_by_test_id("choice").input_value(), "G24")
            self.assertEqual(await p.get_by_alt_text("route").get_attribute("title"), "Info")
            union = p.get_by_alt_text("route").or_(p.get_by_placeholder("Search trains"))
            self.assertEqual(await union.evaluate_all("list => list.map(el => el.tagName)"), ["INPUT", "IMG"])
            with self.assertRaisesRegex(Error, "Locator scan limit exceeded"):
                await p.get_by_test_id("item").count()

    async def test_live_option_state_across_locator_batches(self):
        html = (b"<select multiple><option selected>First</option>" + b"<option>Other</option>" * 110
                + b"<option>Last</option></select>")
        async with self.page(html) as p:
            await p.get_by_role("listbox").select_option(label="Last")
            self.assertEqual(await p.get_by_role("option", selected=True).inner_text(), "Last")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", required=True, type=Path)
    params, extra = parser.parse_known_args()
    BINARY = params.dashdom.resolve(strict=True)
    unittest.main(argv=[sys.argv[0], *extra])
