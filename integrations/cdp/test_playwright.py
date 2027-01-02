"""Drive the DashDOM MCP engine through the installed Playwright CDP client."""

import argparse
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

from playwright.async_api import async_playwright, Error

sys.path.insert(0, str(Path(__file__).resolve().parent))
import playwright_bridge as bridge

BINARY = None


class CommandQueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_discover_pages_and_send_load_only_to_the_attached_target(self):
        worker = SimpleNamespace(tools=[], tab=lambda name: None, close=lambda: None)
        browser = bridge.Browser(lambda: worker, "test", None)
        events = []

        async def record(**message):
            events.append(message)

        browser.send = record
        first = await browser.new_target("default")
        self.assertEqual([row["method"] for row in events], ["Target.attachedToTarget"])
        await browser.handle("Target.setDiscoverTargets", {"discover": True}, None)
        second = await browser.new_target("default")
        created = [row["params"]["targetInfo"]["targetId"] for row in events
                   if row["method"] == "Target.targetCreated"]
        self.assertEqual(created, [first["targetId"], second["targetId"]])
        with self.assertRaises(bridge.ProtocolError):
            await browser.handle("Target.setDiscoverTargets", {"discover": True, "filter": []}, None)
        attached = await browser.handle("Target.attachToTarget", first, None)
        await browser.handle("Page.enable", {}, attached["sessionId"])
        page, other = browser.pages[first["targetId"]], browser.pages[second["targetId"]]
        await page.update_url("https://example.org/")
        self.assertIn(dict(method="Target.targetInfoChanged", params=dict(targetInfo=page.info())), events)
        await page.emit("Page.loadEventFired")
        await other.emit("Page.loadEventFired")
        self.assertEqual([row["sessionId"] for row in events if row["method"] == "Page.loadEventFired"],
                         [page.session, attached["sessionId"], other.session])
        await browser.handle("Target.detachFromTarget", attached, None)
        self.assertFalse(browser.page_events)
        await browser.close_page(page)
        self.assertEqual(events[-1], dict(method="Target.targetDestroyed", params=first))
        await browser.handle("Target.setDiscoverTargets", {"discover": False}, None)
        await browser.close_page(other)
        self.assertEqual(events[-1]["method"], "Target.detachedFromTarget")

    async def test_bounded_page_queues_discard_unstarted_commands_on_close(self):
        browser = bridge.Browser(None, "test", None)
        started, both_started = [], asyncio.Event()

        async def hold(reply, method, params):
            started.append(reply["id"])
            if len(started) == 2:
                both_started.set()
            await asyncio.Event().wait()

        browser.execute = hold
        worker = SimpleNamespace(tools=[], tab=lambda name: None, close=lambda: None)
        first, second, third = [bridge.Document(browser, "default", worker) for _ in range(3)]
        # No yield until both queues are full. No command may outlive its target.
        for page in (first, second):
            for index in range(32):
                page.enqueue({"id": index}, "Page.getFrameTree", {})
            with self.assertRaises(bridge.ProtocolError):
                page.enqueue({"id": 32}, "Page.getFrameTree", {})
        with self.assertRaises(bridge.ProtocolError):
            third.enqueue({"id": 0}, "Page.getFrameTree", {})
        await asyncio.wait_for(both_started.wait(), 1)
        self.assertEqual(browser.pending, 64)
        await asyncio.gather(first.close(), second.close(), third.close())
        self.assertEqual(browser.pending, 0)
        self.assertEqual(started, [0, 0])
        self.assertTrue(first.runner.cancelled() and second.runner.cancelled())


class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.arrived, self.release = asyncio.Event(), asyncio.Event()

        async def serve(reader, writer):
            request = await reader.readuntil(b"\r\n\r\n")
            self.requests.append(request.split()[1])
            page = b"""<!doctype html><title>Timetable</title>
              <h1>Stations</h1><input aria-label='Stop'><button>Choose</button>
              <select multiple aria-label="Size">
                <option value="s">Small</option><option value="l">Large</option>
              </select>
              <p id='answer'>Loading</p>
              <a href="/static">Next page</a>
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
            path = request.split()[1].split(b"?")[0]
            if path in (b"/redirect", b"/hop"):
                hop = (b"302 Found\r\nLocation: /hop?ordinary=private#hidden"
                       if path == b"/redirect" else b"307 Temporary Redirect\r\nLocation: /static")
                writer.write(b"HTTP/1.1 " + hop + b"\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
                await writer.drain()
                writer.close()
                return
            if path == b"/with-child":
                page = b'<title>Parent</title><iframe name="child" src="/slow"></iframe>'
            elif path == b"/timer":
                page = b"""<button onclick="setTimeout(() => history.pushState({}, '', '/late'), 80)">Next</button>"""
            elif path == b"/events":
                page = b"""<!doctype html><title>Events</title>
                  <script>window.cancel = new AbortController()</script>
                  <button onclick="fetch('/slow?q=secret#hash',{method:'POST',body:'private'})">Load</button>
                  <button onclick="fetch('/slow',{signal:window.cancel.signal}).catch(()=>{})">Start</button>
                  <button onclick="window.cancel.abort()">Cancel</button>
                  <button onclick="const x=new XMLHttpRequest();x.open('GET','/missing?token=secret');x.send()">XHR</button>
                  <button onclick="fetch('/broken').catch(()=>{})">Fail</button>"""
            elif path == b"/slow":
                self.arrived.set()
                await self.release.wait()
                if reader.at_eof():
                    writer.close()
                    return
            elif path == b"/broken":
                writer.close()
                return
            status = {b"/missing": b"404 Not Found", b"/static": b"202 Accepted",
                      b"/slow": b"201 Created"}.get(path, b"200 OK")
            writer.write(b"HTTP/1.1 " + status + b"\r\nConnection: close\r\nContent-Type: text/html\r\n"
                         + f"Content-Length: {len(page)}\r\n\r\n".encode() + page)
            await writer.drain()
            writer.close()

        self.server = await asyncio.start_server(serve, "127.0.0.1", 0)
        self.url = f"http://127.0.0.1:{self.server.sockets[0].getsockname()[1]}/"

    async def asyncTearDown(self):
        self.release.set()
        self.server.close()
        await self.server.wait_closed()

    @asynccontextmanager
    async def browser(self, local=False, **options):
        async with bridge.endpoint(BINARY, allow_private_network=local, **options) as address, async_playwright() as pw:
            browser = await pw.chromium.connect_over_cdp(address, timeout=10000)
            try:
                yield browser
            finally:
                await browser.close()

    async def test_redirect_chain_is_redacted_and_bound_to_loader(self):
        async with self.browser(local=True) as browser:
            page = await browser.contexts[0].new_page()
            requests = []
            page.on("request", lambda r: requests.append(r.url))
            response = await page.goto(self.url + "redirect?code=hidden", timeout=7000)
            self.assertEqual(response.status, 202)
            last = response.request
            middle = last.redirected_from
            first = middle.redirected_from
            self.assertIsNone(first.redirected_from)
            self.assertEqual(first.redirected_to, middle)
            self.assertEqual(middle.redirected_to, last)
            self.assertEqual((await first.response()).status, 302)
            self.assertEqual((await middle.response()).status, 307)
            self.assertEqual(requests, [self.url + path for path in ("redirect", "hop", "static")])
            self.assertEqual(self.requests, [b"/redirect?code=hidden", b"/hop?ordinary=private", b"/static"])
            direct = await page.goto(self.url)
            self.assertIsNone(direct.request.redirected_from)

    async def test_delayed_route_event_without_followup_actions(self):
        async with self.browser(local=True) as browser:
            page = await browser.contexts[0].new_page()
            await page.goto(self.url + "timer")
            events = []
            page.on("framenavigated", lambda f: events.append(f.url))
            await page.get_by_role("button").click()
            await page.wait_for_url(self.url + "late", timeout=3000)
            self.assertEqual(events, [self.url + "late"])
            self.assertEqual(self.requests, [b"/timer"])

    async def test_commit_reply_precedes_child_completion_and_load(self):
        async with self.browser(local=True) as browser:
            page = await browser.contexts[0].new_page()
            page.set_default_timeout(6000)
            await page.goto(self.url + "static")
            await page.wait_for_load_state("load")
            loads = []
            page.on("load", lambda _: loads.append(page.url))
            parent = self.url + "with-child"
            waiting = asyncio.Event()

            async def wait_for_load():
                waiting.set()
                await page.wait_for_load_state("load")

            # Install a listener before navigation and a state wait after
            # commit. Only this test can release the outstanding child GET.
            async with page.expect_event("load") as loaded:
                try:
                    response = await page.goto(parent, wait_until="commit")
                    await asyncio.wait_for(self.arrived.wait(), 6)
                    self.assertEqual((response.url, response.status), (parent, 200))
                    self.assertEqual(loads, [])
                    pending = asyncio.create_task(wait_for_load())
                    await waiting.wait()
                    self.assertFalse(pending.done())
                finally:
                    self.release.set()
            await pending
            self.assertIs(await loaded.value, page)
            # Rechecking an already reached state needs no new event.
            await page.wait_for_load_state("load")
            self.assertEqual(loads, [parent])
            self.assertEqual(await page.frame(name="child").title(), "Timetable")
            self.assertEqual(self.requests, [b"/static", b"/with-child", b"/slow"])

    async def test_tab_progress_and_same_target_order(self):
        async with self.browser(local=True) as browser:
            context = browser.contexts[0]
            first, second = await context.new_page(), await context.new_page()
            await first.goto(self.url + "events")
            await second.goto(self.url)
            attached = await context.new_cdp_session(first)
            slow = asyncio.create_task(first.goto(self.url + "slow"))
            await asyncio.wait_for(self.arrived.wait(), 5)
            queued = asyncio.create_task(attached.send("Page.getFrameTree"))
            try:
                self.assertEqual(await asyncio.wait_for(second.title(), 3), "Timetable")
                self.assertFalse(queued.done())
                self.assertFalse(slow.done())
            finally:
                self.release.set()
                await slow
            self.assertEqual((await queued)["frameTree"]["frame"]["url"], self.url + "slow")

    async def test_cancelled_fetch_emits_one_failure(self):
        async with self.browser(local=True) as browser:
            page = await browser.contexts[0].new_page()
            page.set_default_timeout(5000)
            await page.goto(self.url + "events")
            failed, responses = [], []
            page.on("requestfailed", lambda request: failed.append(request.url))
            page.on("response", lambda response: responses.append(response.url))
            async with page.expect_event("requestfailed"):
                await page.get_by_role("button", name="Start").click()
                await asyncio.wait_for(self.arrived.wait(), 3)
                await page.get_by_role("button", name="Cancel").click()
            self.release.set()
            self.assertEqual(await page.title(), "Events")
            self.assertEqual(failed, [self.url + "slow"])
            self.assertEqual(responses, [])

    async def test_subrequest_completion_events(self):
        async with self.browser(local=True) as browser:
            page = await browser.contexts[0].new_page()
            page.set_default_timeout(5000)
            await page.goto(self.url + "events")
            events = []
            for event in ("request", "response", "requestfinished", "requestfailed"):
                page.on(event, lambda item, name=event: events.append((name, item.url)))
            async with page.expect_response(self.url + "slow") as received:
                await page.get_by_role("button", name="Load").click()
                await asyncio.wait_for(self.arrived.wait(), 3)
                self.assertEqual(events, [])
                self.release.set()
            response = await received.value
            await response.finished()
            self.assertEqual((response.status, response.request.resource_type), (201, "fetch"))
            self.assertEqual(response.request.method, "POST")
            self.assertEqual(response.headers, {})
            self.assertIsNone(response.request.post_data)
            async with page.expect_response(self.url + "missing") as missing:
                await page.get_by_role("button", name="XHR").click()
            other = await missing.value
            await other.finished()
            self.assertEqual((other.status, other.request.resource_type), (404, "xhr"))
            async with page.expect_event("requestfailed") as failure:
                await page.get_by_role("button", name="Fail").click()
            self.assertEqual((await failure.value).url, self.url + "broken")
            self.assertEqual(events, [
                (name, self.url + path) for path in ("slow", "missing")
                for name in ("request", "response", "requestfinished")
            ] + [("request", self.url + "broken"), ("requestfailed", self.url + "broken")])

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

    async def test_native_history_reload_and_document_lifecycle(self):
        async with self.browser(local=True) as browser:
            page = await browser.contexts[0].new_page()
            page.set_default_timeout(4000)
            self.assertIsNone(await page.go_back())
            await page.goto(self.url)
            self.assertIsNone(await page.go_back())
            cdp = await page.context.new_cdp_session(page)
            first = await cdp.send("Page.getNavigationHistory")
            await page.goto(self.url + "static")
            self.assertEqual((await page.go_back()).status, 200)
            self.assertEqual(page.url, self.url)
            handle = await page.locator("h1").element_handle()
            self.assertEqual((await page.reload(wait_until="domcontentloaded")).status, 200)
            with self.assertRaises(Error):
                await handle.inner_text()
            history = await cdp.send("Page.getNavigationHistory")
            self.assertEqual(history["currentIndex"], 0)
            self.assertEqual(len(history["entries"]), 2)
            self.assertEqual(first["entries"][0]["id"], history["entries"][0]["id"])
            self.assertEqual((await page.go_forward()).status, 202)
            self.assertIsNone(await page.go_forward())
            self.assertEqual(await page.locator("h1").inner_text(), "Stations")
            self.assertEqual(self.requests, [b"/", b"/static", b"/", b"/", b"/static"])

    async def test_native_same_document_history_and_branch(self):
        async with self.browser(local=True) as browser:
            page = await browser.contexts[0].new_page()
            page.set_default_timeout(4000)
            await page.goto(self.url)
            field = page.get_by_label("Stop")
            await field.fill("Paris")
            await page.get_by_role("button").click()
            await page.wait_for_url(self.url + "chosen")
            await page.get_by_role("button").click()
            cdp = await page.context.new_cdp_session(page)
            history = await cdp.send("Page.getNavigationHistory")
            self.assertEqual(history["currentIndex"], 2)
            self.assertEqual(len({e["id"] for e in history["entries"]}), 3)
            self.assertIsNone(await page.go_back())
            self.assertEqual(page.url, self.url + "chosen")
            self.assertIsNone(await page.go_back())
            self.assertEqual(page.url, self.url)
            self.assertIsNone(await page.go_forward())
            self.assertEqual(await field.input_value(), "Paris")
            self.assertIsNone(await page.goto(self.url + "chosen#stop"))
            self.assertIsNone(await page.go_forward())
            with self.assertRaises(Error):
                await cdp.send("Page.navigateToHistoryEntry", {"entryId": history["entries"][2]["id"]})
            self.assertEqual(self.requests, [b"/"])

    async def test_redacted_history_and_failed_navigation(self):
        async with self.browser(local=True) as browser:
            page = await browser.contexts[0].new_page()
            page.set_default_timeout(4000)
            secret = "token=fixture"
            await page.goto(self.url + "?" + secret)
            cdp = await page.context.new_cdp_session(page)
            before = await cdp.send("Page.getNavigationHistory")
            self.assertNotIn("fixture", str(before))
            with self.assertRaises(Error):
                await page.goto(self.url + "missing")
            with self.assertRaises(Error):
                await cdp.send("Page.reload", {"scriptToEvaluateOnLoad": "noop()"})
            with self.assertRaises(Error):
                await cdp.send("Page.navigateToHistoryEntry", {"entryId": True})
            self.assertEqual(before, await cdp.send("Page.getNavigationHistory"))
            await page.reload()
            self.assertEqual(self.requests, [b"/?token=fixture", b"/missing", b"/?token=fixture"])

    async def test_link_new_document_and_direct_traversal(self):
        async with self.browser(local=True) as browser:
            page = await browser.contexts[0].new_page()
            page.set_default_timeout(5000)
            await page.goto(self.url)
            cdp = await page.context.new_cdp_session(page)
            link = page.get_by_role("link", name="Next page")
            old = await link.element_handle()
            await link.click()
            await page.wait_for_url(self.url + "static")
            with self.assertRaises(Error):
                await old.inner_text()
            await page.get_by_role("button").click()
            self.assertIsNone(await page.go_back())
            self.assertEqual(page.url, self.url + "static")
            await cdp.send("DashDOM.back")
            self.assertEqual(page.url, self.url)
            self.assertEqual((await page.go_forward()).status, 202)
            self.assertEqual(self.requests, [b"/", b"/static", b"/", b"/static"])

    @unittest.skipUnless(sys.platform == "win32", "Requires Windows Job Objects")
    async def test_windows_job_per_page(self):
        async with self.browser(local=True, windows_job=True) as browser:
            page = await browser.contexts[0].new_page()
            await page.goto(self.url)
            self.assertEqual(await page.title(), "Timetable")
            await page.close()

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
