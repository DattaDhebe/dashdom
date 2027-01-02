# Which public questions are ready for a rehearsal?

**Source review, 2 January 2027.** Review Selenium first. Hold registration
of the [ten v2 questions](../../../../benchmarks/compat/pilot/candidates-v2.json).
The current RealWorld source conflicts with the expected answer. Two other
sites show evidence of a URL or origin change that the collector would reject.
This review used upstream repositories, published examples and saved local
results. It made no requests to the candidate pages, granted no permissions
and left [all 30 slots untested](v2/report.json).

## Evidence for each question

The proposed GET counts below exclude the one HTML document and the
robots check. They cover same-origin script, Fetch and XHR requests.
They are hypotheses. A source file can identify a script without revealing
which additional requests that script will make on a deployed page.

| # | Site | Proposed GETs | Evidence and decision before registration |
| --- | --- | ---: | --- |
| 1 | Quotes to Scrape | 1 | [Zyte’s sandbox example](https://docs.zyte.com/zyte-api/usage/examples.html) describes a JavaScript version. In the [page-one rehearsal](../../scripted-preflight/quotes.json), all four engines used one subrequest and returned Albert Einstein. [The same selector](../../../../benchmarks/compat/practice/quotes.json) counts all element siblings. Verify which quote occupies child four on page two and confirm Marilyn Monroe independently. |
| 2 | Playwright TodoMVC | 1 | [Microsoft’s accessibility example](https://github.com/microsoft/playwright/blob/d7dfe551ca952f0f83e695266f012a65ab01d9d7/docs/src/api/class-locatorassertions.md#L2450-L2454) shows the heading `todos`. Its [CLI example](https://github.com/microsoft/playwright.dev/blob/bed2ff00f8761d5f19ed8ef2469eda88d6457210/agent-cli/introduction.mdx#L12-L26) ends at `/todomvc/#/`. Check the exact trailing-slash start URL with a fresh profile. A fragment change alone would cause a partial result under the [reference URL check](../../../../benchmarks/compat/roster_reference.py). |
| 3 | OrangeHRM | 3 | The [Vue component](https://github.com/orangehrm/orangehrm/blob/230e9cfbe33c45a81e0186d5077709171cea2c7e/src/client/src/orangehrmAuthenticationPlugin/pages/Login.vue#L22-L24) matches the proposed heading and looks up `auth.login`. Verify the English translation and count any locale requests. Read only the heading. Leave the form untouched. |
| 4 | Selenium | 0 | [Two inline writes](https://github.com/SeleniumHQ/selenium/blob/571fe1bdf0eccbfd2100107f70c94f4e44d7d282/common/src/web/simpleTest.html#L49-L56) explain the target text without external scripts. The [Pages file](https://github.com/SeleniumHQ/selenium/blob/gh-pages/web/simpleTest.html) had the same Git blob, `399a00996d71c64fd798ecb2de92cb712ad0ea98`. [DashDOM and Chrome](v2/source.json) and [Lightpanda](../pilot-control/selenium.jsonl) reproduced both states offline. Confirm the deployed document and zero permitted subrequests. The image is excluded. |
| 5 | Sauce Demo | 2 | The [Pages domain](https://github.com/saucelabs/sample-app-web/blob/19b774c3b69c8fd4b09ca14c686b3b831d4785bf/CNAME) matches. The [built HTML](https://github.com/saucelabs/sample-app-web/blob/19b774c3b69c8fd4b09ca14c686b3b831d4785bf/index.html#L28-L35) has an empty root and one external module. The [login component](https://github.com/saucelabs/sample-app-web/blob/e70236763243c859058b9776ed4cbfd233963d60/src/pages/Login.jsx#L84) produces `Swag Labs`. Identify the proposed second GET during anonymous initialization. Exclude requests requiring sign-in or interaction. |
| 6 | ScrapingCourse | 2 | One [published rendering example](https://www.zenrows.com/blog/scraping-javascript-rendered-web-pages) shows the expected product and class. A [second example](https://www.zenrows.com/blog/dynamic-web-pages-scraping-python) shows an empty span gaining that text with a `data-testid` attribute. Confirm the class, first-child position, final uniqueness and exact path without redirects. Keep the [allowed selector grammar](../../../../benchmarks/compat/ROSTER.md#selecting-the-answer). |
| 7 | DemoQA | 2 | [ToolsQA](https://toolsqa.com/selenium-training) identifies DemoQA as a training site. Check that the first card is still `Elements`, appears once after scripts and is absent initially. Confirm whether blocked third-party resources affect initialization. |
| 8 | GlobalSQA | 6 | [The practice guide](https://www.globalsqa.com/angularjs-protractor-practice-site/) lists Banking and warns against repeated loops. Check whether `XYZ Bank` already appears in the static heading while only the surrounding view is scripted. If so, retire this question. Confirm the request budget and any change to the URL fragment. |
| 9 | DemoBlaze | 5 | [BlazeMeter’s store example](https://www.blazemeter.com/blog/locust-python) uses `api.demoblaze.com/entries`. That host differs from `www.demoblaze.com`. Determine whether the product list still needs that request. If required, replace the task before registration. Keep the same-origin rule. |
| 10 | RealWorld | 3 | The Angular project now [names a different demo host](https://github.com/realworld-apps/angular-realworld-example-app/blob/a7a19c511b0b25aab1d929a4c0fe6ba55aaeff5c/README.md#L32). Its [banner](https://github.com/realworld-apps/angular-realworld-example-app/blob/a7a19c511b0b25aab1d929a4c0fe6ba55aaeff5c/src/app/features/article/pages/home/home.component.html#L1-L6) contains only an image in the heading. The [text reader](../../../../benchmarks/compat/run.py#L367-L379) omits image attributes. Its [API interceptor](https://github.com/realworld-apps/angular-realworld-example-app/blob/a7a19c511b0b25aab1d929a4c0fe6ba55aaeff5c/src/app/core/interceptors/api.interceptor.ts#L4) uses a separate host. Replace this question unless the operator can establish the original deployment and text from independent evidence. |

## Review the traffic before any visit

For a site with `n` proposed subrequests, one successful rehearsal across
four engines followed by three scored attempts would require seven
document loads and `7 × n` secondary requests. Allow for seven robots
checks as well. For example, the GlobalSQA proposal would involve 56
requests including those checks. Across this plan the corresponding
estimate is 315 requests. These estimates assume one successful run of
each step and exclude any preliminary human review. Stop when authorization
or site policy does not cover the planned traffic.

1. Check each operator's ownership, current terms, read-only purpose,
   applicable request limits and permission for this specific study.
   Record the basis privately using the [review fields](../../../../benchmarks/compat/REVIEW_TASKS.md).
   Published examples alone cannot authorize a benchmark.
2. Resolve the source conflicts before commissioning a rehearsal. If a
   question, host, selector or count changes, retain v2 and propose a
   separate version with the answer and GET counts fixed in advance.
   Keep ten distinct sites and the unchanged 100-site and 300-task studies.
3. After approval, follow the [four-engine preflight](../../../../benchmarks/compat/COLLECT_ROSTER.md#try-one-scripted-task-before-registering-the-study).
   Preserve unsuccessful rehearsals. Require the answer to be absent at
   the target in the same source, then present exactly once after 300 ms
   of DOM and network quiet. Bind successful evidence to each exact question.
4. Start the [first-attempt journal](README.md#recording-a-first-attempt)
   only after the ten approvals, rehearsals and isolated three-engine
   transport are in place. Keep all 30 outcomes, including refusals.

## Three possible replacements from public source

These alternatives test small, deterministic DOM updates. Replacing a
storefront or a single-page app with these exercises would narrow the
workload. Report that change in any future plan. All three definitions
passed the [offline candidate checks](../../../../benchmarks/compat/preflight_scripted.py).
Their declared domains have no exact or subdomain overlaps with one another,
either pilot plan or the frozen 100 sites. A reviewer still needs to check
operator independence and permission. No deployment was contacted.

Each proposal uses `language: en`, `documents: 1` and `subrequests: 0`.
The inspected files contain one inline script each with no analytics,
external scripts, data requests or required user actions. Expected values
use normalized text under the selected element. These paths are proposals
only. Confirm that each serves the reviewed HTML directly and stays on
the same URL before registration.

| Site and group | Proposed direct URL | Target ID | Original text | Expected final text |
| --- | --- | --- | --- | --- |
| `wpt.live` · `lists` | `https://wpt.live/html/semantics/grouping-content/the-ol-element/reversed-1c.html` | `x` | Three Two | Three Two One |
| `js.cx` · `trees` | `https://en.js.cx/task/create-object-tree/build-tree-dom/` | `container` | Empty | Fish trout salmon Tree Huge sequoia oak Flowering apple tree magnolia |
| `bennadel.github.io` · `counter` | `https://bennadel.github.io/JavaScript-Demos/demos/public-class-arrow-functions/index.htm` | `spanTarget` | Empty | 0 |

* **Ordered list.** The [WPT source](https://github.com/web-platform-tests/wpt/blob/2aa891eb3024f058cba64dd21b947b49320ecafd/html/semantics/grouping-content/the-ol-element/reversed-1c.html#L6-L16)
  appends a third item. The width read has no effect on the appended text.
  [Upstream documents synchronization to wpt.live](https://github.com/web-platform-tests/wpt/blob/2aa891eb3024f058cba64dd21b947b49320ecafd/README.md#L93-L96).
  This question checks item text only. It gives no result for the WPT
  visual comparison or list numbering.
* **Nested tree.** The [lesson](https://github.com/javascript-tutorial/en.javascript.info/blob/20208769e528337949e946f526534d61d38bac47/2-ui/1-document/07-modifying-document/7-create-object-tree/task.md#L40-L42)
  embeds a [recursive list builder](https://github.com/javascript-tutorial/en.javascript.info/blob/20208769e528337949e946f526534d61d38bac47/2-ui/1-document/07-modifying-document/7-create-object-tree/build-tree-dom.view/index.html#L5-L54).
  The target starts empty. Each key becomes a list item before its children.
  The URL is inferred from the [English static host](https://github.com/javascript-tutorial/en.javascript.info/blob/20208769e528337949e946f526534d61d38bac47/7-animation/3-js-animation/move-raf.view/index.html#L15),
  [task path](https://github.com/javascript-tutorial/engine/blob/618754c3e482265eced59904c6b92096c9d8b66a/koa/tutorial/models/tutorialEntry.js#L26-L32),
  [view directory mapping](https://github.com/javascript-tutorial/engine/blob/618754c3e482265eced59904c6b92096c9d8b66a/koa/tutorial/lib/tutorialImporter.js#L385-L393)
  and [iframe URL builder](https://github.com/javascript-tutorial/engine/blob/618754c3e482265eced59904c6b92096c9d8b66a/markit/plugins/blockTags/iframe.js#L33-L42).
* **Initial counter.** The [author's demo index](https://github.com/bennadel/JavaScript-Demos/blob/ca90fde71e639a7f7a2112a1b337d48008cd2936/README.md#L66)
  names the directory on GitHub Pages. The proposed path uses the
  [explicit file from the Pages branch](https://github.com/bennadel/JavaScript-Demos/blob/ca90fde71e639a7f7a2112a1b337d48008cd2936/demos/public-class-arrow-functions/index.htm#L17-L52).
  The span begins with only a comment. A microtask uses named DOM elements
  to construct a controller and write the initial count. Leave the button
  untouched. The stylesheet is excluded under the study's read model.

### SHA-256 of the reviewed HTML bytes

| Source | SHA-256 |
| --- | --- |
| Ordered list | `aeaa77ce3ee68f5ddcc23f7df3d6e3ca223f8a1bfaa2d7ca91ec400e700dae85` |
| Nested tree | `9e66df8bca0756be5f2620a4e0170ddb1f462e31257638c64c8ea63ba8d8e722` |
| Initial counter | `cd1b6b2b4cac21bf36b8e9d490ade5bfe4527e215fb8395fdf222d8ba7ad80e5` |

These digests describe the linked source revisions before newline conversion.
Keep any local reproduction separate from a live attempt. If an engine
misses a valid question, retain the miss and investigate it. Never replace
a question on the basis of a browser's score.
