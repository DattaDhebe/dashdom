"""Regression checks for bounded element reads and native label activation."""

import argparse
from pathlib import Path
import sys
import unittest
from unittest.mock import AsyncMock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_locators
from locator_limits import LocatorError, UNDEFINED
from locator_query import Query
from locator_values import callback, decode, expectation, property_read
from locators import LocatorRuntime
from playwright.async_api import expect


class Values(unittest.IsolatedAsyncioTestCase):
    async def test_page_assertions_use_one_snapshot_without_scanning_the_dom(self):
        page = AsyncMock()
        page.call.return_value = dict(url="http://127.0.0.1/elements", title="Updated", revision=2)
        runtime = LocatorRuntime(page)
        for key in ("title", "url"):
            page.reset_mock()
            params = dict(functionText="injected.expect(elements[0], options)",
                          arg=dict(expression="to.have." + key,
                                   expectedText=[dict(string=page.call.return_value[key])]))
            response = await runtime.resolve(params)
            self.assertTrue(decode(response["result"]["value"])["matches"])
            page.call.assert_awaited_once_with("dashdom_snapshot")
            page.update_url.assert_awaited_once_with(page.call.return_value["url"])
            with self.assertRaises(LocatorError):
                await runtime.resolve(params, scope=object())

    def test_omitted_checkbox_options_and_explicit_false_are_distinct(self):
        row = dict(tag="input", role="checkbox", attributes={}, checked=True)
        for target in (UNDEFINED, {}, {"checked": UNDEFINED, "indeterminate": UNDEFINED},
                       {"checked": True, "indeterminate": UNDEFINED}):
            result = expectation([row], dict(expression="to.be.checked", expectedValue=target))
            self.assertTrue(result["matches"])
        result = expectation([row], dict(expression="to.be.checked", expectedValue={"checked": False}))
        self.assertFalse(result["matches"])
        with self.assertRaises(LocatorError):
            expectation([row], dict(expression="to.be.checked", expectedValue={"checked": 1}))

    def test_inner_text_and_content_have_different_boundaries(self):
        row = dict(tag="p", attributes={}, text=" One  \n Two staff ", text_truncated=False,
                   inner_text=" One  \n Two ")
        self.assertEqual(property_read([row], "el => el.textContent", False), " One  \n Two staff ")
        self.assertEqual(property_read([row], "el => el.innerText", False), "One Two")
        options = dict(expression="to.have.text", expectedText=[dict(string="One Two")])
        self.assertFalse(expectation([row], options)["matches"])
        self.assertTrue(expectation([row], dict(options, useInnerText=True))["matches"])
        with self.assertRaises(LocatorError):
            callback(row, {"callbackText": "result: element3.innerHTML"})
        with self.assertRaises(LocatorError):
            property_read([dict(row, text_truncated=True)], "el => el.innerText", False)

    async def test_descriptions_follow_reference_order_without_partial_text(self):
        query = Query(None)
        query.cache["[id]"] = [
            dict(attributes=dict(id=key), text=value, text_truncated=False)
            for key, value in [("a", "North"), ("b", "  Gate  5"), ("a", "South")]
        ]
        row = dict(attributes={"aria-describedby": "b missing a b"})
        self.assertEqual(await query.description(row), "Gate 5 North")
        query.cache["[id]"][1]["text_truncated"] = True
        with self.assertRaises(LocatorError):
            await query.description(row)
        row["attributes"]["aria-describedby"] = " ".join(str(i) for i in range(17))
        with self.assertRaises(LocatorError):
            await query.description(row)

    async def test_checked_uses_live_values_and_excludes_arbitrary_aria_roles(self):
        rows = [
            dict(tag="input", attributes=dict(type="radio"), checked=True),
            dict(tag="option", selected=True),
            dict(tag="input", attributes=dict(type="checkbox", checked=""), checked=False),
            dict(tag="option", selected=False),
            dict(tag="input", attributes=dict(role="checkbox"), checked=True),
        ]
        query = Query(None)
        query.cache["input,select,option"] = rows
        self.assertEqual(await query.css(":checked"), rows[:2])
        self.assertEqual(await query.css("input:checked"), rows[:1])
        self.assertEqual(await query.css("option:checked"), rows[1:2])


class ElementReads(test_locators.LocatorFixture):
    async def test_live_reads_and_filtered_markup(self):
        fixture = b"""<main><p> North <span hidden>Sales</span></p>
          <input name="token" value="omit-token"><script>/* omit-script */</script>
          <a href="#north" onclick="return false" data-note="omit-note">North</a>
          <output data-state="ready"></output><output data-state="omit-state"></output></main>"""
        async with self.page(fixture) as page:
            self.assertEqual(await page.locator("p").inner_text(), "North")
            self.assertEqual(await page.locator("p").text_content(), " North Sales")
            self.assertEqual(await page.locator("p").inner_html(), ' North <span hidden="">Sales</span>')
            fragment = await page.locator("main").inner_html()
            self.assertNotIn("omit-", fragment)
            self.assertNotIn("onclick", fragment)
            self.assertEqual(await page.locator("a").get_attribute("href"), "#north")
            self.assertEqual(await page.locator("a").evaluate("node => node.href"), page.url + "#north")
            await expect(page.locator("output").first).to_have_attribute("data-state", "ready")
            self.assertIsNone(await page.locator("output").last.get_attribute("data-state"))

    async def test_label_default_action_respects_association_cancellation_and_disabled_state(self):
        fixture = b"""<label id="external" for="box">Track changes</label>
          <input id="box" type=checkbox><label id="wrapped">Updates<input type=checkbox></label>
          <label id="blocked" for="box">Cancel</label>
          <label id="locked" for="off">Locked</label><input disabled type=checkbox id="off">
          <output>0</output><script>
          document.getElementById('blocked').onclick = e => e.preventDefault();
          let changes = 0;
          document.addEventListener('change', () => document.querySelector('output').textContent = ++changes);
          </script>"""
        async with self.page(fixture) as page:
            for selector in ("#external", "#wrapped", "#blocked", "#locked"):
                await page.locator(selector).click()
            self.assertTrue(await page.locator("#box").is_checked())
            self.assertTrue(await page.locator("#wrapped input").is_checked())
            self.assertFalse(await page.locator("#off").is_checked())
            self.assertEqual(await page.locator("output").text_content(), "2")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path, required=True)
    args, extra = parser.parse_known_args()
    test_locators.BINARY = args.dashdom.resolve(strict=True)
    unittest.main(argv=[sys.argv[0], *extra])
