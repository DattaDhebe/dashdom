"""Session, child frame and popup checks for the local /windows fixture."""

import asyncio

from playwright.async_api import Error

ERROR = {"error": "client"}
TIMEOUT = 1800


async def attempt(operation, fallback=ERROR, seconds=4):
    """A rejected operation must not suppress unrelated observations."""
    try:
        async with asyncio.timeout(seconds):
            return await operation
    except (Error, TimeoutError):
        return fallback


async def tab(context, url=None):
    page = await context.new_page()
    page.set_default_timeout(TIMEOUT)
    page.set_default_navigation_timeout(6000)
    if url:
        await page.goto(url)
    return page


async def sessions(browser, origin, out):
    context = browser.contexts[0]
    existing = context.pages
    first = await attempt(tab(context, origin + "/windows"), None, 12)
    page = await attempt(tab(context, origin + "/nested"), None, 12)
    out["session.new_page"] = [
        first.url == origin + "/windows" if first else None,
        page.url == origin + "/nested" if page else None,
    ]
    before = context.pages
    if first and page:
        await attempt(first.close())
    out["session.pages"] = [
        first is not page and before.count(first) == before.count(page) == 1,
        first is not None and page is not None and context.pages == existing + [page],
    ]
    if page:
        await attempt(page.goto(origin + "/windows"), None, 7)
    else:
        # A failed second navigation must not discard the first working tab.
        page = first
    original = browser.contexts
    isolated = await attempt(browser.new_context(java_script_enabled=False), None, 6)
    added = browser.contexts
    a = await attempt(tab(isolated, origin + "/windows"), None, 10) if isolated else None
    b = await attempt(tab(isolated), None, 10) if isolated else None
    out["session.new_context"] = [
        await attempt(page.title()) if page else None,
        await attempt(a.title()) if a else None,
    ]
    if isolated:
        await attempt(isolated.close())
    out["session.contexts"] = [
        isolated is not None and added == original + [isolated],
        isolated is not None and browser.contexts == original,
    ]
    out["session.context_close"] = [
        a.is_closed() if a else None,
        b.is_closed() if b else None,
        await attempt(page.title()) if page else None,
    ]
    return page


async def frames(page, origin, out):
    main = page.main_frame
    child = page.frame(name="stops")
    inner = page.frame(name="details")
    out["frame.lookup"] = [child.url == origin + "/nested" if child else False,
                           page.frame(name="unknown") is None]
    out["frame.tree"] = sorted(f.url.removeprefix(origin) for f in page.frames)
    out["frame.children"] = [[f.name for f in main.child_frames],
                             [f.name for f in child.child_frames] if child else None]
    out["frame.parent"] = [inner.parent_frame is child if inner and child else None,
                           child.parent_frame is main if child else None, main.parent_frame is None]

    async def frame_id():
        handle = await child.frame_element()
        try:
            return await handle.get_attribute("id")
        finally:
            await handle.dispose()

    scope = page.frame_locator("#departures")

    async def reserve():
        await scope.get_by_role("button", name="Reserve").click()
        return [await scope.locator("#status").text_content(), await page.locator("#status").text_content()]

    async def timetable():
        heading = scope.frame_locator("#details").get_by_role("heading", name="Timetable")
        return [await heading.text_content(), await heading.get_attribute("id")]

    async def navigate():
        target = origin + "/windows#alternate"
        await child.goto(target)
        return [child.url == target, await child.locator("h1").text_content(),
                page.url == origin + "/windows", await page.locator("h1").text_content()]

    async def detach():
        await page.locator("#remove").click()
        await page.locator("#departures").wait_for(state="detached")
        return [child.is_detached() if child else None, main.is_detached()]

    out["frame.element"] = await attempt(frame_id()) if child else None
    out["frame.scope"] = await attempt(reserve())
    out["frame.nested"] = await attempt(timetable())
    out["frame.owner"] = await attempt(scope.owner.get_attribute("title"))
    out["frame.navigate"] = await attempt(navigate(), seconds=7) if child else None
    out["frame.detached"] = await attempt(detach())


async def popups(page, origin, out):
    context = page.context
    url = origin + "/windows"
    # A fresh popup can take up to eight seconds to start its worker.
    startup = 9000

    async def receipt():
        async with page.expect_popup(timeout=startup) as event:
            await page.locator("#receipt").click(timeout=startup)
        return await event.value

    async def script_open():
        async with context.expect_page(timeout=startup) as event:
            await page.locator("#open").click(timeout=startup)
        return await event.value

    async def title(popup):
        await popup.wait_for_load_state(timeout=TIMEOUT)
        return await popup.title()

    link = await attempt(receipt(), None, 10)
    out["popup.open"] = [link is not None and link is not page,
                         await attempt(title(link)) if link else None, page.url == url]
    # An engine that follows target=_blank in the opener must still face
    # the independent script-opened popup check on the original document.
    if page.url != url:
        await attempt(page.goto(url), None, 7)
    await attempt(page.locator("#ping").click())
    opened = []
    page.on("popup", opened.append)
    observed = await attempt(script_open(), None, 10)
    out["popup.context"] = [observed is not None and observed is not page and context.pages.count(observed) == 1,
                            context.pages.count(page) == 1]
    child = observed or (opened[0] if opened else None)
    out["popup.opener"] = [await attempt(child.opener()) is page if child else None,
                           await attempt(page.opener()) is None]

    async def close(popup):
        # A context can report the new page while its document is loading.
        await popup.wait_for_load_state(timeout=4000)
        await popup.close()
        await page.locator("#ping").click(timeout=4000)
        return [popup.is_closed() and not page.is_closed(), await page.locator("#count").text_content()]

    popup = child or link
    out["popup.close"] = await attempt(close(popup), seconds=9) if popup and popup is not page else None


async def observe(chromium, endpoint, origin):
    browser = await chromium.connect_over_cdp(endpoint, timeout=15000)
    out = {}
    try:
        page = await sessions(browser, origin, out)
        if not page:
            raise RuntimeError("no window available for frame checks")
        await frames(page, origin, out)
        await popups(page, origin, out)
    finally:
        await browser.close()
    return out
