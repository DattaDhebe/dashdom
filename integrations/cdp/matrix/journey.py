"""Observe document changes, frame lifecycle and request ordering on loopback."""
import asyncio
from urllib.parse import urlsplit


async def observe(chromium, endpoint, origin):
    from playwright.async_api import Error

    browser = await chromium.connect_over_cdp(endpoint, timeout=20000)
    out = {}

    async def check(probe):
        try:
            async with asyncio.timeout(7):
                return await probe()
        except (Error, TimeoutError):
            return {"error": "client"}

    try:
        context = browser.contexts[0]
        page = await context.new_page()
        page.set_default_timeout(1800)
        page.set_default_navigation_timeout(4500)
        heading = page.locator("h1")

        async def reload():
            await page.goto(origin + "/counted")
            first = await heading.inner_text()
            await page.reload()
            return [first, await heading.inner_text()] == ["Visit 1", "Visit 2"]

        async def back():
            await page.goto(origin + "/board")
            await page.goto(origin + "/detail")
            await page.go_back()
            return page.url == origin + "/board" and await heading.inner_text() == "Stations"

        async def forward():
            await page.go_forward()
            return page.url == origin + "/detail" and await heading.inner_text() == "Detail"

        async def redirect():
            response = await page.goto(origin + "/redirect")
            previous = response.request.redirected_from if response else None
            return bool(previous and response.url == origin + "/detail" and previous.url == origin + "/redirect"
                        and previous.redirected_from is None)

        out["navigation.reload"] = await check(reload)
        out["navigation.back"] = await check(back)
        out["navigation.forward"] = await check(forward)
        out["network.redirect"] = await check(redirect)
        document = await page.goto(origin + "/journey")

        async def content():
            html = await page.content()
            return '<strong id="current">Today</strong>' in html and '<span id="obsolete"' not in html

        async def evaluate():
            await page.locator("#rename").click()
            return await page.evaluate("document.title") == "Journey 24"

        async def navigation():
            main_urls = []
            page.on("framenavigated", lambda f: main_urls.append(f.url) if f == page.main_frame else None)
            await page.locator("#navigate").click()
            return main_urls == [origin + "/travel"]

        out["navigation.content"] = await check(content)
        out["navigation.evaluate"] = await check(evaluate)
        out["lifecycle.navigation"] = await check(navigation)

        post = missing = dropped = None
        events, failures = [], []
        for event in ("response", "requestfinished", "requestfailed"):
            page.on(event, lambda r, name=event: events.append(name) if r.url == origin + "/missing" else None)
        page.on("requestfailed", lambda r: failures.append(r) if r.url == origin + "/drop" else None)

        async def request():
            nonlocal post
            async with page.expect_request(origin + "/reserve") as pending:
                await page.locator("#post").click()
            post = await pending.value
            return post.url == origin + "/reserve" and post.method == "POST" and post.resource_type == "fetch"

        async def finish():
            nonlocal missing
            async with page.expect_request_finished(predicate=lambda r: r.url == origin + "/missing") as pending:
                await page.locator("#missing").click()
            missing = await pending.value
            response = await missing.response()
            return bool(response and response.status == 404 and missing.resource_type == "xhr"
                        and events == ["response", "requestfinished"])

        async def failure():
            nonlocal dropped
            async with page.expect_event("requestfailed", predicate=lambda r: r.url == origin + "/drop") as pending:
                await page.locator("#drop").click()
            dropped = await pending.value
            return failures == [dropped] and await dropped.response() is None

        async def success():
            async with page.expect_response(origin + "/empty") as pending:
                await page.locator("#empty").click()
            response = await pending.value
            previous = await missing.response() if missing else None
            return bool(previous and response.status == 204 and response.ok and previous.status == 404 and not previous.ok)

        async def stream():
            async with page.expect_response(origin + "/gated") as pending:
                await page.locator("#gate").click()
            response = await pending.value
            await response.finished()
            # The fixture knows when it released the last byte. Avoid using the
            # total click time as a proxy for response completion.
            reader, writer = await asyncio.open_connection("127.0.0.1", urlsplit(origin).port)
            try:
                writer.write(b"GET /finished HTTP/1.0\r\n\r\n")
                await writer.drain()
                return response.ok and (await reader.readline()).startswith(b"HTTP/1.1 200 ")
            finally:
                writer.close()
                await writer.wait_closed()

        out["network.request"] = await check(request)
        out["network.navigation"] = bool(document and post and document.request.is_navigation_request()
                                         and not post.is_navigation_request())
        out["network.finish"] = await check(finish)
        out["network.failure"] = await check(failure)
        out["network.request_response"] = bool(missing and dropped and await missing.response()
                                               and await dropped.response() is None)
        out["network.success"] = await check(success)
        out["network.response_finished"] = await check(stream)
        attached, detached, child_requests = [], [], []
        page.on("frameattached", lambda f: attached.append((f, f.parent_frame)))
        page.on("framedetached", lambda f: detached.append(f))
        page.on("request", lambda r: child_requests.append(r) if r.url == origin + "/child-data" else None)

        async def attach():
            async with page.expect_event("frameattached"):
                await page.locator("#attach").click()
            return len(attached) == 1 and attached[0][1] == page.main_frame

        async def frame():
            if not attached:
                return False
            if not child_requests:
                await page.wait_for_event("request", predicate=lambda r: r.url == origin + "/child-data")
            return len(child_requests) == 1 and child_requests[0].frame == attached[0][0] != page.main_frame

        async def detach():
            if not attached:
                return False
            async with page.expect_event("framedetached"):
                await page.locator("#detach").click()
            return detached == [attached[0][0]]

        async def close():
            sibling = await context.new_page()
            closed = []
            sibling.on("close", lambda p: closed.append(p))
            await sibling.close()
            return closed == [sibling] and sibling.is_closed() and not page.is_closed()

        out["lifecycle.attach"] = await check(attach)
        out["network.frame"] = await check(frame)
        out["lifecycle.detach"] = await check(detach)
        out["lifecycle.close"] = await check(close)
    finally:
        await browser.close()
    return out
