"""Run a frozen DashDOM task on an existing synchronous Playwright page."""

# A single DOM click starts the form's own asynchronous handlers. Observe
# the page's completion marker without sleeping or retrying the submission.
_RESULT = """submit => {
    if (submit) document.querySelector('button').click();
    const ready = document.querySelector('#ready');
    if (ready) return ready.textContent;
    return new Promise((resolve, reject) => {
        const observer = new MutationObserver(() => {
            const output = document.querySelector('#ready');
            if (output) {
                observer.disconnect();
                clearTimeout(timer);
                resolve(output.textContent);
            }
        });
        observer.observe(document, {subtree: true, childList: true,
                                    attributes: true, attributeFilter: ['id']});
        // page.evaluate itself has no Playwright timeout. The runner also
        // enforces the end-to-end task deadline including initial navigation.
        const timer = setTimeout(() => {
            observer.disconnect();
            reject(new Error('Timed out waiting for #ready'));
        }, 5000);
    });
}"""


def solve(page, url, task):
    """Return the answer using only the shared instructions and the live DOM."""
    page.goto(url, wait_until="domcontentloaded")
    if task.group == "documents":
        return page.evaluate("() => [document.title, document.body.textContent]")
    if task.group == "extraction":
        return page.evaluate(
            "selector => Array.from(document.querySelectorAll(selector), el => el.textContent)",
            task.selector,
        )
    if task.group == "navigation":
        for _ in range(task.clicks):
            previous = page.url
            page.evaluate("() => document.querySelector('#next').click()")
            page.wait_for_url(lambda current: current != previous, wait_until="domcontentloaded")
        return page.evaluate("() => document.querySelector('h1').textContent")
    if task.group not in ("dynamic", "forms"):
        raise ValueError(f"Unsupported task group {task.group}")
    for tag, value in task.fields:
        field = page.locator(tag)
        if tag == "select":
            field.select_option(value=value)
        else:
            field.fill(value)
    return page.evaluate(_RESULT, bool(task.fields))
