"""Drive the local test board with the public Python Playwright API."""


async def observe(chromium, endpoint, origin):
    from playwright.async_api import Error

    async def read(operation):
        # A failed non-mutating read should not hide unrelated subsequent checks.
        try:
            return await operation
        except Error:
            return {"error": "client"}

    out = {}
    browser = await chromium.connect_over_cdp(endpoint, timeout=20000)
    disconnected = []
    browser.on("disconnected", lambda _: disconnected.append(True))
    try:
        out["session.connect"] = [browser.is_connected(), bool(browser.contexts)]
        page = await browser.contexts[0].new_page()
        page.set_default_timeout(5000)
        events = []
        page.on("domcontentloaded", lambda _: events.append("domcontentloaded"))
        page.on("load", lambda _: events.append("load"))
        response = await page.goto(origin + "/board", timeout=20000)
        out["navigation.goto"] = [response.status, response.url == origin + "/board"]
        out["navigation.title"] = await page.title()
        out["lifecycle.dom"] = events.copy()
        heading = page.get_by_role("heading", name="Stations", level=1)
        out["locator.role"] = await heading.get_attribute("id")
        city = page.get_by_text("Kyoto", exact=True)
        out["locator.text"] = [await city.count(), await city.inner_text()]
        field = page.get_by_label("Destination")
        out["locator.label"] = await field.get_attribute("id")
        out["locator.placeholder"] = await page.get_by_placeholder("Train number").get_attribute("id")
        out["locator.alt"] = await page.get_by_alt_text("Station map").get_attribute("title")
        out["locator.title"] = await page.get_by_title("Local map").get_attribute("id")
        status = page.get_by_test_id("status")
        out["locator.test_id"] = await status.text_content()
        stops = page.locator(".stop")
        out["locator.nth"] = [await stops.nth(1).inner_text(), await stops.nth(3).count()]
        out["read.count"] = [await stops.count(), await page.locator(".absent").count()]
        out["read.inner_texts"] = await read(stops.all_inner_texts())
        out["read.attribute"] = [await field.get_attribute("data-flag"), await field.get_attribute("data-other")]
        await field.fill("Kyoto")
        out["action.fill"] = await page.locator("#mirror").text_content()
        out["read.input_value"] = [await field.input_value(), await field.get_attribute("value")]
        await field.select_text()
        await page.keyboard.insert_text("G24")
        out["action.select_text"] = await field.input_value()
        mirror = page.locator("#mirror")
        await page.keyboard.press("Tab")
        focused = await mirror.text_content()
        await page.keyboard.insert_text("京都")
        out["keyboard.insert"] = [await page.locator("#service").input_value(), await mirror.text_content()]
        await page.keyboard.press("Shift+Tab")
        out["keyboard.press"] = [focused, await mirror.text_content()]
        async with page.expect_response(origin + "/reserve") as pending:
            await page.locator("#reserve").click()
        confirmation = await pending.value
        out["network.response"] = [confirmation.status, confirmation.request.method,
                                   confirmation.request.url == origin + "/reserve"]
        out["action.click"] = await status.text_content()
        late = page.locator("#late")
        before = await late.count()
        await page.locator("#start").click()
        await late.wait_for(state="attached")
        out["wait.locator"] = [before, await late.text_content()]
        loads = events.count("load")
        await page.locator("#route").click()
        out["navigation.url"] = [page.url == origin + "/chosen"]
        out["lifecycle.load"] = [loads, events.count("load")]
    finally:
        await browser.close()
    out["session.disconnect"] = [len(disconnected), browser.is_connected()]
    return out
