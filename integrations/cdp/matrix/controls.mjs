// Exercise the same train form with the public playwright-core binding.
export async function observe(chromium, endpoint, origin) {
  async function measure(operation, timeout = 3000) {
    let timer;
    try {
      return await Promise.race([
        operation(),
        new Promise((_, reject) => { timer = setTimeout(() => reject(new Error("deadline")), timeout); }),
      ]);
    } catch {
      return { error: "client" };
    } finally {
      clearTimeout(timer);
    }
  }

  async function timedOut(operation) {
    const started = performance.now();
    try {
      await operation();
    } catch (error) {
      if (error.name !== "TimeoutError") throw error;
      const elapsed = performance.now() - started;
      return [true, elapsed >= 300 && elapsed < 2000];
    }
    return [false, false];
  }

  async function trigger(wait, button) {
    const [result] = await Promise.all([wait, button.click()]);
    return result;
  }

  const out = {};
  const browser = await chromium.connectOverCDP(endpoint, { timeout: 12000 });
  try {
    const context = browser.contexts()[0];
    const page = await context.newPage();
    page.setDefaultTimeout(1800);
    await page.goto(origin + "/controls", { timeout: 8000 });
    const locate = selector => page.locator(selector);

    out["action.clear"] = await measure(async () => {
      const field = locate("#clear");
      const before = await field.inputValue();
      await field.clear();
      return [before, await field.inputValue(), await locate("#mirror").textContent()];
    });

    out["action.focus"] = await measure(async () => {
      await page.getByLabel("Destination").focus();
      return locate("#focused").textContent();
    });

    out["action.blur"] = await measure(async () => {
      const field = locate("#leaving");
      await field.focus();
      await field.blur();
      return locate("#blurred").textContent();
    });

    out["action.check"] = await measure(async () => {
      const box = locate("#notify");
      const before = await box.isChecked();
      await box.check();
      await box.check();
      return [before, await box.isChecked(), await locate("#changes").textContent()];
    });

    out["action.uncheck"] = await measure(async () => {
      const box = locate("#meal");
      const before = await box.isChecked();
      await box.uncheck();
      await locate("#confirm").click();
      return [before, await box.isChecked(), await locate("#submitted").textContent()];
    });

    out["action.select"] = await measure(async () => {
      const values = await locate("#trains").selectOption([{ label: "Express" }, { label: "Local" }]);
      return [values, await locate("#selection").textContent()];
    });

    out["action.dispatch"] = await measure(async () => {
      await locate("#signal").dispatchEvent("station", { bubbles: true });
      return locate("#stations").textContent();
    });

    out["keyboard.type"] = await measure(async () => {
      const field = locate("#typed");
      await field.focus();
      await page.keyboard.type("G24");
      return [await locate("#presses").textContent(), await field.inputValue()];
    });

    out["keyboard.down"] = await measure(async () => {
      await locate("#held").focus();
      try {
        await page.keyboard.down("Shift");
        await page.keyboard.press("a");
        return await locate("#shifted").textContent();
      } finally {
        // Release has its own independent contract.
        await page.keyboard.up("Shift").catch(() => {});
      }
    });

    out["keyboard.up"] = await measure(async () => {
      await locate("#released").focus();
      await page.keyboard.down("Shift");
      await page.keyboard.up("Shift");
      await page.keyboard.press("b");
      return locate("#released-keys").textContent();
    });

    out["keyboard.field_press"] = await measure(async () => {
      await locate("#typed").focus();
      await locate("#code").press("Enter");
      return locate("#field-key").textContent();
    });

    out["keyboard.sequential"] = await measure(async () => {
      const field = locate("#sequence");
      await field.selectText();
      await field.pressSequentially("G24");
      return [await locate("#edits").textContent(), await field.inputValue()];
    });

    out["wait.event"] = await measure(async () => {
      const statuses = [];
      const matches = response => {
        statuses.push(response.status());
        return response.url() === origin + "/controls/matched";
      };
      const response = await trigger(page.waitForEvent("response", matches), locate("#events"));
      return [statuses, response.status(), response.url() === origin + "/controls/matched"];
    });

    out["wait.url"] = await measure(async () => {
      const before = page.url() === origin + "/controls";
      await trigger(page.waitForURL(origin + "/chosen"), locate("#route"));
      return [before, page.url() === origin + "/chosen"];
    });

    out["wait.load"] = await measure(async () => {
      const gated = await context.newPage();
      gated.setDefaultTimeout(3000);
      let loads = 0;
      gated.on("load", () => loads++);
      await gated.goto(origin + "/controls/load", { waitUntil: "commit" });
      const before = loads;
      await gated.waitForLoadState("load");
      return [before, loads, await gated.locator("#script-result").textContent()];
    }, 5000);

    out["wait.action_timeout"] = await measure(async () => {
      page.setDefaultTimeout(600);
      try {
        return await timedOut(() => locate("#missing").click());
      } finally {
        page.setDefaultTimeout(1800);
      }
    });

    out["wait.navigation_timeout"] = await measure(async () => {
      const stalled = await context.newPage();
      const normal = await context.newPage();
      context.setDefaultNavigationTimeout(600);
      try {
        const result = await timedOut(() => stalled.goto(origin + "/controls/stall"));
        const response = await normal.goto(origin + "/controls");
        return [...result, response.status(), normal.url() === origin + "/controls"];
      } finally {
        context.setDefaultNavigationTimeout(5000);
      }
    }, 5000);
  } finally {
    await browser.close();
  }
  return out;
}
