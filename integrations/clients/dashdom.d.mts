/** DashDOM's local, asynchronous MCP client. All page data is untrusted. */
export interface Diagnostic {
  code: string;
  stage: string;
  hint: string;
}

export class DashDOMError extends Error {
  constructor(message: string, diagnostic?: Diagnostic);
  /** Transport diagnostics use transport_timeout, transport_closed or transport_error. */
  readonly diagnostic?: Diagnostic;
}

/** Complete initialize result. The worker identity, when supplied, is nested in serverInfo. */
export interface InitializeResult {
  readonly protocolVersion: "2025-11-25";
  readonly serverInfo?: {name: string; version: string; title?: string};
  readonly capabilities?: Readonly<Record<string, unknown>>;
  readonly instructions?: string;
  readonly [key: string]: unknown;
}

/** A worker may advertise additional tools beyond the typed DashDOM contract. */
export interface ToolMetadata {
  readonly name: string;
  readonly description?: string;
  readonly inputSchema: {
    readonly properties?: Readonly<Record<string, unknown>>;
    readonly required?: readonly string[];
    readonly [key: string]: unknown;
  };
  readonly [key: string]: unknown;
}

interface NetworkPolicy {
  allowPrivateNetwork?: boolean;
  httpsOnly?: boolean;
  /** Restrict requests to 1–64 exact HTTP(S) origins. Does not enable private access. */
  allowOrigins?: readonly string[];
}
export type OpenOptions = NetworkPolicy & (
  | {profileDir?: never; profileOrigin?: never; persistKeys?: never}
  | {profileDir: string; profileOrigin: string; persistKeys: readonly string[]}
);

export interface Summary { url: string; revision: number }
export interface TextView extends Summary { title: string; text: string }
export interface Reference { tag: string; text: string; reference: string }
export interface ControlTarget { role: string; name: string }
export interface Control extends ControlTarget {
  reference: string;
  disabled: boolean;
  readonly: boolean;
  focused?: boolean;
  checked?: boolean;
  lang?: string;
  dir?: string;
  option_count?: number;
  selected_index?: number;
  multiple?: boolean;
  selected_count?: number;
  selected_indices?: number[];
}
export interface InteractiveElement extends Reference {
  href: string | null;
  name?: string;
  value?: string;
  options?: {label: string; value: string}[];
}
export interface Snapshot extends TextView {
  status: number;
  lang?: string;
  dir?: string;
  elements: InteractiveElement[];
}
export interface ArticleBlock {
  tag: string;
  text: string;
  links: {text: string; href: string}[];
  truncated: boolean;
}
interface Paginated extends Summary { total: number; next_offset: number | null }
export interface TablePage extends Paginated {
  index: number;
  table_count: number;
  caption: string;
  columns: string[];
  rows: string[][];
  offset: number;
  truncated: boolean;
}

/** Launch options stay with the host and are never serialized as reader fields. */
export interface ReadPageOptions extends NetworkPolicy {
  binary?: string;
}
export type ReadPageFields = {
  language?: string;
  offset?: number;
  /** Up to 4000 page characters or 20 article blocks or table rows. */
  limit?: number;
} & (
  | {format?: "page"; selector?: string; query?: string; index?: never}
  | {format: "article"; selector?: never; query?: never; index?: never}
  | {format: "table"; selector?: never; query?: never; index?: number}
);
interface ReaderMetadata extends Omit<Paginated, "revision"> {
  offset: number;
  status: number;
  title: string;
  lang?: string;
  dir?: string;
  limited: string[];
}
type ReaderElement = Omit<ExtractedElement, "reference">;
export type ReadPageResult<F extends ReadPageFields = ReadPageFields> = ReaderMetadata & (
  F extends {format: "article"} ? {format: "article"; root: string; blocks: ArticleBlock[]} :
  F extends {format: "table"} ? {format: "table"} & Omit<TablePage, "revision"> :
  {text: string; match_offset: number | null; headings: ReaderElement[]; links: ReaderElement[]} &
    (F extends {selector: string} ? {matches: ReaderElement[]} : {matches?: ReaderElement[]})
);
/** Read a fresh static document using a disposable reader-only process. */
export function readPage(url: string, fields?: undefined, options?: ReadPageOptions): Promise<ReadPageResult<{}>>;
export function readPage<const F extends ReadPageFields, const O extends ReadPageOptions = {}>(
  url: string, fields: F & Record<Exclude<keyof F, keyof ReadPageFields>, never>,
  options?: O & Record<Exclude<keyof O, keyof ReadPageOptions>, never>
): Promise<ReadPageResult<F>>;

export interface Overview extends Summary {
  title: string;
  canonical?: string;
  description?: string;
  author?: string;
  blocks: ArticleBlock[];
  next_block: number | null;
  forms: number;
  controls: Control[];
  control_total: number;
  products: {
    name: string; price: string | null; currency: string | null;
    brand?: string; sku?: string; availability?: string; low_price?: string; high_price?: string;
  }[];
  products_truncated: boolean;
  table?: TablePage;
}
export interface PageViews {
  full: Snapshot;
  text: TextView;
  summary: Summary;
  refs: Summary & {elements: Reference[]};
  markdown: Summary & {markdown: string};
  overview: Overview;
}
export type View = keyof PageViews;
/** The read helper negotiates overview, falling back to text with older workers. */
type DefaultView = "overview" | "text";
export interface WorkflowResult extends Summary { texts: string[] }
export interface NetworkResult {
  document_id: number;
  document_url?: string;
  document_revision?: number;
  /** Microseconds since the document journal started, when timing was requested. */
  elapsed_us?: number;
  console?: {
    entries: {id: number; level: "log" | "info" | "warn" | "error" | "debug"; argc: number}[];
    dropped: number;
  };
  cursor: number;
  scheduled: boolean;
  truncated: boolean;
  events: {
    id: number; url: string; method: "GET" | "POST"; status: number | null;
    kind: "Fetch" | "XHR" | "EventSource" | "Worker" | "WebSocket"; cancelled: boolean;
    start_us?: number; duration_us?: number;
  }[];
}
export interface HistoryResult extends Summary {
  entries: {id: number; url: string}[];
  current_index: number;
  document_id: number;
  status: number;
  redirects?: {url: string; status: number}[];
}
export interface LocatorElement extends Reference {
  ancestors: string[];
  attributes: Record<string, string>;
  name: string;
  role?: string;
  text_truncated: boolean;
  visible: boolean;
  disabled: boolean;
  readonly: boolean;
  checked: boolean;
  focused: boolean;
  resolved_href?: string;
  inner_text?: string;
  inner_html?: string;
  text_runs?: string[] | null;
  value?: string;
  options?: {value: string; label: string; selected: boolean; disabled: boolean}[];
}

// The client always supplies the tab's session_id itself.
interface TabOptions { session_id?: never }
interface Readiness extends TabOptions { timeout_ms?: number | null; idle_ms?: number | null }
interface Navigation extends Readiness { language?: string | null; javascript?: boolean | null }
export type ReadOptions<V extends View = View> = Navigation & {view?: V | undefined} & (
  | {revalidate?: false; frame_origin?: string | null}
  | {revalidate: true; javascript: false; frame_origin?: null; idle_ms?: null}
);
export interface WorkflowOptions extends Navigation {
  fields?: readonly {name: string; value: string}[];
  submit?: string | null;
  wait_selector?: string | null;
  wait_text?: string | null;
  limit?: number | null;
}
export interface NetworkOptions extends TabOptions {
  timing?: boolean;
  console?: boolean;
  after?: number | null;
  document_id?: number | null;
  document_url?: boolean;
}
export interface WaitOptions<V extends View = View> extends Readiness {
  view?: V | undefined;
  text?: string | null;
  exact?: boolean;
}
type IdleWait<V extends View = View> = WaitOptions<V> & {idle_ms: number; text?: null; exact?: false};
type WaitArgs<T> =
  | [selector: string, options: WaitOptions & T]
  | [selector: undefined | null, options: IdleWait & T];
interface Revision extends TabOptions { revision?: number | null }
interface Pagination extends Revision { offset?: number | null; limit?: number | null }
export type TextWindowOptions = TabOptions & {query?: string; limit?: number} & (
  | {revision?: undefined; offset?: 0}
  | {revision: number; offset?: number}
);
export interface ClickOnceOptions<V extends View = View> extends TabOptions {
  revision: number;
  view?: V | undefined;
}
export interface ClickOptions<V extends View = View> extends Revision {
  view?: V | undefined;
  wait_ms?: number | null;
  capture_popup?: boolean;
}
type Target =
  | {target: ControlTarget; element_ref?: null; wait_ms?: number | null}
  | {element_ref: string; target?: null; wait_ms?: null};
type Action = Revision & {view?: View} & Target;
type Focused = Revision & {view?: View; target?: null; element_ref?: null; wait_ms?: null};
type Interaction =
  | (Action & {action: "focus"; text?: null})
  | (Action & {action: "dispatch_event"; text: string})
  | ((Action | Focused) & (
    | {action: "blur" | "select_text" | "backspace" | "delete"; text?: null}
    | {action: "type" | "insert_text"; text: string}
    | {action: "shift_down" | "shift_up"; text?: "ShiftLeft" | "ShiftRight" | null}
  ));
export type Key = "Enter" | "Space" | "Tab" | "Shift+Tab" | "ArrowDown" | "ArrowUp" |
  "ArrowLeft" | "ArrowRight" | "Escape";
type HistoryOptions = TabOptions & {redirects?: boolean} & (
  | {action?: "list"; entry_id?: null; revision?: null}
  | {action: "go"; entry_id: number; revision?: number | null}
  | {action: "reload"; entry_id?: null; revision?: number | null}
);
interface WithoutRecords extends TabOptions {
  locator_attribute?: null;
  locator_markup?: false;
  offset?: null;
}
type ExtractOptions =
  | (WithoutRecords & {selector: string; limit?: number | null; text_only?: boolean;
      locator?: false; frame_sources?: false; revision?: null})
  | (Pagination & {selector: string; locator: true; text_only?: false; frame_sources?: false;
      locator_attribute?: string | null; locator_markup?: boolean})
  | (WithoutRecords & Revision & {selector: "iframe"; locator: true;
      frame_sources: true; text_only?: false; limit?: null});

export interface ToolArguments {
  dashdom_navigate: ReadOptions & {url: string};
  dashdom_workflow: WorkflowOptions & {url: string; selector: string};
  dashdom_network: NetworkOptions;
  dashdom_snapshot: TabOptions & {structure?: boolean};
  dashdom_text: Pagination & {query?: string | null};
  dashdom_article: Pagination;
  dashdom_table: Pagination & {index?: number | null};
  dashdom_controls: Pagination & {role?: string | null; name?: string | null};
  dashdom_changes: TabOptions & {since: number};
  dashdom_extract: ExtractOptions;
  dashdom_fill: Action & {value: string};
  dashdom_select: Action & {values: readonly string[]};
  dashdom_press: Action & {key: Key};
  dashdom_interact: Interaction;
  dashdom_click: Action & {capture_popup?: boolean};
  dashdom_click_link: TabOptions & {element_ref: string};
  dashdom_wait: (WaitOptions & {selector: string}) | (IdleWait & {selector?: null});
  dashdom_go_back: TabOptions;
  dashdom_go_forward: TabOptions;
  dashdom_history: HistoryOptions;
  dashdom_close_page: TabOptions;
  dashdom_close_session: TabOptions;
}
type ExtractResult<A> =
  A extends {frame_sources: true} ? {revision: number; frames: {reference: string; name: string; url: string}[]} :
  A extends {locator: true} ? Summary & {elements: LocatorElement[]; truncated: boolean; next_offset: number | null} :
  "text_only" extends keyof A ? ExtractMode<A["text_only"]> : ExtractMode<false>;
type ExtractMode<TextOnly> = TextOnly extends true
  ? {url: string; texts: string[]} : {url: string; elements: ExtractedElement[]};
export interface ExtractedElement { tag: string; text: string; href?: string; reference?: string }
type Projection<A> = A extends {view: infer V extends View} ? PageViews[V] :
  "view" extends keyof A ? PageViews[Extract<A["view"], View> | "full"] : Snapshot;
type ToolResults<A> = {
  dashdom_navigate: Projection<A>;
  dashdom_workflow: WorkflowResult;
  dashdom_network: NetworkResult;
  dashdom_snapshot: Snapshot & {structure?: {nodes: {parent: number | null; tag: string}[]; truncated: boolean}};
  dashdom_text: Paginated & {offset: number; text: string; match_offset: number | null};
  dashdom_article: Paginated & {offset: number; root: string; blocks: ArticleBlock[]};
  dashdom_table: TablePage;
  dashdom_controls: Paginated & {controls: Control[]};
  dashdom_changes: Summary & {elements: InteractiveElement[]; removed: string[]; title?: string; text?: string};
  dashdom_extract: ExtractResult<A>;
  dashdom_fill: Projection<A>;
  dashdom_select: Projection<A>;
  dashdom_press: Projection<A>;
  dashdom_interact: Projection<A>;
  dashdom_click: Projection<A> & {popup_url?: string};
  dashdom_click_link: Snapshot;
  dashdom_wait: Projection<A>;
  dashdom_go_back: Snapshot;
  dashdom_go_forward: Snapshot;
  dashdom_history: HistoryResult;
  dashdom_close_page: {closed: true};
  dashdom_close_session: {closed: true; session_id: string};
};
export type ToolName = keyof ToolArguments;
export type ToolResult<K extends ToolName, A extends ToolArguments[K] = ToolArguments[K]> = ToolResults<A>[K];

// Preserve literal view/mode inference without accepting misspelled options.
type NoExtra<A, K extends ToolName> =
  A extends unknown ? Record<Exclude<keyof A, keyof ToolArguments[K]>, never> : never;

export interface Tab {
  readonly name: string;
  read(url: string, options?: ReadOptions<never>): Promise<PageViews[DefaultView]>;
  read<V extends View>(url: string, options: ReadOptions & {view: V}): Promise<PageViews[V]>;
  read(url: string, options: ReadOptions): Promise<PageViews[View]>;
  workflow(url: string, selector: string, options?: WorkflowOptions): Promise<WorkflowResult>;
  network(options?: NetworkOptions): Promise<NetworkResult>;
  /** A pinned stale read restarts once at zero. Discard earlier windows when restarted is true. */
  textWindow(options?: TextWindowOptions): Promise<{restarted: boolean; page: ToolResult<"dashdom_text">}>;
  /** Reserve one of 1024 browser-local IDs before dispatch. Even a failed click consumes the ID. */
  clickOnce(actionId: string, role: string, name: string, options: ClickOnceOptions<never>): Promise<Overview>;
  clickOnce<V extends View>(actionId: string, role: string, name: string,
    options: ClickOnceOptions & {view: V}): Promise<PageViews[V]>;
  clickOnce(actionId: string, role: string, name: string, options: ClickOnceOptions): Promise<PageViews[View]>;
  click(role: string, label: string, options?: ClickOptions<never>): Promise<Snapshot & {popup_url?: string}>;
  click<V extends View>(role: string, label: string, options: ClickOptions & {view: V}):
    Promise<PageViews[V] & {popup_url?: string}>;
  click(role: string, label: string, options: ClickOptions): Promise<PageViews[View] & {popup_url?: string}>;
  wait(selector: string, options?: WaitOptions<never>): Promise<Snapshot>;
  wait(selector: undefined | null, options: IdleWait<never>): Promise<Snapshot>;
  wait<V extends View>(...args: WaitArgs<{view: V}>): Promise<PageViews[V]>;
  wait(...args: WaitArgs<{}>): Promise<PageViews[View]>;
  call<K extends ToolName, const A extends ToolArguments[K]>(tool: K, ...args: {} extends ToolArguments[K]
    ? [options?: A & NoExtra<A, K>]
    : [options: A & NoExtra<A, K>]): Promise<ToolResult<K, A>>;
  /** Dynamically discovered extensions have no statically known reply. */
  call<K extends string>(tool: K & (string extends K ? unknown : never),
    options?: Record<string, unknown> & TabOptions): Promise<unknown>;
  close(): Promise<{closed: true; session_id: string}>;
}

export class DashDOM {
  private constructor();
  /** The npm package uses its native executable. Pass a trusted path to override it. */
  static open(binary?: string, options?: OpenOptions): Promise<DashDOM>;
  readonly serverInfo: InitializeResult;
  readonly tools: readonly ToolMetadata[];
  readonly view: DefaultView;
  tab(name?: string): Tab;
  saveProfile(path: string): Promise<void>;
  restoreProfile(path: string): Promise<Map<string, PageViews[DefaultView]>>;
  /** Reject pending calls and shut down with bounded waits. An unconfirmed exit rejects
   * with a transport_error diagnostic. Repeated calls share the same cleanup attempt. */
  close(): Promise<void>;
}
