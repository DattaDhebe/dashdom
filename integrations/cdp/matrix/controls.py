"""Exercise the control, keyboard and waiting contracts on the local train form."""

import asyncio
import time


async def observe(chromium, endpoint, origin):
    from playwright.async_api import Error, TimeoutError as ClientTimeout

    async def measure(operation, seconds=3):
        try:
            async with asyncio.timeout(seconds):
                return await operation()
        except Exception:
            # A rejected operation or missing response must not erase later evidence.
            return {"error": "client"}

    async def timed_out(operation):
        started = time.monotonic()
        try:
            await operation
        except ClientTimeout:
            # Allow scheduler jitter but reject a timeout at the runner's deadline.
            return [True, 0.3 <= time.monotonic() - started < 2.0]
        return [False, False]

    async def trigger(wait, button):
        # Install the listener before the gesture and always settle both tasks.
        pending = asyncio.create_task(wait)
        try:
            await asyncio.sleep(0)
            await button.click()
            return await pending
        finally:
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)

    out = {}
    browser = await chromium.connect_over_cdp(endpoint, timeout=12000)
    try:
        context = browser.contexts[0]
        page = await context.new_page()
        page.set_default_timeout(1800)
        await page.goto(origin + "/controls", timeout=8000)
        locate = page.locator

        async def clear():
            field = locate("#clear")
            before = await field.input_value()
            await field.clear()
            return [before, await field.input_value(), await locate("#mirror").text_content()]

        async def focus():
            await page.get_by_label("Destination").focus()
            return await locate("#focused").text_content()

        async def blur():
            field = locate("#leaving")
            await field.focus()
            await field.blur()
            return await locate("#blurred").text_content()

        async def check():
            box = locate("#notify")
            before = await box.is_checked()
            await box.check()
            await box.check()
            return [before, await box.is_checked(), await locate("#changes").text_content()]

        async def uncheck():
            box = locate("#meal")
            before = await box.is_checked()
            await box.uncheck()
            await locate("#confirm").click()
            return [before, await box.is_checked(), await locate("#submitted").text_content()]

        async def select():
            values = await locate("#trains").select_option(label=["Express", "Local"])
            return [values, await locate("#selection").text_content()]

        async def dispatch():
            await locate("#signal").dispatch_event("station", {"bubbles": True})
            return await locate("#stations").text_content()

        async def type_keys():
            field = locate("#typed")
            await field.focus()
            await page.keyboard.type("G24")
            return [await locate("#presses").text_content(), await field.input_value()]

        async def down():
            await locate("#held").focus()
            try:
                await page.keyboard.down("Shift")
                await page.keyboard.press("a")
                return await locate("#shifted").text_content()
            finally:
                try:
                    await page.keyboard.up("Shift")
                except Error:
                    pass  # Release has its own independent contract.

        async def up():
            await locate("#released").focus()
            await page.keyboard.down("Shift")
            await page.keyboard.up("Shift")
            await page.keyboard.press("b")
            return await locate("#released-keys").text_content()

        async def field_press():
            await locate("#typed").focus()
            await locate("#code").press("Enter")
            return await locate("#field-key").text_content()

        async def sequential():
            field = locate("#sequence")
            await field.select_text()
            await field.press_sequentially("G24")
            return [await locate("#edits").text_content(), await field.input_value()]

        async def wait_event():
            statuses = []

            def matches(response):
                statuses.append(response.status)
                return response.url == origin + "/controls/matched"

            response = await trigger(page.wait_for_event("response", predicate=matches), locate("#events"))
            return [statuses, response.status, response.url == origin + "/controls/matched"]

        async def wait_url():
            before = page.url == origin + "/controls"
            await trigger(page.wait_for_url(origin + "/chosen"), locate("#route"))
            return [before, page.url == origin + "/chosen"]

        async def wait_load():
            gated = await context.new_page()
            gated.set_default_timeout(3000)
            loads = []
            gated.on("load", lambda _: loads.append(True))
            await gated.goto(origin + "/controls/load", wait_until="commit")
            before = len(loads)
            await gated.wait_for_load_state("load")
            return [before, len(loads), await gated.locator("#script-result").text_content()]

        async def action_timeout():
            page.set_default_timeout(600)
            try:
                return await timed_out(locate("#missing").click())
            finally:
                page.set_default_timeout(1800)

        async def navigation_timeout():
            stalled = await context.new_page()
            normal = await context.new_page()
            context.set_default_navigation_timeout(600)
            try:
                result = await timed_out(stalled.goto(origin + "/controls/stall"))
                response = await normal.goto(origin + "/controls")
                return [*result, response.status, normal.url == origin + "/controls"]
            finally:
                context.set_default_navigation_timeout(5000)

        out["action.clear"] = await measure(clear)
        out["action.focus"] = await measure(focus)
        out["action.blur"] = await measure(blur)
        out["action.check"] = await measure(check)
        out["action.uncheck"] = await measure(uncheck)
        out["action.select"] = await measure(select)
        out["action.dispatch"] = await measure(dispatch)
        out["keyboard.type"] = await measure(type_keys)
        out["keyboard.down"] = await measure(down)
        out["keyboard.up"] = await measure(up)
        out["keyboard.field_press"] = await measure(field_press)
        out["keyboard.sequential"] = await measure(sequential)
        out["wait.event"] = await measure(wait_event)
        out["wait.url"] = await measure(wait_url)
        out["wait.load"] = await measure(wait_load, 5)
        out["wait.action_timeout"] = await measure(action_timeout)
        out["wait.navigation_timeout"] = await measure(navigation_timeout, 5)
    finally:
        await browser.close()
    return out
