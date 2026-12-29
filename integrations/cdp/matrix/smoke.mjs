export async function observe(chromium, endpoint, origin) {
  const out = {};
  const browser = await chromium.connectOverCDP(endpoint, { timeout: 20000 });
  let disconnected = 0;
  browser.on("disconnected", () => disconnected++);
  try {
    out["session.connect"] = [browser.isConnected(), browser.contexts().length > 0];
    const page = await browser.contexts()[0].newPage();
    page.setDefaultTimeout(5000);
    const events = [];
    page.on("domcontentloaded", () => events.push("domcontentloaded"));
    page.on("load", () => events.push("load"));
    const response = await page.goto(origin + "/board", { timeout: 20000 });
    out["navigation.goto"] = [response.status(), response.url() === origin + "/board"];
    out["navigation.title"] = await page.title();
    out["lifecycle.dom"] = [...events];
    const heading = page.getByRole("heading", { name: "Stations", level: 1 });
    out["locator.role"] = await heading.getAttribute("id");
    const city = page.getByText("Kyoto", { exact: true });
    out["locator.text"] = [await city.count(), await city.innerText()];
    const field = page.getByLabel("Destination");
    out["locator.label"] = await field.getAttribute("id");
    out["locator.placeholder"] = await page.getByPlaceholder("Train number").getAttribute("id");
    out["locator.alt"] = await page.getByAltText("Station map").getAttribute("title");
    out["locator.title"] = await page.getByTitle("Local map").getAttribute("id");
    const status = page.getByTestId("status");
    out["locator.test_id"] = await status.textContent();
    const stops = page.locator(".stop");
    out["locator.nth"] = [await stops.nth(1).innerText(), await stops.nth(3).count()];
    out["read.count"] = [await stops.count(), await page.locator(".absent").count()];
    out["read.inner_texts"] = await stops.allInnerTexts().catch(() => ({ error: "client" }));
    out["read.attribute"] = [await field.getAttribute("data-flag"), await field.getAttribute("data-other")];
    await field.fill("Kyoto");
    out["action.fill"] = await page.locator("#mirror").textContent();
    out["read.input_value"] = [await field.inputValue(), await field.getAttribute("value")];
    await field.selectText();
    await page.keyboard.insertText("G24");
    out["action.select_text"] = await field.inputValue();
    const mirror = page.locator("#mirror");
    await page.keyboard.press("Tab");
    const focused = await mirror.textContent();
    await page.keyboard.insertText("京都");
    out["keyboard.insert"] = [await page.locator("#service").inputValue(), await mirror.textContent()];
    await page.keyboard.press("Shift+Tab");
    out["keyboard.press"] = [focused, await mirror.textContent()];
    const [confirmation] = await Promise.all([
      page.waitForResponse(origin + "/reserve"), page.locator("#reserve").click()
    ]);
    out["network.response"] = [confirmation.status(), confirmation.request().method(),
                               confirmation.request().url() === origin + "/reserve"];
    out["action.click"] = await status.textContent();
    const late = page.locator("#late");
    const before = await late.count();
    await page.locator("#start").click();
    await late.waitFor({ state: "attached" });
    out["wait.locator"] = [before, await late.textContent()];
    const loads = () => events.filter(event => event === "load").length;
    const count = loads();
    await page.locator("#route").click();
    out["navigation.url"] = [page.url() === origin + "/chosen"];
    out["lifecycle.load"] = [count, loads()];
  } finally {
    await browser.close();
  }
  out["session.disconnect"] = [disconnected, browser.isConnected()];
  return out;
}
