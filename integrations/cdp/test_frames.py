"""Real Playwright frame routing and isolation against local HTTP fixtures."""

import argparse
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import sys
import unittest

from playwright.async_api import Error, async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from playwright_bridge import endpoint

BINARY = None


class HttpFixture(unittest.IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def page(self, routes):
        self.requests = []
        self.methods = []
        self.foreign = []

        async def respond(reader, writer):
            try:
                request = await reader.readuntil(b"\r\n\r\n")
                self.methods.append(request.split()[0].decode())
                path = request.split()[1].decode()
                remote = writer.get_extra_info("sockname")[1] == foreign.sockets[0].getsockname()[1]
                (self.foreign if remote else self.requests).append(path)
                headers, body = routes.get(path, ("", "Unregistered path"))
                status = "302 Found" if headers.startswith("Location:") else "200 OK"
                body = body.replace("@other", self.other).encode()
                headers = headers.replace("@other", self.other)
                writer.write(f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\n"
                             f"{headers}Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
                await writer.drain()
            finally:
                writer.close()

        async with (await asyncio.start_server(respond, "127.0.0.1", 0) as server,
                    await asyncio.start_server(respond, "127.0.0.1", 0) as foreign,
                    endpoint(BINARY, allow_private_network=True) as address,
                    async_playwright() as pw):
            self.origin = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
            self.other = f"http://127.0.0.1:{foreign.sockets[0].getsockname()[1]}"
            browser = await pw.chromium.connect_over_cdp(address, timeout=20000)
            try:
                page = await browser.contexts[0].new_page()
                page.set_default_timeout(6000)
                await page.goto(self.origin + "/")
                yield page
                self.assertEqual(self.foreign, [])
            finally:
                await browser.close()


class FrameTests(HttpFixture):
    async def test_owner_name_and_blocked_popup_preserve_child_state(self):
        routes = {
            "/": ("", """<iframe id=basket src="/basket"></iframe>
                <button id=rename>Rename</button><button id=change>Change</button>
                <script>
                const owner = document.querySelector('iframe');
                document.querySelector('#rename').onclick = () => owner.setAttribute('name', 'other');
                document.querySelector('#change').onclick = () => owner.setAttribute('src', '/new');
                </script>"""),
            "/basket": ("", '<input><a href="/unused" target="_blank">Receipt</a>'),
            "/new": ("", "<title>Replacement</title>"),
        }
        async with self.page(routes) as page:
            child = page.frame(name="basket")
            await child.locator("input").fill("one")
            await child.get_by_role("link").click()
            self.assertEqual(child.url, self.origin + "/basket")
            self.assertEqual(page.context.pages, [page])
            await page.locator("#rename").click()
            self.assertEqual(await page.locator("iframe").get_attribute("name"), "other")
            self.assertIs(page.frame(name="basket"), child)
            self.assertEqual(await child.locator("input").input_value(), "one")
            await page.locator("#change").click()
            self.assertTrue(child.is_detached())
            self.assertEqual(await page.frame(name="other").title(), "Replacement")
            self.assertEqual(self.requests, ["/", "/basket", "/new"])

    async def test_child_edit_navigation_only_replaces_the_child_document(self):
        routes = {
            "/": ("", '<title>Order</title><iframe name=basket src="/basket"></iframe>'),
            "/basket": ("", """<form action="/done" method="post">
                <input oninput="this.form.requestSubmit()">
            </form>"""),
            "/done": ("", "<title>Submitted</title>"),
        }
        async with self.page(routes) as page:
            child = page.frame(name="basket")
            navigated = []
            page.on("framenavigated", navigated.append)
            async with page.expect_event("framenavigated", predicate=lambda frame: frame is child):
                await page.frame_locator("iframe").locator("input").fill("one")
            self.assertEqual(await child.title(), "Submitted")
            self.assertEqual(child.url, self.origin + "/done")
            self.assertEqual(navigated, [child])
            self.assertEqual(await page.title(), "Order")
            self.assertEqual(self.requests, ["/", "/basket", "/done"])
            self.assertEqual(self.methods, ["GET", "GET", "POST"])

    async def test_same_url_post_from_edit_replaces_child_and_navigation_context(self):
        routes = {
            "/": ("", """<title>Order</title><iframe name=basket src="/child"></iframe>
                <form action="/" method="post">
                  <input oninput="this.form.requestSubmit()">
                  <select onchange="this.form.requestSubmit()">
                    <option value=a>A</option><option value=b>B</option>
                  </select>
                  <button type=button onclick="this.form.requestSubmit()">Send</button>
                </form>"""),
            "/child": ("", "<title>Basket</title>"),
        }
        async with self.page(routes) as page:
            navigated, reported = [], []
            page.on("framenavigated", navigated.append)
            page.on("request", lambda request: reported.append(request.url))
            for action in (
                lambda: page.locator("input").fill("one"),
                lambda: page.locator("select").select_option("b"),
                lambda: page.locator("button").dispatch_event("click"),
            ):
                old = page.frame(name="basket")
                navigated.clear()
                # Editing callbacks finish in the old context. Observe the
                # replacement itself since the POST keeps the exact same URL.
                async with page.expect_event("framenavigated", predicate=lambda frame: frame is page.main_frame):
                    await action()
                await page.wait_for_load_state()
                self.assertEqual(await page.title(), "Order")
                self.assertEqual(page.url, self.origin + "/")
                self.assertTrue(old.is_detached())
                child = page.frame(name="basket")
                self.assertEqual(navigated, [page.main_frame, child])
                self.assertEqual(await child.title(), "Basket")
            # The adapter can attribute the new iframe GET, but cannot
            # reconstruct the triggering POST from history or replay it.
            self.assertEqual(reported, [self.origin + "/child"] * 3)
            self.assertEqual(self.requests, ["/", "/child"] * 4)
            self.assertEqual(self.methods, ["GET", "GET"] + ["POST", "GET"] * 3)

    async def test_delayed_owner_focus_and_separate_sessions(self):
        routes = {
            "/": ("", """<title>Parent</title><input><button>Remove</button>
                <script>
                localStorage.setItem('mode', 'parent');
                document.querySelector('button').onclick = () => document.querySelector('iframe').remove();
                setTimeout(() => {
                  const f = document.createElement('iframe');
                  f.setAttribute('name', 'basket');
                  f.setAttribute('src', '/child');
                  document.body.appendChild(f);
                }, 175);
                </script>"""),
            "/child": ("", """<title>Basket</title><input><p></p>
                <script>
                document.querySelector('p').textContent = localStorage.getItem('mode') || 'empty';
                </script><button onclick="fetch('/price')">Price</button>"""),
            "/price": ("", "12"),
        }
        async with self.page(routes) as page:
            if page.frame(name="basket") is None:
                await page.wait_for_event("framenavigated", predicate=lambda f: f.name == "basket")
            child = page.frame(name="basket")
            self.assertIsNotNone(child)
            self.assertEqual(await child.title(), "Basket")
            self.assertEqual(await page.title(), "Parent")
            self.assertEqual(await child.locator("p").text_content(), "empty")
            async with page.expect_response(self.origin + "/price") as response:
                await child.locator("button").click()
            self.assertIs((await response.value).frame, child)
            await page.locator("input").fill("parent")
            field = page.frame_locator("iframe").locator("input")
            await field.focus()
            await page.keyboard.type("bus")
            self.assertEqual(await field.input_value(), "bus")
            self.assertEqual(await page.locator("input").input_value(), "parent")
            session = await page.context.new_cdp_session(page)
            tree = (await session.send("Page.getFrameTree"))["frameTree"]
            frame_id = tree["childFrames"][0]["frame"]["id"]
            await page.get_by_role("button").click()
            self.assertTrue(child.is_detached())
            with self.assertRaises(Error):
                await session.send("Page.navigate", {"frameId": frame_id, "url": self.origin + "/gone"})
            self.assertEqual(self.requests, ["/", "/child", "/price"])

    async def test_parent_and_response_policies(self):
        denied = "<script>fetch('/disallowed')</script>"
        routes = {
            "/": ("", """<iframe src="@other/direct"></iframe>
                <iframe src="/private?key=value"></iframe><iframe src="/ignored" sandbox></iframe>
                <iframe srcdoc="override" src="/fallback"></iframe>
                <iframe src="/denied"></iframe><iframe src="/ancestors"></iframe>
                <iframe name=allowed src="/allowed"></iframe>
                <button onclick="this.textContent='Changed'">Click</button>"""),
            "/denied": ("X-Frame-Options: DENY\r\n", denied),
            "/ancestors": ("Content-Security-Policy: frame-ancestors 'none'\r\n", denied),
            "/allowed": ("Content-Security-Policy: frame-ancestors 'self'\r\nX-Frame-Options: SAMEORIGIN\r\n",
                         "<title>Visible</title>"),
            "/blocked": ("Content-Security-Policy: frame-src 'none'\r\n", '<iframe src="/blocked-child"></iframe>'),
        }
        async with self.page(routes) as page:
            self.assertEqual([f.name for f in page.main_frame.child_frames], ["allowed"])
            self.assertEqual(await page.frame(name="allowed").title(), "Visible")
            await page.get_by_role("button").click()
            await page.goto(self.origin + "/blocked")
            self.assertEqual(page.frames, [page.main_frame])
            self.assertEqual(self.requests, ["/", "/denied", "/ancestors", "/allowed", "/blocked"])

    async def test_child_navigation_origin_and_redirects(self):
        routes = {
            "/": ("", '<title>Main</title><iframe name=child src="/child"></iframe>'),
            "/child": ("", "<title>Original</title>"),
            "/redirect": ("Location: @other/next\r\n", ""),
            "/local": ("Location: /second\r\n", ""),
            "/second": ("", "<title>New</title>"),
        }
        async with self.page(routes) as page:
            child = page.frame(name="child")
            for url in (self.other + "/direct", self.origin + "/redirect"):
                with self.assertRaisesRegex(Error, "Navigation blocked or failed"):
                    await child.goto(url)
            await child.goto(self.origin + "/local")
            self.assertEqual(await child.title(), "New")
            self.assertEqual(await page.title(), "Main")
            self.assertEqual(self.requests, ["/", "/child", "/redirect", "/local", "/second"])

    async def test_depth_live_session_and_start_limits(self):
        routes = {
            "/": ("", '<iframe src="/one"></iframe>'),
            "/one": ("", '<iframe src="/two"></iframe>'),
            "/two": ("", '<iframe src="/three"></iframe>'),
            "/many": ("", """<iframe src=/a></iframe><iframe src=/b></iframe><iframe src=/c></iframe>
                <iframe src=/d></iframe><iframe src=/e></iframe><button>Next</button>
                <script>
                let i = 0;
                document.querySelector('button').onclick = () => {
                  document.querySelector('iframe').setAttribute('src', '/new' + (++i));
                };
                </script>"""),
        }
        async with self.page(routes) as page:
            self.assertEqual(len(page.frames), 3)
            self.assertEqual(self.requests, ["/", "/one", "/two"])
            await page.goto(self.origin + "/many")
            self.assertEqual(len(page.main_frame.child_frames), 4)
            for _ in range(5):
                await page.locator("button").click()
            self.assertEqual(self.requests[3:], ["/many", "/a", "/b", "/c", "/d",
                                                 "/new1", "/new2", "/new3", "/new4"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", required=True, type=Path)
    params, extra = parser.parse_known_args()
    BINARY = params.dashdom.resolve(strict=True)
    unittest.main(argv=[sys.argv[0], *extra])
