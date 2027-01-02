// Open-root observations with the public Node Playwright client.
async function attempt(operation) {
  try { return await operation(); }
  catch { return {error: "client"}; }
}

export async function observe(chromium, endpoint, origin) {
  const out = {};
  const browser = await chromium.connectOverCDP(endpoint, {timeout: 20000});
  try {
    const page = await browser.contexts()[0].newPage();
    page.setDefaultTimeout(3000);
    await page.goto(origin + "/shadow", {timeout: 10000});
    const board = page.locator("#board");
    const ticket = page.locator("#ticket");
    const heading = page.getByTestId("heading");
    const destination = page.getByLabel("Destination", {exact: true});
    const reserve = ticket.getByRole("button", {name: "Reserve", exact: true});
    const receipt = page.getByTestId("receipt");

    out["ready"] = await page.locator("#status").textContent();
    out["declarative"] = await attempt(() => heading.textContent());
    out["text"] = await attempt(() => page.getByText("Weekend board", {exact: true}).count());
    out["scoped"] = await attempt(() => board.locator(".route").allTextContents());
    out["xpath"] = await attempt(() => page.locator('xpath=//p[@class="route"]').allTextContents());
    out["local_xpath"] = await attempt(() => board.locator("ul").locator("xpath=.//li").allTextContents());
    out["sibling"] = await attempt(() => board.locator("h2:visible + p.route").allTextContents());
    out["empty"] = await attempt(() => board.locator(".missing").allTextContents());
    out["nested"] = await attempt(() => page.locator("#ticket #actions button").allTextContents());
    out["closed"] = await attempt(() => page.locator(".sealed").count());
    out["attribute"] = await attempt(() => heading.getAttribute("data-note"));
    out["host_text"] = await attempt(async () => [
      await board.filter({hasText: "Weekend board"}).count(),
      await page.locator('#board:has-text("Weekend board")').count(),
      (await board.textContent()).trim()
    ]);
    out["union"] = await attempt(async () => [
      await heading.or(page.locator("#remove")).first().textContent(),
      await page.locator("#remove, h2").allTextContents()
    ]);
    out["hidden"] = await attempt(async () => [
      await page.locator("#hidden button").count(),
      await page.getByRole("button", {name: "Hidden", exact: true}).count()
    ]);
    out["enumerate"] = await attempt(async () => {
      const titles = [];
      for (const item of await board.locator("li").all()) titles.push(await item.getAttribute("title"));
      return titles;
    });
    out["keyboard"] = await attempt(async () => {
      await destination.focus();
      await destination.pressSequentially("kx");
      await page.keyboard.press("Backspace");
      await page.keyboard.type("o");
      return [await destination.inputValue(), await page.getByTestId("edits").textContent()];
    });
    out["fill"] = await attempt(async () => {
      await destination.fill("");
      const disabled = await reserve.isDisabled();
      await destination.fill("Osaka");
      return [disabled, await destination.inputValue(), await reserve.isEnabled(),
              await page.getByLabel("Origin", {exact: true}).inputValue()];
    });
    out["click"] = await attempt(async () => {
      const before = await receipt.textContent();
      await reserve.click();
      return [before, await receipt.textContent()];
    });
    out["detach"] = await attempt(async () => {
      const before = await reserve.count();
      await page.locator("#remove").click();
      return [before, await reserve.count(), await destination.count(), await heading.count()];
    });
    out["large_focus"] = await attempt(async () => {
      const field = page.locator("input");
      await field.fill("");
      await field.focus();
      await page.keyboard.type("L");
      return [await field.inputValue(), await page.locator("i:nth-child(1005)").count()];
    });
    return out;
  } finally {
    await browser.close();
  }
}
