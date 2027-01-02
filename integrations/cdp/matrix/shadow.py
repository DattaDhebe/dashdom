"""Open-root observations with the public Python Playwright client."""

from elements import attempt


async def observe(chromium, endpoint, origin):
    out = {}
    browser = await chromium.connect_over_cdp(endpoint, timeout=20000)
    try:
        page = await browser.contexts[0].new_page()
        page.set_default_timeout(3000)
        await page.goto(origin + "/shadow", timeout=10000)
        board = page.locator("#board")
        ticket = page.locator("#ticket")
        heading = page.get_by_test_id("heading")
        destination = page.get_by_label("Destination", exact=True)
        reserve = ticket.get_by_role("button", name="Reserve", exact=True)
        receipt = page.get_by_test_id("receipt")

        out["ready"] = await page.locator("#status").text_content()
        out["declarative"] = await attempt(heading.text_content)
        out["text"] = await attempt(page.get_by_text("Weekend board", exact=True).count)
        out["scoped"] = await attempt(board.locator(".route").all_text_contents)
        out["xpath"] = await attempt(page.locator('xpath=//p[@class="route"]').all_text_contents)
        out["local_xpath"] = await attempt(board.locator("ul").locator("xpath=.//li").all_text_contents)
        out["sibling"] = await attempt(board.locator("h2:visible + p.route").all_text_contents)
        out["empty"] = await attempt(board.locator(".missing").all_text_contents)
        out["nested"] = await attempt(page.locator("#ticket #actions button").all_text_contents)
        out["closed"] = await attempt(page.locator(".sealed").count)
        out["attribute"] = await attempt(lambda: heading.get_attribute("data-note"))

        async def host_text():
            return [await board.filter(has_text="Weekend board").count(),
                    await page.locator('#board:has-text("Weekend board")').count(),
                    (await board.text_content()).strip()]
        out["host_text"] = await attempt(host_text)

        async def union():
            return [await heading.or_(page.locator("#remove")).first.text_content(),
                    await page.locator("#remove, h2").all_text_contents()]
        out["union"] = await attempt(union)

        async def hidden():
            return [await page.locator("#hidden button").count(),
                    await page.get_by_role("button", name="Hidden", exact=True).count()]
        out["hidden"] = await attempt(hidden)

        async def titles():
            return [await item.get_attribute("title") for item in await board.locator("li").all()]
        out["enumerate"] = await attempt(titles)

        async def keyboard():
            await destination.focus()
            await destination.press_sequentially("kx")
            await page.keyboard.press("Backspace")
            await page.keyboard.type("o")
            return [await destination.input_value(), await page.get_by_test_id("edits").text_content()]
        out["keyboard"] = await attempt(keyboard)

        async def edit():
            await destination.fill("")
            disabled = await reserve.is_disabled()
            await destination.fill("Osaka")
            return [disabled, await destination.input_value(), await reserve.is_enabled(),
                    await page.get_by_label("Origin", exact=True).input_value()]
        out["fill"] = await attempt(edit)

        async def book():
            before = await receipt.text_content()
            await reserve.click()
            return [before, await receipt.text_content()]
        out["click"] = await attempt(book)

        async def remove():
            before = await reserve.count()
            await page.locator("#remove").click()
            return [before, await reserve.count(), await destination.count(), await heading.count()]
        out["detach"] = await attempt(remove)
        async def large_focus():
            field = page.locator("input")
            await field.fill("")
            await field.focus()
            await page.keyboard.type("L")
            return [await field.input_value(), await page.locator("i:nth-child(1005)").count()]
        out["large_focus"] = await attempt(large_focus)
        return out
    finally:
        await browser.close()
