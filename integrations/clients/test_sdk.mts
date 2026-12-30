// Compile with --strict --noEmit --target ES2022 --module NodeNext.
// The packaging test repeats these checks against the installed root export.
import {
  DashDOM, DashDOMError, readPage, type Tab, type ToolName, type Overview,
  type ReadPageFields, type ReadPageOptions, type TextWindowOptions, type ClickOnceOptions, type ToolResult
} from "./dashdom.mjs";

const origin = "https://example.invalid";
const readerOptions: ReadPageOptions = {binary: "dashdom", httpsOnly: true, allowOrigins: [origin]};
const first = await readPage(origin);
first.headings.map(heading => heading.text);
first.match_offset?.toFixed();
first.text.toUpperCase();
const search = await readPage(origin, {selector: "h1", query: "Routes", limit: 80}, readerOptions);
search.matches.map(match => match.text);
const story = await readPage(origin, {format: "article", language: "ja", offset: 1});
story.blocks.map(block => block.links[0]?.href);
const tableFields: ReadPageFields = {format: "table", index: 1};
const table = await readPage(origin, tableFields, {allowPrivateNetwork: true});
table.columns.join(" ");
table.rows[0]?.join(" ");
table.next_offset?.toFixed();
table.limited.includes("rows");
// @ts-expect-error the reader has no live revision
first.revision;
// @ts-expect-error a table result requires a table request
await readPage<{format: "table"}>(origin);
// @ts-expect-error tables have rows rather than page text
table.text;
// @ts-expect-error the reader never returns interaction handles
first.links[0].reference;
// @ts-expect-error the URL is supplied only as the first parameter
await readPage(origin, {url: origin});
// @ts-expect-error the reader is always static
await readPage(origin, {selector: "h1", javascript: true});
// @ts-expect-error index is table-only
await readPage(origin, {format: "article", index: 1});
// @ts-expect-error tables do not accept selectors
await readPage(origin, {format: "table", selector: "h1"});
// @ts-expect-error host privileges cannot be requested through fields
await readPage(origin, {limit: 10, allowPrivateNetwork: true});
// @ts-expect-error no profile persistence in reader mode
await readPage(origin, {}, {binary: "dashdom", profileDir: "prefs"});
// @ts-expect-error network policy requires origin strings
await readPage(origin, {}, {allowOrigins: [true]});

const browser = await DashDOM.open(undefined, {httpsOnly: true, allowOrigins: [origin]});
browser.serverInfo.protocolVersion.toUpperCase();
browser.serverInfo.serverInfo?.name.toLowerCase();
const navigation = browser.tools.find(tool => tool.name === "dashdom_navigate");
navigation?.inputSchema.required?.includes("url");
// @ts-expect-error an extension's property schema must be narrowed before use
navigation?.inputSchema.properties?.custom.type;
const tab: Tab = browser.tab("routes");
const initial = await tab.read(origin);
initial.title.toUpperCase();
const defaults = await tab.read(origin, {view: undefined});
defaults.title.toUpperCase();
const explicit = await tab.read<"markdown">(origin, {view: "markdown"});
explicit.markdown.toLowerCase();
// @ts-expect-error the explicit view has to be sent on the wire
await tab.read<"markdown">(origin);
// @ts-expect-error empty options do not select markdown
await tab.read<"markdown">(origin, {});
// @ts-expect-error click defaults to full
await tab.click<"text">("button", "Save");
// @ts-expect-error wait defaults to full
await tab.wait<"markdown">("h1");
// @ts-expect-error an idle wait without a view defaults to full
await tab.wait<"markdown">(undefined, {idle_ms: 10});
if ("control_total" in initial) initial.control_total.toFixed();
const overview: Overview = await tab.read(origin, {view: "overview"});
overview.controls.map(control => control.name);
const windowStart = await tab.textWindow();
const windowOptions: TextWindowOptions = {
  offset: windowStart.page.next_offset ?? 0, limit: 300, revision: windowStart.page.revision
};
const windowResult = await tab.textWindow(windowOptions);
const restarted: boolean = windowResult.restarted;
const textPage: ToolResult<"dashdom_text"> = windowResult.page;
textPage.match_offset?.toFixed();
const once: Overview = await tab.clickOnce("submit", "button", "Send", {revision: textPage.revision});
const preview = await tab.clickOnce("preview", "link", "Preview", {revision: once.revision, view: "markdown"});
preview.markdown.toUpperCase();
declare const choice: ClickOnceOptions;
const after = await tab.clickOnce("choose", "button", "Next", choice);
after.revision.toFixed();
// @ts-expect-error an unknown view may have no page text
after.text;
// @ts-expect-error markdown projection has no controls
preview.controls;
// @ts-expect-error continuation requires a revision
await tab.textWindow({offset: 1});
// @ts-expect-error a query must be a string
await tab.textWindow({query: false});
// @ts-expect-error session selection belongs to tab()
await tab.textWindow({session_id: "other"});
// @ts-expect-error a click ID must be a string
await tab.clickOnce(42, "button", "Send", {revision: 1});
// @ts-expect-error a revision is mandatory
await tab.clickOnce("send", "button", "Send");
// @ts-expect-error undefined is not a revision
await tab.clickOnce("send", "button", "Send", {revision: undefined});
// @ts-expect-error popup options require the ordinary click helper
await tab.clickOnce("send", "button", "Send", {revision: 1, capture_popup: true});
// @ts-expect-error a requested projection must be supplied explicitly
await tab.clickOnce<"full">("send", "button", "Send", {revision: 1});
const full = await tab.read(origin, {view: "full", javascript: false, revalidate: true});
full.status.toFixed();
const body = await tab.wait("h1", {view: "text", text: "Routes", exact: true});
body.text.toLowerCase();
const quiet = await tab.wait(undefined, {idle_ms: 50});
quiet.elements.map(element => element.href);
const click = await tab.click("button", "Search", {capture_popup: true, wait_ms: 100});
click.popup_url?.toLowerCase();
click.text.toUpperCase();
const result = await tab.workflow(origin, "h1", {
  fields: [{name: "City", value: "Berlin"}], submit: "Search", wait_selector: "h1"
});
result.texts.join(" ");
const log = await tab.network({document_url: true});
log.events.map(event => event.status?.toFixed());
const target = {role: "textbox", name: "City"};
const summary = await tab.call("dashdom_fill", {target, value: "Berlin", view: "summary"});
summary.revision.toFixed();
const article = await tab.call("dashdom_article", {revision: summary.revision});
article.blocks.map(block => block.links[0]?.href);
const plain = await tab.call("dashdom_extract", {selector: "h1"});
plain.elements[0]?.text.toLowerCase();
const texts = await tab.call("dashdom_extract", {selector: "h1", text_only: true});
texts.texts.join(" ");
const rows = await tab.call("dashdom_extract", {selector: "button", locator: true});
rows.elements.map(element => element.visible);
for (const row of rows.elements) {
  if (row.text_runs !== undefined) {
    // @ts-expect-error a bounded locator may report null when there are too many runs
    row.text_runs.join("");
    row.text_runs?.join("");
  }
}
const frames = await tab.call("dashdom_extract", {selector: "iframe", locator: true, frame_sources: true});
frames.frames[0]?.name.toUpperCase();
const page = await tab.call("dashdom_navigate", {url: origin});
page.status.toFixed();
const md = await tab.call("dashdom_navigate", {url: origin, view: "markdown"});
md.markdown.toUpperCase();
await tab.call("dashdom_snapshot");
await tab.call("dashdom_select", {element_ref: "e1", values: ["a", "b"]});
await tab.call("dashdom_press", {target, key: "Enter"});
await tab.call("dashdom_interact", {action: "dispatch_event", target, text: "input"});
await tab.call("dashdom_interact", {action: "type", text: "a"});
await tab.call("dashdom_history", {action: "go", entry_id: 1});
await tab.call("dashdom_network", {document_id: log.document_id, after: log.cursor});
const close: ToolName = "dashdom_close_session";
const closed = await tab.call(close);
closed.session_id.toUpperCase();
const restored = await browser.restoreProfile("reading.json");
restored.get("routes")?.title.toUpperCase();
await browser.saveProfile("updated.json");
await browser.close();
declare const extension: string;
const dynamic = await tab.call(extension, {enabled: true});
declare const error: unknown;
if (error instanceof DashDOMError) error.diagnostic?.code.toUpperCase();

// @ts-expect-error a dynamic extension has no trusted reply shape
dynamic.title;
// @ts-expect-error session selection belongs to tab()
await tab.call("dashdom_snapshot", {session_id: "someone-else"});
// @ts-expect-error helper options cannot override session selection
await tab.read(origin, {session_id: "someone-else"});
// @ts-expect-error wrong policy option type
await DashDOM.open(undefined, {allowOrigins: origin});
// @ts-expect-error missing paired profile settings
await DashDOM.open(undefined, {profileDir: "prefs"});
// @ts-expect-error static revalidation requires JavaScript off
await tab.read(origin, {javascript: true, revalidate: true});
// @ts-expect-error unsupported view
await tab.read(origin, {view: "html"});
// @ts-expect-error wait needs a selector or idle_ms
await tab.wait(undefined);
// @ts-expect-error select accepts strings
await tab.call("dashdom_select", {target, values: [1]});
// @ts-expect-error missing required value
await tab.call("dashdom_fill", {target});
// @ts-expect-error missing required arguments
await tab.call("dashdom_navigate");
// @ts-expect-error misspelled options must not be silently ignored
await tab.call("dashdom_navigate", {url: origin, javasript: false});
// @ts-expect-error markup is only supported in locator mode
await tab.call("dashdom_extract", {selector: "h1", locator_markup: true});
// @ts-expect-error a control is either named or referenced
await tab.call("dashdom_click", {target, element_ref: "e1"});
// @ts-expect-error incompatible extraction modes
await tab.call("dashdom_extract", {selector: "h1", text_only: true, locator: true});
// @ts-expect-error unknown tools must first be discovered dynamically
await tab.call("dashdom_snapshott");
// @ts-expect-error metadata omitted by text-only extraction
texts.elements;
// @ts-expect-error summary excludes page text
summary.text;
// @ts-expect-error raw page data is not in a markdown projection
md.status;
