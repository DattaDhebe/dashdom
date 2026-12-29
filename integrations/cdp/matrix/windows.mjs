// Session, child frame and popup checks for the local /windows fixture.
const ERROR = { error: "client" };
const timeout = 1800;

async function attempt(operation, fallback = ERROR, ms = 4000) {
  let timer;
  try {
    return await Promise.race([
      operation,
      new Promise(resolve => { timer = setTimeout(() => resolve(fallback), ms); })
    ]);
  } catch {
    return fallback;
  } finally {
    clearTimeout(timer);
  }
}

async function tab(context, url) {
  const page = await context.newPage();
  page.setDefaultTimeout(timeout);
  page.setDefaultNavigationTimeout(6000);
  if (url) await page.goto(url);
  return page;
}

function sameList(actual, expected) {
  return actual.length === expected.length && actual.every((item, i) => item === expected[i]);
}

function once(items, item) {
  return items.filter(entry => entry === item).length === 1;
}

async function sessions(browser, origin, out) {
  const context = browser.contexts()[0];
  const existing = context.pages();
  const first = await attempt(tab(context, origin + "/windows"), null, 12000);
  let page = await attempt(tab(context, origin + "/nested"), null, 12000);
  out["session.new_page"] = [
    first ? first.url() === origin + "/windows" : null,
    page ? page.url() === origin + "/nested" : null
  ];
  const before = context.pages();
  if (first && page) await attempt(first.close());
  out["session.pages"] = [
    first !== page && once(before, first) && once(before, page),
    !!first && !!page && sameList(context.pages(), [...existing, page])
  ];
  if (page) await attempt(page.goto(origin + "/windows"), null, 7000);
  else page = first;
  const original = browser.contexts();
  const isolated = await attempt(browser.newContext({ javaScriptEnabled: false }), null, 6000);
  const added = browser.contexts();
  const a = isolated ? await attempt(tab(isolated, origin + "/windows"), null, 10000) : null;
  const b = isolated ? await attempt(tab(isolated), null, 10000) : null;
  out["session.new_context"] = [
    page ? await attempt(page.title()) : null,
    a ? await attempt(a.title()) : null
  ];
  if (isolated) await attempt(isolated.close());
  out["session.contexts"] = [
    !!isolated && sameList(added, [...original, isolated]),
    !!isolated && sameList(browser.contexts(), original)
  ];
  out["session.context_close"] = [
    a ? a.isClosed() : null,
    b ? b.isClosed() : null,
    page ? await attempt(page.title()) : null
  ];
  return page;
}

async function frames(page, origin, out) {
  const main = page.mainFrame();
  const child = page.frame({ name: "stops" });
  const inner = page.frame({ name: "details" });
  out["frame.lookup"] = [!!child && child.url() === origin + "/nested", page.frame({ name: "unknown" }) === null];
  out["frame.tree"] = page.frames().map(f => f.url().startsWith(origin) ? f.url().slice(origin.length) : f.url()).sort();
  out["frame.children"] = [main.childFrames().map(f => f.name()), child ? child.childFrames().map(f => f.name()) : null];
  out["frame.parent"] = [
    inner && child ? inner.parentFrame() === child : null,
    child ? child.parentFrame() === main : null,
    main.parentFrame() === null
  ];

  async function frameId() {
    const handle = await child.frameElement();
    try {
      return await handle.getAttribute("id");
    } finally {
      await handle.dispose();
    }
  }

  const scope = page.frameLocator("#departures");
  async function reserve() {
    await scope.getByRole("button", { name: "Reserve" }).click();
    return [await scope.locator("#status").textContent(), await page.locator("#status").textContent()];
  }
  async function timetable() {
    const heading = scope.frameLocator("#details").getByRole("heading", { name: "Timetable" });
    return [await heading.textContent(), await heading.getAttribute("id")];
  }
  async function navigate() {
    const target = origin + "/windows#alternate";
    await child.goto(target);
    return [child.url() === target, await child.locator("h1").textContent(),
            page.url() === origin + "/windows", await page.locator("h1").textContent()];
  }
  async function detach() {
    await page.locator("#remove").click();
    await page.locator("#departures").waitFor({ state: "detached" });
    return [child ? child.isDetached() : null, main.isDetached()];
  }

  out["frame.element"] = child ? await attempt(frameId()) : null;
  out["frame.scope"] = await attempt(reserve());
  out["frame.nested"] = await attempt(timetable());
  out["frame.owner"] = await attempt(scope.owner().getAttribute("title"));
  out["frame.navigate"] = child ? await attempt(navigate(), ERROR, 7000) : null;
  out["frame.detached"] = await attempt(detach());
}

async function popups(page, origin, out) {
  const startup = { timeout: 9000 };
  const context = page.context();
  const url = origin + "/windows";
  async function receipt() {
    const [popup] = await Promise.all([
      page.waitForEvent("popup", startup), page.locator("#receipt").click(startup)
    ]);
    return popup;
  }
  async function scriptOpen() {
    const [popup] = await Promise.all([
      context.waitForEvent("page", startup), page.locator("#open").click(startup)
    ]);
    return popup;
  }
  async function title(popup) {
    await popup.waitForLoadState("load", { timeout });
    return popup.title();
  }

  const link = await attempt(receipt(), null, 10000);
  out["popup.open"] = [!!link && link !== page, link ? await attempt(title(link)) : null, page.url() === url];
  // A target-blank navigation in the opener must not prevent the script check.
  if (page.url() !== url) await attempt(page.goto(url), null, 7000);
  await attempt(page.locator("#ping").click());
  const opened = [];
  page.on("popup", popup => opened.push(popup));
  const observed = await attempt(scriptOpen(), null, 10000);
  out["popup.context"] = [
    !!observed && observed !== page && once(context.pages(), observed),
    once(context.pages(), page)
  ];
  const child = observed || opened[0];
  out["popup.opener"] = [child ? await attempt(child.opener()) === page : null, await attempt(page.opener()) === null];

  async function close(popup) {
    await popup.waitForLoadState("load", { timeout: 4000 });
    await popup.close();
    await page.locator("#ping").click({ timeout: 4000 });
    return [popup.isClosed() && !page.isClosed(), await page.locator("#count").textContent()];
  }
  const popup = child || link;
  out["popup.close"] = popup && popup !== page ? await attempt(close(popup), ERROR, 9000) : null;
}

export async function observe(chromium, endpoint, origin) {
  const browser = await chromium.connectOverCDP(endpoint, { timeout: 15000 });
  const out = {};
  try {
    const page = await sessions(browser, origin, out);
    if (!page) throw new Error("No window available for frame checks");
    await frames(page, origin, out);
    await popups(page, origin, out);
  } finally {
    await browser.close();
  }
  return out;
}
