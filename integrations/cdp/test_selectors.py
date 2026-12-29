"""Exercise the real Playwright selector protocol and bounded matchers on loopback."""

import argparse
from pathlib import Path
import re
import sys
import unittest

from playwright.async_api import Error, expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_locators
from locator_limits import LocatorError, Work
from locator_patterns import Pattern
from locator_xpath import Path as XPath, Tree


class SelectorLimits(unittest.TestCase):
    def test_patterns(self):
        cases = [
            (r"^a(?:b|c){2,4}d$", "abccd", True),
            (r"^a(?:b|c){2,4}d$", "abd", False),
            (r"\bcat\b", "cat!", True),
            (r"\bcat\b", "cats", False),
            (r"^\w+\s+\D+\d+$", "next stop42", True),
            (r"^a[^X-Z]+$", "aXYZ", False),
            (r"^(a+)+$", "a" * 3500 + "!", False),
            (r"^(a|aa)*b$", "a" * 3500, False),
            (r"^(a?)*b$", "b", True),
            (r"^v\d{2,}\.\d+$", "v12.3", True),
            (r"^stop\/[A-Z]$", "stop/A", True),
        ]
        for source, value, expected in cases:
            with self.subTest(pattern=source):
                self.assertEqual(Pattern(source).search(value), expected)
        self.assertTrue(Pattern("^a.b$", "imsu").search("prefix\nA\nb\nsuffix"))
        self.assertFalse(Pattern("^a.b$", "iu").search("A\nb"))

    def test_unsupported_and_limits(self):
        for source in [r"(?=a)", r"(a)\1", r"(?<=x)y", r"\p{L}", "x{100000}", "[a-",
                       "()*" * 200, "x{64}{64}", "(ab{40}){40}", "a++", "[]]", "((){64}){64}"]:
            with self.subTest(pattern=source), self.assertRaisesRegex(LocatorError, "Unsupported regular"):
                Pattern(source)
        work = Work()
        work.regex = 20
        with self.assertRaisesRegex(LocatorError, "work limit"):
            Pattern("a+", work=work).search("b" * 100)
        for source in ["//div[contains(@value,'x')]", "//li | //a", "//span[count(.)=0]",
                       "//li/attribute::id", "//li[foo()]", "//p//", "//p[", "//p;foo",
                       "/x" * 100, "//p[text()='x']/text()"]:
            with self.subTest(path=source), self.assertRaisesRegex(LocatorError, "Unsupported XPath"):
                XPath(source)
        work.xpath = 1
        with self.assertRaisesRegex(LocatorError, "work limit"):
            Tree([{"reference": "e1", "ancestors": [], "tag": "p"}], work).query(XPath("//p"))


STOPS = b"""<!doctype html><title>Rail line 09</title><main>
<ul id="east"><li class="stop start">Kyoto 12</li><li class="stop">Osaka 3</li></ul>
<ul id="west"><li class="stop">Kobe 14</li><li class="stop" hidden>  Nara   7  </li></ul>
<label for="city">Destination 1</label><input id="city" placeholder="Type station 123">
<button data-testid="book-12">Book 12</button><button disabled>Cancel</button>
<output>Waiting</output><script>
document.querySelector("button").onclick = () => document.querySelector("output").textContent = "Done";
</script></main>"""


class PlaywrightSelectors(test_locators.LocatorFixture):
    async def test_only_inserted_template_buttons_participate_in_locators(self):
        fixture = Path(__file__).resolve().parents[2] / "tests/fixtures/template-list.html"
        async with self.page(fixture.read_bytes()) as p:
            self.assertEqual(await p.locator("button").all_text_contents(),
                             ["Reserve 08:15", "Reserve 10:45"])
            self.assertEqual(await p.locator("template button").count(), 0)
            await p.locator('li:has(button:text("10:45")) > button').click(timeout=2000)
            await expect(p.locator("output")).to_have_text("Reserved 10:45", timeout=2000)

    async def test_css_text_scopes_and_actions(self):
        async with self.page(STOPS) as p:
            east = p.locator('ul:has(> li:text("Kyo")) > li:visible')
            await expect(east).to_have_text(["Kyoto 12", "Osaka 3"])
            self.assertEqual(await p.locator('li:visible:text-matches("^osaka", "i")').count(), 1)
            self.assertEqual(await p.locator('li:not(:visible)').text_content(), "  Nara   7  ")
            self.assertEqual(await p.locator('ul:has-text("NARA 7")').get_attribute("id"), "west")
            self.assertEqual(await p.locator('li:where(:visible):not(.start)').all_text_contents(),
                             ["Osaka 3", "Kobe 14"])
            self.assertEqual(await p.locator('ul:is(#west, #east):has(li:visible):not(:has(li[hidden]))')
                             .get_attribute("id"), "east")
            with self.assertRaisesRegex(Error, "strict mode violation"):
                await p.locator('li:visible:has-text("o")').click(timeout=1000)
            await p.locator('button:has-text("book"):visible').click()
            await expect(p.locator("output")).to_have_text("Done")

    async def test_css_direct_text_keeps_child_boundaries(self):
        html = b"""<button>Buy <b>now</b> please</button><button>Buy now</button>
                   <section><em>Buy</em></section><p>plain</p>"""
        async with self.page(html) as p:
            self.assertEqual(await p.locator('button:text-is("Buy")').text_content(), "Buy now please")
            self.assertEqual(await p.locator('button:text-is("please")').count(), 1)
            self.assertEqual(await p.locator('button:text-is("buy")').count(), 0)
            self.assertEqual(await p.locator('button:text-is("Buy now please")').count(), 0)
            self.assertEqual(await p.locator('section:text-is("Buy")').count(), 0)
            self.assertEqual(await p.locator('p:text-is("plain")').count(), 1)
            self.assertEqual(await p.locator('button:text("now")').all_text_contents(), ["Buy now"])
            self.assertEqual(await p.locator('button:has-text("now")').count(), 2)

    async def test_css_positions_groups_and_siblings(self):
        async with self.page(STOPS) as p:
            lists = p.locator("ul")
            await expect(lists.locator(":nth-match(li, 2)")).to_have_text(["Osaka 3", "Nara 7"])
            await expect(lists.locator('> li:text("Osaka"), :scope > li.start, > li.start')).to_have_text(
                ["Kyoto 12", "Osaka 3"])
            await expect(p.locator(":nth-match(li:visible, li.start, 2)")).to_have_text("Osaka 3")
            await expect(p.locator("li:has(+ li:visible)")).to_have_text("Kyoto 12")
            await expect(p.locator("li:visible + li")).to_have_text(["Osaka 3", "Nara 7"])
            await expect(p.locator("ul:visible ~ button")).to_have_text(["Book 12", "Cancel"])
            self.assertEqual(await p.locator("ul:visible + button").count(), 0)

    async def test_css_rejects_unsupported_or_excessive_operations(self):
        async with self.page(STOPS) as p:
            for selector, message in (("li:near(li)", "Unsupported CSS function"),
                                      (":nth-match(li,0)", "positive index"),
                                      ("li:has-text(5)", "Invalid CSS text arguments"),
                                      ('li:text-matches("(?=Book)")', "Unsupported regular expression")):
                with self.subTest(selector=selector), self.assertRaisesRegex(Error, message):
                    await p.locator(selector).count()
            self.assertEqual(await p.locator("output").text_content(), "Waiting")
        async with self.page(b"<main>" + b"x<br>" * 65 + b"</main>") as p:
            with self.assertRaisesRegex(Error, "Direct text run limit exceeded"):
                await p.locator('main:text-is("x")').count()

    async def test_axes_positions_and_scope(self):
        async with self.page(STOPS) as p:
            first = p.locator("//ul/li[1]")
            self.assertEqual(await first.all_text_contents(), ["Kyoto 12", "Kobe 14"])
            self.assertEqual(await p.locator("xpath=(//li)[2]").text_content(), "Osaka 3")
            self.assertEqual(await p.locator("xpath=/html/body/main/ul[1]/li[last()]").text_content(), "Osaka 3")
            self.assertEqual(await p.locator("xpath=//ul/li[position()=last()-1]").count(), 2)
            east = p.locator("#east")
            self.assertEqual(await east.locator("xpath=./li").count(), 2)
            self.assertEqual(await east.locator("//li").count(), 2)
            self.assertEqual(await east.locator("xpath=.//li[2]").text_content(), "Osaka 3")
            self.assertEqual(await east.locator("xpath=child::li/parent::ul").count(), 1)
            self.assertEqual(await first.locator("xpath=..").count(), 2)
            self.assertEqual(await first.first.locator("xpath=ancestor::*[1]").get_attribute("id"), "east")
            adjacent = first.first.locator("xpath=following-sibling::li[1]")
            self.assertEqual(await adjacent.text_content(), "Osaka 3")
            self.assertEqual(await adjacent.locator("xpath=preceding-sibling::li[1]").text_content(), "Kyoto 12")
            nested = p.locator("ul").filter(has=p.locator("xpath=./li[@hidden]"))
            self.assertEqual(await nested.get_attribute("id"), "west")

    async def test_predicates_and_actions(self):
        async with self.page(STOPS) as p:
            self.assertEqual(await p.locator("//li[@class='stop' and not(@hidden)]").count(), 2)
            self.assertEqual(await p.locator("//li[contains(@class,'start')]").count(), 1)
            self.assertEqual(await p.locator("//li[normalize-space(.)='Nara 7']").count(), 1)
            self.assertEqual(await p.locator("//li[starts-with(text(),'Kobe')]").count(), 1)
            self.assertEqual(await p.locator("//ul[contains(.,'Osaka')]").count(), 1)
            self.assertEqual(await p.locator("//*[@id='west']/descendant::li").count(), 2)
            await p.locator("//button[@data-testid='book-12'][text()='Book 12']").click()
            await expect(p.locator("//output")).to_have_text("Done")

    async def test_regex_locators_and_assertions(self):
        async with self.page(STOPS) as p:
            self.assertEqual(await p.get_by_role("button", name=re.compile(r"^book\s+\d+$", re.I)).count(), 1)
            self.assertEqual(await p.get_by_label(re.compile(r"Destination [1-3]")).count(), 1)
            self.assertEqual(await p.get_by_placeholder(re.compile(r"station \d{3}$")).count(), 1)
            self.assertEqual(await p.get_by_test_id(re.compile(r"^book-\d{2}$")).count(), 1)
            self.assertEqual(await p.get_by_text(re.compile(r"^(Kyoto|Kobe) \d+$")).count(), 2)
            self.assertEqual(await p.locator("li").filter(has_text=re.compile(r"^Os.ka")).count(), 1)
            await expect(p).to_have_title(re.compile(r"^Rail line [0-9]{2}$"), timeout=1200)
            await expect(p.locator("#east li")).to_have_text(
                [re.compile(r"^Kyoto \d+"), re.compile("Osaka")], timeout=1200)
            await expect(p.locator("button").first).to_have_attribute(
                "data-testid", re.compile(r"book-\d+"), timeout=1200)

    async def test_unsupported_selectors_are_errors(self):
        async with self.page(STOPS) as p:
            with self.assertRaisesRegex(Error, "Unsupported XPath"):
                await p.locator("xpath=//button[count(.)=1]").count()
            with self.assertRaisesRegex(Error, "Unsupported XPath"):
                await p.locator("xpath=//input[@value]").count()
            with self.assertRaisesRegex(Error, "Unsupported XPath"):
                await p.locator("xpath=//main[text()='Waiting']").count()
            with self.assertRaisesRegex(Error, "Unsupported regular expression"):
                await p.get_by_text(re.compile(r"(?=Book)")).count()
            self.assertEqual(await p.locator("output").text_content(), "Waiting")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", required=True, type=Path)
    params, extra = parser.parse_known_args()
    test_locators.BINARY = params.dashdom.resolve(strict=True)
    unittest.main(argv=[sys.argv[0], *extra])
