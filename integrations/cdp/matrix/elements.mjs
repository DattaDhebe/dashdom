// Use the public Playwright Test matchers. The bundled core client has no expect API.
import { createRequire } from "node:module";
import { isAbsolute, join } from "node:path";

function assertions() {
  const directory = process.env.DASHDOM_PLAYWRIGHT_TEST;
  if (!directory || !isAbsolute(directory)) return null;
  try {
    const load = createRequire(import.meta.url);
    const metadata = load(join(directory, "package.json"));
    if (metadata.name !== "@playwright/test" || metadata.version !== "1.66.1") return null;
    return load(directory).expect.configure({ timeout: 1500 });
  } catch {
    return null;
  }
}

async function attempt(operation) {
  try {
    // Let each Playwright call settle before the next one. A separate timer
    // race would abandon a running action without cancelling its gesture.
    return await operation();
  } catch {
    return { error: "client" };
  }
}

export async function observe(chromium, endpoint, origin) {
  const expect = assertions();
  const assertion = operation => expect ? attempt(operation) : { error: "client" };
  const out = {};
  const browser = await chromium.connectOverCDP(endpoint, { timeout: 6000 });
  try {
    const page = await browser.contexts()[0].newPage();
    page.setDefaultTimeout(1500);
    await page.goto(origin + "/elements", { timeout: 6000 });
    const find = selector => page.locator(selector);
    const stops = find("#stations li");

    out["locator.css"] = await attempt(() => find("#platforms > .stop").allInnerTexts());
    out["locator.scope"] = await attempt(async () => [
      await find("#outward").locator("li span").getAttribute("id"),
      await find("#return").locator("li span").getAttribute("id")
    ]);
    out["locator.filter"] = await attempt(() => find("#departures li").filter({
      has: page.getByRole("link"), hasNotText: "Cancelled"
    }).getAttribute("id"));
    out["locator.intersection"] = await attempt(() => page.getByRole("button", {
      name: "Reserve", exact: true
    }).and(find(".action:not([disabled])")).getAttribute("id"));
    out["locator.union"] = await attempt(() => find("#stations .local").or(
      find("#stations .rapid")).allInnerTexts());

    async function liveEnd(locator, button) {
      const before = await locator.textContent();
      await find(button).click();
      return [before, await locator.textContent()];
    }
    out["locator.first"] = await attempt(() => liveEnd(find("#live li").first(), "#prepend"));
    out["locator.last"] = await attempt(() => liveEnd(find("#live li").last(), "#append"));

    out["read.all"] = await attempt(async () => {
      const codes = [];
      for (const item of await stops.all()) codes.push(await item.getAttribute("data-code"));
      return codes;
    });
    out["read.inner_text"] = await attempt(() => find("#station").innerText());
    out["read.text_content"] = await attempt(() => find("#station").textContent());
    out["read.inner_html"] = await attempt(() => find("#station").innerHTML());
    out["read.text_contents"] = await attempt(() => find("#codes li").allTextContents());
    out["read.checked"] = await attempt(async () => {
      const box = find("#updates"), before = await box.isChecked();
      await find("label[for=updates]").click();
      return [before, await box.isChecked()];
    });
    out["read.editable"] = await attempt(async () => [
      await find("#fixed").isEditable(), await find("#editable").isEditable()
    ]);
    out["read.enabled"] = await attempt(async () => [
      await find("#restricted").isEnabled(), await find("#override").isEnabled()
    ]);
    out["read.aria"] = await attempt(() => find("#places").ariaSnapshot());
    out["read.normalize"] = await attempt(async () => {
      const source = find("#feedback output:nth-child(2)"), resilient = await source.normalize();
      const before = await resilient.getAttribute("data-testid");
      await find("#shift").click();
      return [before, await source.getAttribute("data-testid"), await resilient.getAttribute("data-testid")];
    });
    out["read.evaluate"] = await attempt(() => find("#platform").evaluate(node => node.textContent));
    out["read.evaluate_all"] = await attempt(async () => {
      const rows = find("#moving li");
      await find("#move").click();
      return rows.evaluateAll(rows => rows.map(row => row.id));
    });

    out["assert.attached"] = await assertion(async () => {
      const row = find("#late"), before = await row.count();
      await find("#attach").click();
      await expect(row).toBeAttached();
      return [before, await row.textContent()];
    });
    out["assert.checked"] = await assertion(async () => {
      const box = find("#confirmed"), untouched = find("#pending");
      const before = await box.isChecked();
      await find("#confirm").click();
      await expect(box).toBeChecked();
      await expect(untouched).not.toBeChecked();
      return [before, await box.isChecked(), await untouched.isChecked()];
    });
    out["assert.disabled"] = await assertion(async () => {
      const send = find("#send"), cancel = find("#cancel");
      const before = await send.isDisabled();
      await find("#disable").click();
      await expect(send).toBeDisabled();
      await expect(cancel).not.toBeDisabled();
      return [before, await send.isDisabled(), await cancel.isDisabled()];
    });
    out["assert.empty"] = await assertion(async () => {
      const draft = find("#draft"), saved = find("#saved");
      const before = await draft.inputValue();
      await find("#clear").click();
      await expect(draft).toBeEmpty();
      await expect(saved).not.toBeEmpty();
      return [before, await draft.inputValue(), await saved.inputValue()];
    });
    out["assert.focus"] = await assertion(async () => {
      await find("#transfer").click();
      await expect(find("#to")).toBeFocused();
      await expect(find("#from")).not.toBeFocused();
      return find("#focus-log").textContent();
    });
    out["assert.contains"] = await assertion(async () => {
      await expect(stops).toContainText(["Kyo", "Nar"]);
      await expect(stops).not.toContainText(["Nar", "Kyo"]);
      return stops.allInnerTexts();
    });
    out["assert.name"] = await assertion(async () => {
      const button = find("#chooser");
      await expect(button).toHaveAccessibleName("Choose route");
      const before = await button.getAttribute("aria-labelledby");
      await find("#rename").click();
      await expect(button).toHaveAccessibleName("Pick seat");
      return [before, await button.getAttribute("aria-labelledby")];
    });
    out["assert.description"] = await assertion(async () => {
      const button = find("#help");
      await expect(button).toHaveAccessibleDescription("Choose a train. Changes close at noon.");
      await expect(button).not.toHaveAccessibleDescription("Changes close at noon. Choose a train.");
      return button.getAttribute("aria-describedby");
    });
    out["assert.attribute"] = await assertion(async () => {
      const state = find("#progress"), before = await state.getAttribute("data-state");
      await find("#finish").click();
      await expect(state).toHaveAttribute("data-state", "ready");
      return [before, await state.getAttribute("data-state")];
    });
    out["assert.class"] = await assertion(async () => {
      const rows = find("#zones li");
      await find("#assign").click();
      await expect(rows).toHaveClass(["line open", "line busy"]);
      return [await rows.nth(0).getAttribute("class"), await rows.nth(1).getAttribute("class")];
    });
    out["assert.count"] = await assertion(async () => {
      const rows = find("#batch li"), before = await rows.count();
      await find("#expand").click();
      await expect(rows).toHaveCount(3);
      return [before, await rows.count()];
    });
    out["assert.role"] = await assertion(async () => {
      await expect(find("#track")).toHaveRole("link");
      await expect(find("#plain")).not.toHaveRole("link");
      return [await find("#track").getAttribute("href"), await find("#plain").getAttribute("href")];
    });
    out["assert.text"] = await assertion(async () => {
      const rows = find("#route li");
      await find("#reverse").click();
      await expect(rows).toHaveText(["Osaka East", "Kyoto South"]);
      return rows.allInnerTexts();
    });
    out["assert.value"] = await assertion(async () => {
      const field = find("#city");
      await find("#edit").click();
      await expect(field).toHaveValue("Osaka");
      return [await field.inputValue(), await field.getAttribute("value")];
    });
    out["assert.values"] = await assertion(async () => {
      const selection = find("#itinerary");
      await expect(selection).toHaveValues(["K", "N"]);
      await expect(selection).not.toHaveValues(["N", "K"]);
      return selection.locator("option:checked").allTextContents();
    });
    out["assert.aria"] = await assertion(async () => {
      const places = find("#places");
      const incomplete = '- list "Stops":\n  - /children: equal\n  - listitem:\n    - link "Kyoto"';
      const complete = incomplete + '\n  - listitem:\n    - link "Osaka"';
      await expect(places).toMatchAriaSnapshot(complete);
      await expect(places).not.toMatchAriaSnapshot(incomplete);
      return places.getAttribute("aria-label");
    });
    out["assert.title"] = await assertion(async () => {
      const before = await page.title();
      await find("#retitle").click();
      await expect(page).toHaveTitle("Guide · verified");
      await expect(page).not.toHaveTitle(before);
      return [before, await page.title()];
    });
    out["assert.url"] = await assertion(async () => {
      await find("#choose").click();
      const selected = page.url().slice(origin.length);
      await find("#undo").click();
      await expect(page).toHaveURL(origin + "/elements");
      return [selected, page.url().slice(origin.length)];
    });
    return out;
  } finally {
    await browser.close();
  }
}
