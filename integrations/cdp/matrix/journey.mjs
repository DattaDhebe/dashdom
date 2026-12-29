// Exercise the public Node API on the same origin and responses as Python.
export async function observe(chromium, endpoint, origin) {
  const browser = await chromium.connectOverCDP(endpoint, { timeout: 20000 });
  const out = {};
  async function check(probe) {
    try {
      return await probe();
    } catch (error) {
      if (error instanceof TypeError || error instanceof ReferenceError) throw error;
      return { error: "client" };
    }
  }
  try {
    const context = browser.contexts()[0];
    const page = await context.newPage();
    page.setDefaultTimeout(1800);
    page.setDefaultNavigationTimeout(4500);
    const heading = page.locator("h1");
    out["navigation.reload"] = await check(async () => {
      await page.goto(origin + "/counted");
      const first = await heading.innerText();
      await page.reload();
      return first === "Visit 1" && (await heading.innerText()) === "Visit 2";
    });
    out["navigation.back"] = await check(async () => {
      await page.goto(origin + "/board");
      await page.goto(origin + "/detail");
      await page.goBack();
      return page.url() === origin + "/board" && (await heading.innerText()) === "Stations";
    });
    out["navigation.forward"] = await check(async () => {
      await page.goForward();
      return page.url() === origin + "/detail" && (await heading.innerText()) === "Detail";
    });
    out["network.redirect"] = await check(async () => {
      const response = await page.goto(origin + "/redirect");
      const previous = response?.request().redirectedFrom();
      return !!previous && response.url() === origin + "/detail" &&
        previous.url() === origin + "/redirect" && !previous.redirectedFrom();
    });
    const document = await page.goto(origin + "/journey");
    out["navigation.content"] = await check(async () => {
      const html = await page.content();
      return html.includes('<strong id="current">Today</strong>') && !html.includes('<span id="obsolete"');
    });
    out["navigation.evaluate"] = await check(async () => {
      await page.locator("#rename").click();
      return (await page.evaluate("document.title")) === "Journey 24";
    });
    out["lifecycle.navigation"] = await check(async () => {
      const urls = [];
      page.on("framenavigated", frame => {
        if (frame === page.mainFrame()) urls.push(frame.url());
      });
      await page.locator("#navigate").click();
      return urls.length === 1 && urls[0] === origin + "/travel";
    });
    let post, missing, dropped;
    const events = [], failures = [];
    for (const name of ["response", "requestfinished", "requestfailed"]) {
      page.on(name, r => { if (r.url() === origin + "/missing") events.push(name); });
    }
    page.on("requestfailed", r => { if (r.url() === origin + "/drop") failures.push(r); });
    const click = async (event, selector) => {
      const [value] = await Promise.all([event, page.locator(selector).click()]);
      return value;
    };
    out["network.request"] = await check(async () => {
      post = await click(page.waitForRequest(origin + "/reserve"), "#post");
      return post.url() === origin + "/reserve" && post.method() === "POST" && post.resourceType() === "fetch";
    });
    out["network.navigation"] = !!(document && post && document.request().isNavigationRequest() &&
      !post.isNavigationRequest());
    out["network.finish"] = await check(async () => {
      missing = await click(page.waitForEvent("requestfinished", r => r.url() === origin + "/missing"), "#missing");
      const response = await missing.response();
      return response?.status() === 404 && missing.resourceType() === "xhr" && events.join() === "response,requestfinished";
    });
    out["network.failure"] = await check(async () => {
      dropped = await click(page.waitForEvent("requestfailed", r => r.url() === origin + "/drop"), "#drop");
      return failures.length === 1 && failures[0] === dropped && (await dropped.response()) === null;
    });
    out["network.request_response"] = !!(missing && dropped && await missing.response() &&
      (await dropped.response()) === null);
    out["network.success"] = await check(async () => {
      const response = await click(page.waitForResponse(origin + "/empty"), "#empty");
      const previous = await missing?.response();
      return response.status() === 204 && response.ok() && previous?.status() === 404 && !previous.ok();
    });
    out["network.response_finished"] = await check(async () => {
      const response = await click(page.waitForResponse(origin + "/gated"), "#gate");
      await response.finished();
      return response.ok() && (await fetch(origin + "/finished")).ok;
    });
    const attached = [], detached = [], requests = [];
    page.on("frameattached", frame => attached.push([frame, frame.parentFrame()]));
    page.on("framedetached", frame => detached.push(frame));
    page.on("request", r => { if (r.url() === origin + "/child-data") requests.push(r); });
    out["lifecycle.attach"] = await check(async () => {
      await click(page.waitForEvent("frameattached"), "#attach");
      return attached.length === 1 && attached[0][1] === page.mainFrame();
    });
    out["network.frame"] = await check(async () => {
      if (!attached.length) return false;
      if (!requests.length) await page.waitForRequest(origin + "/child-data");
      return requests.length === 1 && requests[0].frame() === attached[0][0] &&
        requests[0].frame() !== page.mainFrame();
    });
    out["lifecycle.detach"] = await check(async () => {
      if (!attached.length) return false;
      await click(page.waitForEvent("framedetached"), "#detach");
      return detached.length === 1 && detached[0] === attached[0][0];
    });
    out["lifecycle.close"] = await check(async () => {
      const sibling = await context.newPage();
      const closed = [];
      sibling.on("close", p => closed.push(p));
      await sibling.close();
      return closed.length === 1 && closed[0] === sibling && sibling.isClosed() && !page.isClosed();
    });
  } finally {
    await browser.close();
  }
  return out;
}
