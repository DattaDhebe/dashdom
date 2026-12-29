"""Independent public Playwright locator, read and assertion observations."""

async def attempt(operation):
    try:
        # Match Node's per-call Playwright deadlines. A workflow may include
        # several reads and a click, each of which must finish exactly once.
        return await operation()
    except Exception:
        # Playwright errors can contain the private endpoint or page data.
        return {"error": "client"}


async def observe(chromium, endpoint, origin):
    from playwright.async_api import expect

    out = {}
    browser = await chromium.connect_over_cdp(endpoint, timeout=6000)
    try:
        page = await browser.contexts[0].new_page()
        page.set_default_timeout(1500)
        await page.goto(origin + "/elements", timeout=6000)
        find = page.locator
        stops = find("#stations li")

        out["locator.css"] = await attempt(lambda: find("#platforms > .stop").all_inner_texts())

        async def scope():
            return [await find(root).locator("li span").get_attribute("id")
                    for root in ("#outward", "#return")]
        out["locator.scope"] = await attempt(scope)
        out["locator.filter"] = await attempt(lambda: find("#departures li").filter(
            has=page.get_by_role("link"), has_not_text="Cancelled").get_attribute("id"))
        out["locator.intersection"] = await attempt(lambda: page.get_by_role(
            "button", name="Reserve", exact=True).and_(find(".action:not([disabled])")).get_attribute("id"))
        out["locator.union"] = await attempt(lambda: find("#stations .local").or_(
            find("#stations .rapid")).all_inner_texts())

        async def live_end(locator, button):
            before = await locator.text_content()
            await find(button).click()
            return [before, await locator.text_content()]
        out["locator.first"] = await attempt(lambda: live_end(find("#live li").first, "#prepend"))
        out["locator.last"] = await attempt(lambda: live_end(find("#live li").last, "#append"))

        async def codes():
            return [await item.get_attribute("data-code") for item in await stops.all()]
        out["read.all"] = await attempt(codes)
        out["read.inner_text"] = await attempt(lambda: find("#station").inner_text())
        out["read.text_content"] = await attempt(lambda: find("#station").text_content())
        out["read.inner_html"] = await attempt(lambda: find("#station").inner_html())
        out["read.text_contents"] = await attempt(lambda: find("#codes li").all_text_contents())

        async def label_click():
            box = find("#updates")
            before = await box.is_checked()
            await find("label[for=updates]").click()
            return [before, await box.is_checked()]
        out["read.checked"] = await attempt(label_click)

        async def editable():
            return [await find("#fixed").is_editable(), await find("#editable").is_editable()]
        out["read.editable"] = await attempt(editable)

        async def enabled():
            return [await find("#restricted").is_enabled(), await find("#override").is_enabled()]
        out["read.enabled"] = await attempt(enabled)
        out["read.aria"] = await attempt(lambda: find("#places").aria_snapshot())

        async def normalized():
            source = find("#feedback output:nth-child(2)")
            resilient = await source.normalize()
            before = await resilient.get_attribute("data-testid")
            await find("#shift").click()
            return [before, await source.get_attribute("data-testid"),
                    await resilient.get_attribute("data-testid")]
        out["read.normalize"] = await attempt(normalized)
        out["read.evaluate"] = await attempt(lambda: find("#platform").evaluate("node => node.textContent"))

        async def moved():
            rows = find("#moving li")
            await find("#move").click()
            return await rows.evaluate_all("rows => rows.map(row => row.id)")
        out["read.evaluate_all"] = await attempt(moved)

        async def attached():
            row = find("#late")
            before = await row.count()
            await find("#attach").click()
            await expect(row).to_be_attached(timeout=1500)
            return [before, await row.text_content()]
        out["assert.attached"] = await attempt(attached)

        async def checked():
            box, untouched = find("#confirmed"), find("#pending")
            before = await box.is_checked()
            await find("#confirm").click()
            await expect(box).to_be_checked(timeout=1500)
            await expect(untouched).not_to_be_checked(timeout=1500)
            return [before, await box.is_checked(), await untouched.is_checked()]
        out["assert.checked"] = await attempt(checked)

        async def disabled():
            send, cancel = find("#send"), find("#cancel")
            before = await send.is_disabled()
            await find("#disable").click()
            await expect(send).to_be_disabled(timeout=1500)
            await expect(cancel).not_to_be_disabled(timeout=1500)
            return [before, await send.is_disabled(), await cancel.is_disabled()]
        out["assert.disabled"] = await attempt(disabled)

        async def empty():
            draft, saved = find("#draft"), find("#saved")
            before = await draft.input_value()
            await find("#clear").click()
            await expect(draft).to_be_empty(timeout=1500)
            await expect(saved).not_to_be_empty(timeout=1500)
            return [before, await draft.input_value(), await saved.input_value()]
        out["assert.empty"] = await attempt(empty)

        async def focus():
            await find("#transfer").click()
            await expect(find("#to")).to_be_focused(timeout=1500)
            await expect(find("#from")).not_to_be_focused(timeout=1500)
            return await find("#focus-log").text_content()
        out["assert.focus"] = await attempt(focus)

        async def contains():
            await expect(stops).to_contain_text(["Kyo", "Nar"], timeout=1500)
            await expect(stops).not_to_contain_text(["Nar", "Kyo"], timeout=1500)
            return await stops.all_inner_texts()
        out["assert.contains"] = await attempt(contains)

        async def name():
            button = find("#chooser")
            await expect(button).to_have_accessible_name("Choose route", timeout=1500)
            before = await button.get_attribute("aria-labelledby")
            await find("#rename").click()
            await expect(button).to_have_accessible_name("Pick seat", timeout=1500)
            return [before, await button.get_attribute("aria-labelledby")]
        out["assert.name"] = await attempt(name)

        async def description():
            help_button = find("#help")
            await expect(help_button).to_have_accessible_description(
                "Choose a train. Changes close at noon.", timeout=1500)
            await expect(help_button).not_to_have_accessible_description(
                "Changes close at noon. Choose a train.", timeout=1500)
            return await help_button.get_attribute("aria-describedby")
        out["assert.description"] = await attempt(description)

        async def attribute():
            state = find("#progress")
            before = await state.get_attribute("data-state")
            await find("#finish").click()
            await expect(state).to_have_attribute("data-state", "ready", timeout=1500)
            return [before, await state.get_attribute("data-state")]
        out["assert.attribute"] = await attempt(attribute)

        async def classes():
            rows = find("#zones li")
            await find("#assign").click()
            await expect(rows).to_have_class(["line open", "line busy"], timeout=1500)
            return [await rows.nth(i).get_attribute("class") for i in range(2)]
        out["assert.class"] = await attempt(classes)

        async def count():
            rows = find("#batch li")
            before = await rows.count()
            await find("#expand").click()
            await expect(rows).to_have_count(3, timeout=1500)
            return [before, await rows.count()]
        out["assert.count"] = await attempt(count)

        async def role():
            await expect(find("#track")).to_have_role("link", timeout=1500)
            await expect(find("#plain")).not_to_have_role("link", timeout=1500)
            return [await find("#track").get_attribute("href"), await find("#plain").get_attribute("href")]
        out["assert.role"] = await attempt(role)

        async def text():
            rows = find("#route li")
            await find("#reverse").click()
            await expect(rows).to_have_text(["Osaka East", "Kyoto South"], timeout=1500)
            return await rows.all_inner_texts()
        out["assert.text"] = await attempt(text)

        async def value():
            field = find("#city")
            await find("#edit").click()
            await expect(field).to_have_value("Osaka", timeout=1500)
            return [await field.input_value(), await field.get_attribute("value")]
        out["assert.value"] = await attempt(value)

        async def values():
            selection = find("#itinerary")
            await expect(selection).to_have_values(["K", "N"], timeout=1500)
            await expect(selection).not_to_have_values(["N", "K"], timeout=1500)
            return await selection.locator("option:checked").all_text_contents()
        out["assert.values"] = await attempt(values)

        async def aria():
            places = find("#places")
            incomplete = '- list "Stops":\n  - /children: equal\n  - listitem:\n    - link "Kyoto"'
            complete = incomplete + '\n  - listitem:\n    - link "Osaka"'
            await expect(places).to_match_aria_snapshot(complete, timeout=1500)
            await expect(places).not_to_match_aria_snapshot(incomplete, timeout=1500)
            return await places.get_attribute("aria-label")
        out["assert.aria"] = await attempt(aria)

        async def title():
            before = await page.title()
            await find("#retitle").click()
            await expect(page).to_have_title("Guide · verified", timeout=1500)
            await expect(page).not_to_have_title(before, timeout=1500)
            return [before, await page.title()]
        out["assert.title"] = await attempt(title)

        async def url():
            await find("#choose").click()
            selected = page.url.removeprefix(origin)
            await find("#undo").click()
            await expect(page).to_have_url(origin + "/elements", timeout=1500)
            return [selected, page.url.removeprefix(origin)]
        out["assert.url"] = await attempt(url)
        return out
    finally:
        await browser.close()
