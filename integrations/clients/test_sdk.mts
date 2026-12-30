// Compile with --strict --noEmit --target ES2022 --module NodeNext.
// The packaging test repeats these checks against the installed root export.
import {DashDOM, DashDOMError, type Tab, type ToolName, type Overview} from "./dashdom.mjs";

const origin = "https://example.invalid";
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
if ("control_total" in initial) initial.control_total.toFixed();
const overview: Overview = await tab.read(origin, {view: "overview"});
overview.controls.map(control => control.name);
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
