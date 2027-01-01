# DashDOM architecture

DashDOM turns an HTTP(S) document into a live HTML tree. A client can
read that tree, change a control and wait for the result without a graphics
pipeline. The CLI, Rust library and MCP server share the same browser engine.

![Request paths through the DashDOM engine and separate browser workers](../assets/architecture.svg)

## Runtime workers in source builds

The CLI parses arguments and handles setup before starting Tokio.
For navigation the runtime starts up to two I/O workers. Both MCP
profiles start up to eight. Each pool respects the parallelism available
to the process. A host may select its own count with
`TOKIO_WORKER_THREADS`. The crawler uses Tokio's normal worker selection
and keeps its separate request concurrency limit. A Rust application
embedding the browser supplies its own runtime.

These limits apply to the I/O pool. Scripted pages keep independent
JavaScript threads, and the full MCP server still accepts up to 32
sessions. The [ten-tab study](results/runtime-pools/) measures private
memory across the whole process after ten verified replies.

During HTML parsing the engine builds one node arena. It counts the
elements before allocating the two tables that map handles to nodes and
back. Controls keep their original numbering. Text and comment nodes
receive handles only when accessed. Documents without template fragments
skip the traversal that separates inert template contents from live nodes.

## Optional static read coordinator

An application can embed the [Rust reader](RUST.md) or submit named
resources through the [Python scheduler](../integrations/cluster/).
Both paths use fresh, script-free sessions. The coordinator runs outside
the native executable. The embedding service authenticates actors and
controls worker configuration.

```mermaid
sequenceDiagram
    participant Agent
    participant Host as Authenticated host
    participant Queue as Workspace queue
    participant Journal as Optional local SQLite
    participant Slot as Worker process
    participant Engine as Native reader
    Agent->>Host: Request a named resource
    Host->>Queue: Check actor, revision, quota and job ID
    opt Recovery enabled
        Queue->>Journal: Commit admission, then claim before dispatch
    end
    Queue->>Slot: Claim a slot within the origin limit
    Slot->>Slot: Verify catalog digest
    Slot->>Engine: One fresh HTTPS read
    Engine-->>Slot: Bounded title and body
    Slot-->>Queue: Projected result after process exit
    opt Recovery enabled
        Queue->>Journal: Commit status without the page
    end
    Queue-->>Host: Result for an authorized reader
    Host-->>Agent: Text and truncation flag
```

The queue keeps bounded replies in memory. After a confirmed shutdown,
the [journal](../integrations/cluster/#recover-a-stopped-queue) can restore
pending jobs into a fresh revision. Outstanding claims become lost.
The optional audit history records changes in counts per
workspace. [Container and Kubernetes examples](../integrations/cluster/deploy/)
use existing operator transports. They expose no public browser listener.

## Optional inspection

The [recorder](../integrations/devtools/) wraps calls on a single Python
SDK tab. It records elapsed time and the outcome once per call. Explicit
observations read the current document, request completions, console counts
and changes since the previous revision. A new document starts its own
clock and resets the request cursor.

```mermaid
flowchart LR
    Client[Python workflow] --> Recorder[Recorder]
    Recorder -->|MCP calls| Tab[Local browser tab]
    Tab -->|Replies| Recorder
    Recorder -->|Bounded metadata| Trace[Local JSON file]
    Trace --> Viewer[Offline HTML inspector]
    Trace -->|Explicit start time| Export[OTLP JSON file]
```

The browser starts no dashboard service. The client discards URLs, page
text, argument values and error messages before exporting the trace.
The [compatibility report](compat-summary.md) separately verifies stored
benchmark results. It keeps local fixtures and public sites in separate
tables.

## Client setup and access

In v1.7.0, [setup](../src/setup.rs) prepares
project-local configurations. Only an explicit `--apply` creates files.
The agent host owns trust decisions and starts the selected stdio server.

```mermaid
flowchart LR
    Plan[Project setup] -->|Preview| Report[JSON report]
    Plan -->|Apply| Files[Missing client files]
    Files --> Host[Agent host]
    Host -->|Reader| Reader[One static read tool]
    Host -->|Browser| Browser[22 browser tools]
    Tools[LangChain, CrewAI, AutoGen, LlamaIndex] -->|URL| SDK[Python or Node client]
    Ollama[Local Ollama adapter] -->|One URL| SDK
    SDK -->|Fresh stdio process| Reader
    N8N[Manual n8n workflow] -->|Local HTTP with header auth| Bridge[Loopback bridge]
    Bridge -->|Static CLI overview| Network
    Reader --> Fresh[Fresh browser per call]
    Browser --> Sessions[Named sessions]
    Fresh --> Network[Network policy]
    Sessions --> Network
    Network --> HTTP[Checked HTTP requests]
```

The [reader](../src/mcp/reader.rs) and [browser](../src/mcp.rs) have
separate MCP tool routers. The reader has no shared session map. A read
releases its slot and browser on completion or cancellation. The full
browser keeps state for named sessions. Both use the same engine.

[Framework adapters](../integrations/frameworks/) accept a URL. The host
selects allowed origins and the executable before the tool is registered.
The n8n example uses a separate HTTP bridge with a fixed request body.

## How the crawler resumes

![A crawl saves two pages in discovery order, then rechecks robots.txt and fetches the pending page](../assets/crawl-recovery.svg)

The [crawler](../src/crawl.rs) shares a request limit and a start clock
across one origin. The [clock](../src/crawl/pacing.rs) can slow down
future requests when the site is busy. Each scripted page has its own
anonymous browser state. Workers can finish out of order. Only the
next contiguous group of completed pages can enter the output.

The [journal](../src/crawl/journal.rs) writes records before the
[checkpoint](../src/crawl/checkpoint.rs) saves the committed byte count,
digest and pending queue. On restart DashDOM copies that prefix to a
fresh directory, checks robots rules again and continues. An unfinished
GET can repeat. The [interruption test](../scripts/check_crawl_exports.py)
compares every recovered file with an uninterrupted crawl. See the
[crawl guide](CRAWLING.md) for the options and limits.

The export settings digest also identifies the per-page script limit.
The default of 64 keeps the previous digest. Changing that limit requires
a new export and fingerprint baseline. A queue-only checkpoint remembers
the JavaScript mode and relies on the caller to repeat the limit.

## How the compatibility runner reads a page

The development [public read suite](../benchmarks/compat/live_workflows.py)
starts a fresh, confined Linux process for each site. Each worker receives
one task and makes anonymous HTTPS requests. Its scripted and static reads
share the same document response, including the response content policy.
The separate [script count study](../benchmarks/compat/SCRIPT_COUNTS.md)
uses this worker on three selected sites with 64 and 256 slots. Each visit
gets a fresh response. The two sets of observations stay separate from
the original 100-site results.

```mermaid
flowchart TD
    Plan[Fixed read tasks] --> Worker[Fresh confined worker per visit]
    Worker --> Gate[HTTPS, origin, robots and request budgets]
    Gate --> Response[One HTML response]
    Response --> Before[Extract original text and count candidates]
    Before --> Release[Drop the control tree]
    Release --> Scan{Initial scripts fit?}
    Scan -->|No| Failure[Page error]
    Scan -->|Yes| Active[Live document and QuickJS]
    Active --> Assets[Checked script requests]
    Assets --> Active
    Active --> Listeners[Dispatch startup events and process late scripts]
    Listeners --> Ready[Wait for quiet and capture one revision]
    Ready --> After[Read matched text, links and script issue counts]
    Before --> Compare[Classify the outcome]
    After --> Compare
    Assets --> Missing[Missing or denied static module source]
    Missing -->|Recovery enabled| Skip[Skip dependent module root]
    Skip --> Active
    Missing -->|Strict| Failure
    Active --> Rejected[Rejected module evaluation promise]
    Rejected -->|Eligible recovery| Partial[Count one exception]
    Partial --> Active
    Rejected -->|Strict or ineligible| Failure
    Listeners -->|Fatal error or exhausted budget| Failure
    Failure --> Compare
    Gate --> Denied[Unavailable or blocked]
    Denied --> Compare
    Compare --> Report[Counts and categories without page content]
```

The [document scanner](../src/document.rs) uses the same eligibility
checks for the static count and the live loader. The control counts up
to one beyond the limit without copying script bodies. The loader stops
on overflow before fetching assets. The [module graph](../src/script/modules.rs)
shares the page's slots across classic scripts, inline maps, module
dependencies and late insertions. A linked module can serve several roots.
The crawl's shared GET budget and the page's source byte limit apply
independently of the [script count](CRAWLING.md#script-count-per-page).

During [partial reads](CRAWLING.md#partial-reads), each root skipped for
a missing or denied static source counts once, even on a cached refusal.
For roots that link, the [page loop](../src/script.rs) removes a settled
evaluation promise exactly once. A top-level `await` can settle it on a
later turn. Classic scripts, module rejections, browser-generated
startup listeners and eligible scheduled callbacks share a 64-exception
allowance per page.

For a timer, frame or idle callback, the development build removes the pending
entry before invocation. The installer tracks an escaping error by
identity, so the runtime can distinguish it from failures elsewhere in
the same turn. After an eligible exception, the runtime drains pending
microtasks and submits queued work once. [The jQuery replay](results/jquery/#independent-ready-handlers)
checks the answer and the exception count together.

The native runtime checks that a rejected value is a catchable error and
excludes proxies. A private [installer closure](../src/web.js) checks its
direct prototype and tracks host refusals by identity. This path never
reads a page-defined error name, message or stack. The
[dynamic import bridge](../src/script/dynamic.rs) separately tracks
loader rejections so a failed `await import()` cannot become an ordinary
module exception. If the bridge cannot record a new entry after dropping
resolved promises from its 64-entry buffer, it stops recovering module
rejections and scheduled callback errors for the page. See the
[module rules](SPEC.md#javascript-modules) for eligible errors.

The [dashboard](compatibility.html) opens the latest study by default
and lets readers select any archived run.
Each download specifies the reviewed report's SHA-256 for browsers
that enforce fetch integrity. The offline check verifies the same bytes.
The [offline verifier](../scripts/check_read_dashboard.py) checks each
run ID, source revision, script policy and ordered task list, then
recomputes the counts. The [site comparison](results/web-reads/#development-build-0cdcfcc)
pairs consecutive studies with the same script policy and diagnostic
scope. On request the dashboard verifies the earlier report, joins by
host and checks each site's group and language. Filtering changed
outcomes preserves the full denominator and excludes partial matches
from the headline. A failed comparison leaves the current run visible.
Opening the dashboard contacts none of the tested sites.

### Rehearsing a JavaScript read

The [single-task preflight](../benchmarks/compat/preflight_scripted.py)
runs before registration. It validates one direct read, pins the four
executables and checks isolation before any site request. The reference
browsers run without external network access. An independent broker
checks robots rules and fulfills eligible GETs. It preserves a single
inline disposition on a JavaScript resource with an optional plain
filename. The reference selector stays in the document tree to match
DashDOM's class-based selector. The [saved results](results/scripted-preflight/)
include the static control and answer digest. The rehearsal has no
write path to the scored study.

### A single reviewed interaction

The [workflow study](../benchmarks/compat/COLLECT_ROSTER.md) reserves
the first attempt before contacting a site. Each engine makes its own
read. DashDOM counts completed responses and holds the request gate
closed from the initial check through shutdown. The Playwright workers
also need an acknowledgment from their separate HTTP broker.

```mermaid
sequenceDiagram
    participant C as Collector
    participant E as Fresh page
    participant G as Request gate
    C->>C: Save a failed attempt before launch
    C->>E: Load one reviewed document
    E->>G: Read allowed scripts and data
    G-->>E: Return bounded responses
    E->>E: Check initial text after quiet
    E->>G: Close access at the registered count
    alt All requests completed and count matches
        G-->>E: Confirm closure
        E->>E: Bind one button and dispatch once
        E->>E: Wait for quiet and read the target
        E-->>C: Supply evidence only if checks still pass
        C->>C: Verify both answers and store digests
    else Missing or denied request
        G-->>E: Refuse activation
        E-->>C: Record failure without retrying
    end
```

## Choose a process boundary

| Entry point | Where state lives | When it ends |
| --- | --- | --- |
| [CLI and Rust](../src/lib.rs) | In the calling process. A crawl can keep a queue and run several bounded page loads. | At process exit or when the Rust browser is dropped. A saved queue can survive exit. |
| [Native MCP](../src/mcp.rs) | Named sessions share a process. Each has its own page, cookies, storage and history. | Closing a page retains session state. Closing a session drops it. |
| [Isolated MCP](../integrations/isolation/) | A Python stdio broker starts one worker per named session. Four workers are allowed by default. | Closing a session, a timeout or a lost worker discards that tab. Calls are serialized across the broker. |
| [Isolated reads](../integrations/isolation/#isolated-reads-on-linux) | The source broker starts a fresh Linux worker for one static HTTPS read. Scripts are disabled. | The broker discards the worker before returning a result or an error. |
| [Playwright](../integrations/cdp/PLAYWRIGHT.md) | The loopback CDP bridge assigns each page its own worker. Even pages in one context have separate browser state. | Closing the page stops its worker. Disconnecting closes all remaining pages. |

The source bridge routes CDP commands into one ordered queue per page.
Multiple attached sessions for the same page share that queue. Other
pages run independently. A document owns its [network completion log](../src/network/events.rs),
so late requests from a replaced page cannot enter the new log.
The [workflow tool](../src/mcp/workflow.rs) holds the normal session lock
from navigation through extraction. A failed step stops the workflow
without rolling back earlier page actions.

Use the isolated MCP server or the Playwright bridge for separate workers.
Both are in the source tree. The released executable also works by itself
as a standard MCP server. The [connection guide](CLIENTS.md) describes
client setup and the [isolation guide](../integrations/isolation/) includes
the commands to build and run optional worker environments.

## Scheduling independent reads

The optional [Python pool](../integrations/clients/READ_POOL.md) shares
a bounded queue across workers. A busy origin leaves slots available for
other sites. A worker can reuse a process only for the same exact origin.
Each read starts with fresh tab state. The caller chooses static or scripted
reads for the pool. Each job supplies a URL and an optional text selector.

```mermaid
flowchart LR
    Queue[Pending jobs] --> Slot{Origin below limit?}
    Slot -->|Yes| Dispatch[Choose worker]
    Slot -->|No| Peer[Check next job]
    Peer --> Slot
    Dispatch -->|Same origin| Read[Navigate and extract]
    Dispatch -->|New origin| Start[Start a dedicated process]
    Start --> Read
    Read --> Close{Session closed?}
    Close -->|Yes| Publish[Return result]
    Close -->|No| Retire[Discard worker and fail read]
```

A failed read also retires the worker. The scheduler never replays a
failed job. A process can exit on inactivity, its read count limit or a
configured memory threshold. Native worker limits depend on the selected
[operating system policy](#what-the-operating-system-enforces).

The [batch crawler](../integrations/clients/CRAWL_POOL.md) starts a fresh
native process for each eligible site. It schedules sites by declared
domain. The single-origin crawler still owns pacing and recovery inside
each site. Separate output directories keep the journal and checkpoint
for one origin independent of failures on another.

The [endurance driver](../benchmarks/compat/SOAK.md) exercises a separate
topology. It holds four MCP processes open, with 25 sessions per worker.
The loopback server waits for all 100 initial requests before answering.
The driver samples working memory after opening and releasing tabs.
Hourly release samples track memory retained across rounds. A report can
only establish the duration and scope of its specific executable.

```mermaid
sequenceDiagram
    participant Driver as Test driver
    participant Pool as Four MCP processes
    participant Site as Loopback fixture
    Driver->>Pool: Open 25 tabs per process
    Pool->>Site: 100 independent requests
    Site-->>Pool: Respond after all 100 arrive
    Driver->>Pool: Check each click and revisit
    alt Every slot matches
        Driver->>Pool: Close, reuse each ID and verify empty state
        Driver->>Pool: Close again and sample working memory
    else Any slot fails
        Driver->>Pool: Shut down without retrying the round
        Driver->>Driver: Save error category, phase and timing
    end
```

The [first long run](results/engine-5c0e7ed/#endurance) stopped during
a revisit. The [driver](../benchmarks/compat/soak.py) now records the
worker index and recognizes fixed error categories. Replies and page
content stay out of its reports.

Each tab or crawl has a bounded set of HTTP clients, with addresses pinned
to the origin. A request for an existing client can proceed during another
origin's DNS lookup. Requests for new clients serialize and recheck the
capacity limit after waiting. Cancelling a lookup leaves the slot available.

An optional [DNS recheck interval](SPEC.md#dns-rechecks-source-build)
limits how long a tab can start requests without checking a domain again.
The first request after expiry takes the same lock as a new client.
Requests for that origin wait for a verified match. Expired entries
retain their slot and original address set even if the lookup fails.

A connection can serve multiple requests. Each navigation fetches a fresh
response by default. With [conditional static reads](SPEC.md#conditional-static-navigation-source-build)
enabled, a tab can hold one public HTML response of at most 128 KiB.
Only an exact URL and language match can send its strong ETag. A matching
HTTP 304 with compatible headers creates a new document from the saved
body. Redirects, cookie writes, cancellation and errors discard the entry.
There is no stale fallback or sharing between tabs.

Crawl selectors are compiled once per run and evaluated against each
document revision. The text-only paths used by crawls, MCP extraction
and one-call workflows skip building element references and resolving
link destinations. Results remain in document order.

## Playwright frames and popups

The v2.0.0 source bridge maps each CDP execution context and handle to
one document. The bridge interprets supported operations without running
client-supplied function bodies. A frame has a separate session in its
parent's worker. A popup opened by a permitted click starts a fresh worker.

```mermaid
flowchart LR
    Client[Python or Node.js] --> Bridge[Loopback CDP bridge]
    Bridge --> Queue[Page command queue]
    subgraph A[Page worker]
        Main[Top-level session]
        Child[Same-origin frame session]
    end
    Queue --> Main
    Queue --> Child
    Bridge -->|Approved popup click| Popup[Separate page worker]
    Child --> Policy[Origin and embedding checks]
    Popup --> Policy
```

Child documents keep their own storage and JavaScript state. The
[frame limits](../integrations/cdp/matrix/FRAMES.md) constrain depth
and starts per top-level load. Session separation within a worker
provides no additional operating system isolation. The
[test matrix](results/playwright/) records both client outcomes.

For an explicit navigation the bridge replies to `Page.navigate` after the
new document commits. It then completes child frames and sends the load
event. Commands for the page keep their queue order. Initial page scripts
still run in the native worker before the bridge receives the document.
The [paired load check](results/playwright/) exercises this distinction
from Python and Node.js.

## Follow a form edit

```mermaid
sequenceDiagram
    participant A as Agent
    participant C as Playwright bridge
    participant W as Page worker
    participant D as DOM and QuickJS
    A->>C: Locate the Station field
    C->>W: Extract locator records
    W->>D: Read matching nodes under one revision
    D-->>C: Role, name, reference and revision
    A->>C: Type text
    C->>W: Resolve and send the guarded action
    W->>D: Check reference, state and revision
    alt Element or page changed
        W-->>C: Reject the stale action
        C-->>A: Read the current page again
    else Current editable control
        D->>D: Dispatch key and input events
        D-->>W: Updated page state
        W-->>C: Return the new revision
        C-->>A: Read the result or wait for a condition
    end
```

A locator is a query. A reference identifies one node. The
[selector adapter](../integrations/cdp/SELECTORS.md) can resolve a query
again after the page changes. Element handles and accessibility references
stay tied to their original revision. Changing focus, editing a field or
loading another document can invalidate a previous observation. Check the
current state before repeating an action that may have submitted a form.

## Inside the worker

1. [Network admission](../src/security.rs) checks the destination.
   [HTTP transport](../src/network.rs) handles redirects, response limits,
   cookies and the relevant origin rules. A page cannot turn on private
   networking or enable cross-origin modules.
2. [Document loading](../src/browser.rs) creates a new DOM and reads
   [content restrictions](../src/content_policy.rs). The HTML insertion
   context matters when a script replaces table cells or form content.
3. [QuickJS](../src/script.rs) runs supported scripts and delivers events,
   timers, frame callbacks and network results to the [DOM bindings](../src/web.js).
   JavaScript can be disabled. The CDP client has no general-purpose
   JavaScript execution endpoint.
4. [Locator records](../src/document/semantics/locators.rs) and
   [MCP tools](SPEC.md#mcp-contract) expose bounded structured reads and
   guarded actions. The engine has no CSS layout, pixel hit testing or
   screenshot output.

### From script output to Markdown

```mermaid
flowchart LR
    A[Blocking classic script] --> B[Complete HTML fragment]
    B --> C[DOM mutation budget]
    C --> D[Live document]
    D --> E[Article and overview]
    D --> F[Additional text and live results]
    E --> G[Markdown at one revision]
    F --> G
    E --> H[JSON overview]
```

The [script loop](../src/script.rs) clears the active script and insertion
point before draining promise jobs. Each write uses the existing fragment
parser and observer hooks. The [Markdown reader](../src/document/overview.rs)
tracks text nodes already included in the article and reserves separate
space for form output, status messages and alerts. Both views read one
revision without issuing further requests.

### Page storage and buffered data

The page's [Storage objects](SPEC.md#web-storage) route property access
and method calls to the same Rust store. The session supplies the origin
and maintains separate local and session areas. Each write must fit the
area's byte and key limits before it replaces a value.

The [IndexedDB binding](../src/script/indexed.js) runs request callbacks
on the page task queue. It edits a private transaction snapshot. The
[native store](../src/script/indexed.rs) checks the original origin,
revision and byte limits before replacing the committed snapshot.
Aborting a transaction drops its changes. Closing a session drops the
databases. Profiles exclude this data.

The [locale binding](../src/script/locale.js) keeps each page's
`Intl.Locale` objects in a private weak map. The [Rust adapter](../src/script/locale.rs)
parses identifiers and calls ICU4X using compiled locale data. This path
requires no network service or machine locale files. It operates on the
supplied tags and leaves the session's request language unchanged.

### Live text selections

The [range bindings](../src/script/ranges.js) initialize on first use.
A page can hold many independent ranges and one selection per connected
document. The selection keeps its range alive. Unselected ranges use
weak references so the mutation tracker can forget discarded objects.

```mermaid
flowchart TD
    A[Page edits text or children] --> B[Plan endpoint changes in the old tree]
    B --> C{Native tree accepts edit?}
    C -->|No| D[Discard changes]
    C -->|Yes| E[Adjust live ranges]
    E --> F[Deliver element reactions]
    E --> G[Queue selectionchange on the owning document]
    G --> H[Read updated text]
```

Updates happen before mutation observers and custom element reactions.
A move removes the subtree from its old parent before inserting it.
The original selection stays at the removal point. A text split instead
transfers later offsets to the newly created sibling. Selection events
use the ordinary task queue and its existing limits.

[Contextual fragments](SPEC.md#dom-ranges-and-selections) use the native
HTML parser. Parsing and budget checks finish before a live HTML
replacement can detach the old children. A detached fragment consumes
the document's mutation budget without changing the active page's
revision or starting a network request.

### Media fallback

The [DOM bindings](../src/web.js) give audio and video elements a
[fixed playback policy](SPEC.md#media-fallback-text). Assigning
`src` only changes the DOM. There is no media loader. A rejected
`play()` promise lets the page publish its own alternative text.

```mermaid
flowchart LR
    A[Page script] --> B{Media request}
    B -->|canPlayType| C[Empty support string]
    B -->|play| D[Rejected promise]
    C --> E[Page fallback]
    D --> E
    E -->|Text| F[DOM update]
    E -->|Fetch transcript| G[Normal fetch policy and limits]
    G -->|Allowed response| F
```

### Inline frame documents

The [page binding](../src/script/inline_frames.js) tracks a frame's
document, view and stream while it is connected. The
[native DOM](../src/document/auxiliary/frame.rs) checks the frame
element, source and parent policy before allocating a child tree.

```mermaid
flowchart LR
    A[Parent script] --> B{Frame source}
    B -->|Blank or allowed srcdoc| C[Separate document root]
    B -->|Other or restricted| D[No inline document]
    C --> E[HTML parser and shared mutation budget]
    E --> F[Child DOM and event listeners]
    F -->|Parent imports or moves selected nodes| G[Main DOM]
    G --> H[Agent extraction]
```

The child shares the parent arena and write budget. It has no request
scheduler or script evaluator. The browser holds the parse tree and a
map of parser nodes to live handles until the stream closes. It parses
the cumulative input without EOF on writes and supplies EOF on close.
This keeps partial character references and incomplete tags pending.
The parser reuses a matching prefix, reports text and child additions
to observers, and can replace the tree if HTML parsing changes the
structure. Detachment cancels pending loads and drops the view.

The [Playwright bridge](../integrations/cdp/frames.py) handles eligible
same-origin URL navigation separately. Inline documents stay out of the
agent's frame source list.

### Date and time formatting

The [page formatter](../src/script/date_time.js) caches only the requested
locale records in each realm. Rust selects a row of the embedded
[Gregorian patterns](../src/script/date_patterns.tsv). A named zone
uses [Jiff's bundled time zone database](https://docs.rs/jiff/latest/jiff/tz/struct.TimeZoneDatabase.html#method.bundled)
to [look up the offset](../src/script/time_zone.rs) for each instant.
The formatter never reads the host's zone settings or a page-supplied path.

```mermaid
flowchart LR
    A[Locale and options] --> B[Gregorian pattern]
    C[Date in UTC] --> D{Time zone}
    D -->|Named| E[IANA rules at this instant]
    D -->|UTC or fixed| F[Local date fields]
    E --> F
    B --> G[Ordered parts]
    F --> G
    G --> H[Formatted text]
```

### WebSocket text messages

The [socket task](../src/network/web_socket.rs) checks the original
`ws` or `wss` URL against the page policy. It maps the URL to HTTP or
HTTPS for network admission, DNS pinning, TLS, cookies and the upgrade.
Automatic crawls cannot open a socket. After a verified HTTP 101,
Tungstenite handles masking, frame reassembly and control frames.

```mermaid
sequenceDiagram
    participant P as Page
    participant T as Socket task
    participant S as Same-origin service
    P->>T: Request a connection
    T->>S: Upgrade with the page origin
    S-->>T: HTTP 101 with matching accept value
    T-->>P: Dispatch open
    P->>T: Queue text
    T->>S: Send a masked frame
    T-->>P: Update bufferedAmount
    S-->>T: Send a text message
    T-->>P: Dispatch message
    P->>T: Finish callbacks and request close
    T->>S: Send close
    S-->>T: Acknowledge close
    T-->>P: Retire the task and dispatch close
```

Each delivery uses the same acknowledgment path as server-sent events.
The page has a bounded command queue. Only the pending socket task owns
the connection. Cancellation drops the transport and discards further
deliveries. See [limits and error behavior](SPEC.md#websocket-text-messages).

### Document-local message channels

The [channel module](../src/script/channels.js) loads on first use
of `MessageChannel`, `MessagePort` or `structuredClone`. Each document
owns its ports, inboxes and runnable queue. The module shares no queue
with other tabs and needs no network or thread of its own.

```mermaid
sequenceDiagram
    participant S as Sending port
    participant C as Page clone operation
    participant Q as Receiving inbox
    participant P as Page task loop
    S->>C: Submit value and transfer list
    C->>C: Check graph, byte limits and queue capacity
    C->>Q: Commit transfers and queue snapshot
    alt Already enabled
        Q->>P: Schedule the next task
    else Paused
        Q->>P: Wait for start or onmessage assignment
    end
    loop One task per message
        P->>P: Dispatch message and drain microtasks
    end
```

Transferring a port moves its endpoint and pending messages into a
paused queue. It leaves listeners on the old wrapper. Closing a port
removes its undelivered messages from the runnable queue. Host task
accounting and cancellation still use the page scheduler. See the
[limits](SPEC.md#message-channels-and-structured-cloning) and
[regression cases](../tests/mcp_stdio/channels.rs).

### Dedicated workers

The page owns the [script loader](../src/network/worker.rs). Only the
verified source, final URL and name reach the [worker runtime](../src/script/worker.rs).
The runtime runs on a blocking thread with a separate heap, stack and
interrupt handler. It receives no document or network handle.

```mermaid
sequenceDiagram
    participant P as Page
    participant L as Script loader
    participant W as Worker runtime
    P->>L: Request classic worker
    alt Document-owned Blob
        L->>L: Check registry, origin, CSP, MIME and byte limits
        break Refused Blob
            L-->>P: Schedule cancellable error without using worker slot
        end
        L->>L: Snapshot bytes before returning to page
    else HTTP script
        L->>L: Check each hop, MIME type and size
    end
    P->>L: Queue a copy of the first message
    L->>W: Start worker with bounded inbox
    loop Until close, cancellation or deadline
        W->>W: Process one turn and promise jobs
        W-->>P: Deliver one serialized reply
        P-->>W: Acknowledge after page callbacks finish
    end
    W-->>P: Retire the task
```

The [bounded copier](../src/script/copy_record.js) also serves IndexedDB.
No JavaScript reference crosses the runtime boundary. Termination cancels
the download, interrupts running script or wakes a waiting inbox. The
request journal records the script GET separately from message delivery.
See [supported types and limits](SPEC.md#dedicated-workers).

### Streaming events

The [EventSource transport](../src/network/event_source.rs) uses the
same request path as Fetch for origin, policy and redirect checks.
The [parser](../src/network/event_source/parser.rs) retains partial lines
across HTTP chunks and emits complete records at blank lines.

```mermaid
sequenceDiagram
    participant Page as QuickJS page
    participant IO as Network task
    participant Server as Same-origin stream
    Page->>IO: Schedule one cancellable GET
    IO->>Server: Request event stream
    Server-->>IO: Return HTTP 200 and event MIME type
    IO->>Page: Dispatch open
    Page-->>IO: Finish the turn
    loop While active and within limits
        Server-->>IO: Send UTF-8 event data
        IO->>Page: Deliver one complete record
        Page-->>IO: Finish listeners and microtasks
    end
    Page->>IO: Close subscription
    IO-->>Page: Retire the pending request once
```

Only one delivery can await acknowledgment. Closing during a callback
removes the subscription before the next delivery. An open or message
event keeps the request active for idle checks. The request journal
records the endpoint and terminal outcome under `EventSource` and
discards query parameters, event IDs and payloads.

### Shadow roots in initial HTML

After assigning element handles, [the document](../src/document/tree.rs)
detaches template fragments in tree order. It reuses the first valid
declaration's fragment as the host's shadow tree. Later fragment parsing
keeps ordinary template semantics. [Page bindings](../src/web.js) create
the host and root wrappers on first access, including access from a
custom element inside a closed root. A matching `attachShadow` clears
the parsed root through the existing DOM mutation path.

```mermaid
flowchart LR
    HTML[Initial HTML] --> Index[Assign element handles]
    Index --> Valid{First valid declaration on host?}
    Valid -->|Yes| Shadow[Separate shadow tree]
    Valid -->|No| Template[Inert template content]
    Fragment[innerHTML] --> Template
    Shadow -->|Open root| Page[Page script]
    Shadow -->|Both modes| Lifecycle[Custom element upgrades]
    Page -->|Publish result| Light[Light DOM]
    Light --> Agent[MCP and extraction]
```

In the development bridge, an explicit [open-root locator request](SPEC.md#open-shadow-locators-in-development)
also walks connected open trees. The worker caches encoded references for
one page of results. A page-local key binds a shadow reference to the
element, generation and full path of hosts. An action checks that path and
the host state again. A keyboard edit resolves the current focus directly
and pins the resulting revision. Cross-component moves invalidate earlier
handles. This is a DOM boundary within a worker, separate from OS isolation.

### Custom element upgrades

Each page owns a [custom element registry](SPEC.md#autonomous-custom-elements).
Rust walks the requested subtree, including shadow roots, and returns
matching node IDs. The JavaScript binding upgrades each wrapper in place
so page references and listeners survive. It tracks failed upgrades and
captures connection changes around native edits. Pages without definitions
skip the reaction scans.

### Slot notifications

For edits that may affect a slot, [Rust](../src/document/slots.rs)
compares node IDs on the affected shadow trees before and after the
edit. Moving a child can affect two roots. The host returns changed
slot IDs only when the edit succeeds. [The page runtime](../src/web.js)
keeps the first occurrence of each ID in an ordered set and schedules
a microtask shared with mutation observers. It takes both queues before
running callbacks, delivers observer records and then dispatches
`slotchange`. A listener's edits enter a fresh queue. The event bubbles
to the shadow root and stops there. See the [browser checks](results/slot-events/).

### Page environment and link resolution

The development build keeps media and style reads inside the page runtime.
[Media queries](../src/script/media.js) evaluate a fixed desktop profile.
The [style view](../src/web.js) reads inline declarations and selected
defaults on demand, so the same view follows DOM edits. When a custom
property read reaches the document root, [Rust](../src/document/styles.rs)
checks the page policy and parses eligible embedded styles on first use.
The document caches literal values, priority and selector specificity.
DOM mutations and policy changes discard the cache. These reads use
no display or external stylesheet requests.

```mermaid
flowchart LR
    JS[Page script] --> Query[Media query]
    Query --> Profile[Fixed desktop profile]
    JS --> Style[Read-only style view]
    Style --> DOM[Live DOM]
    Style -->|Root custom property| Cache[Document property cache]
    Cache -->|First read| Styles[Policy check and bounded CSS parser]
    Styles -->|Embedded styles| DOM
    DOM -->|Invalidate on edit| Cache
    JS --> Link[Anchor or area]
    Link --> Base[Current document base]
    Base --> URL[URL parser]
    URL -->|Attribute edit| DOM
    DOM -->|Explicit navigation| Policy[Network policy]
```

Reading a link uses the current base and the same parser as `new URL()`.
Writing a URL component updates the original node through the attribute
mutation path. Requests still pass the network checks when navigation
actually begins. The [Rust Book replay](../benchmarks/compat/#rust-book-navigation-and-theme)
exercises these paths with the installed documentation.

### Parsing HTML outside the active page

In the development build, [DOMParser and createHTMLDocument](SPEC.md#parsing-html-into-a-separate-document)
give a script a separate document to inspect. The [Rust implementation](../src/document/auxiliary.rs)
charges the source, URL and nodes to the page's existing mutation budget.
It stores the parsed tree under a separate document root in the same
arena. Parsing runs no scripts and issues no network requests.

```mermaid
flowchart TD
    HTML[HTML string] --> Parser[HTML parser]
    Parser --> Root[Separate document root]
    Root -->|Read| Fields[Text and resolved links]
    Root -->|importNode| Copy[Copy with new handles]
    Root -->|adoptNode| Move[Detach and keep handles]
    Copy -->|Insert| Page[Active document]
    Move -->|Insert| Page
    Page -->|Agent click| Handler[Page event handler]
```

A node can be connected to either document. Agent actions require the
active root. Moving a subtree changes its owner and base URL while
preserving JavaScript references. Comparing nodes follows the current
tree order, even after a move. The [jQuery check](results/jquery/)
reorders a list, inserts a parsed card and clicks its button. Code that
inserts untrusted markup still needs to sanitize it.

### Live traversal and modal dialogs

In the development build, the [TreeWalker implementation](../src/script/traversal.js)
keeps the cursor and filter in QuickJS. Each step follows live DOM links,
so edits affect subsequent visits. The [page bindings](../src/web.js)
read attribute names from the same nodes and expose `CSS.escape()` for
[building selectors](SPEC.md#walking-the-dom-and-building-selectors).

The [dialog bindings](../src/script/dialog.js) track return values, prior
focus and pending events. The [Rust document](../src/document.rs) keeps
a stack of modal node IDs. [Control discovery and actions](../src/document/semantics.rs)
check the top dialog even when an agent reuses an earlier reference.
Removing `open` or detaching a modal removes it from the stack. Closed
dialogs stay in the DOM but drop out of visible text and snapshot controls.
See the [dialog behavior and limits](SPEC.md#html-dialogs).

### Buffered responses and object URLs

In development builds the [transport](../src/network.rs) buffers up to
8 MiB for fetch and binary XHR. [Body handling](../src/network/response_headers.rs)
keeps valid UTF-8 without NULs on the string path. For other bodies the
[page loop](../src/script.rs) carries the bytes alongside the completion
event and copies them into a QuickJS `ArrayBuffer`. This preserves invalid
UTF-8 and embedded NULs without expanding the bytes into JSON numbers.
Rust still decodes ordinary HTTP text and JSON XHR responses.

The [page bindings](../src/web.js) give each response clone an independent
cursor and reader lock over the buffered data. Default readers return
copies of byte ranges or UTF-8 chunks encoded from strings. Releasing
a lock preserves the cursor. No read starts another network request.

The [Blob registry](../src/script/blob.js) belongs to one document.
[Native helpers](../src/script/body.rs) supply random identifiers and
bounded UTF-8 conversion. For a whole-body read, Rust borrows the exact
byte range of the private view. The decoder enforces the size limit
before and after UTF-8 replacement. The borrow ends before returning
to QuickJS. Streaming `TextDecoder` keeps its own incremental state.
[Content policy](../src/content_policy.rs) checks
for explicit `blob:` permission in each applicable connection directive.
A local GET captures the bytes before queuing a page task. Revocation
removes the entry for future reads. Text XHR uses the same native decoder
for local bytes. These reads generate no network events.

The development [worker loader](../src/script/worker.rs) separately checks
the effective worker directive and sandbox permissions. A private binding
copies at most one validated script into a page-local slot. The worker
task must match both its ID and URL. The loader clears unclaimed bytes
at the end of the turn, including immediate termination. Neither script
bytes nor a network request appear in the HTTP journal. The same runtime
limits apply to HTTP and Blob workers. See [Blob API limits](SPEC.md#blobs-and-object-urls).

### Response metadata

For an HTTP fetch or XHR the [transport](../src/network.rs) follows
approved requests and [filters the final headers](../src/network/response_headers.rs)
before serializing any metadata to QuickJS. Seven names pass the filter.
The worker checks the field count and total bytes before delivering
the buffered body and metadata together. Intermediate redirects,
cookie fields and custom headers never enter the page's response list.
An incomplete body yields an error without a header list.

The [page bindings](../src/script/headers.js) give each clone its own
list and preserve its mutation rules. The network journal still records
request outcomes without storing headers. The debugger and MCP response
shapes are unchanged.

### Page callbacks

In development builds the [page loop](../src/script.rs) waits for the
earliest timer or frame alongside network results and client actions.
Each page owns its deadlines. Clearing a timer releases its pending slot
in the same turn. The [bindings](../src/web.js) map a repeating timer's
stable public handle to a fresh task on each tick, so a callback or a
promise it queues can stop the interval.

Frame requests share one wake-up after about 16 ms. The page snapshots
their IDs and reads its monotonic clock once. It checks each ID again
before invocation and drains microtasks between callbacks. The entire
batch shares one execution deadline. Each registration still counts
toward the page's 32 pending slots and 512 total tasks. No frame draws
pixels. Network idle tracks requests independently of scheduled work.

### JavaScript startup

Scripted pages each get a new QuickJS runtime. The process caches only
the bytecode for its own [browser bindings](../src/web.js). A temporary
compiler runs without page data or host bindings. It compiles the core
installer and 21 optional modules under one heap limit and cancellation
deadline. It strips source and debug information. No page supplies bytecode.

QuickJS copies nested functions when loading a module. The page loads
the core installer immediately. Each of the following 21 groups loads
once per page on demand. Reading a constructor also loads its group.

| Module | First use |
| --- | --- |
| [Range and selection](../src/script/ranges.js) | Create a range, request a selection or read a constructor |
| [Message channels](../src/script/channels.js) | Read `MessageChannel`, `MessagePort` or `structuredClone` |
| [IndexedDB](../src/script/indexed.js) | Read the factory or a database interface |
| [WebSocket](../src/script/web_socket.js) | Read `WebSocket` or `CloseEvent` |
| [Date formatting](../src/script/date_time.js) | Read `Intl.DateTimeFormat` or call a localized `Date` method |
| [Requests and bodies](../src/script/requests.js) | Call `fetch`, create an object URL, send XHR or open a Blob worker |
| [XHR, Worker and EventSource](../src/script/clients.js) | Read any of the three constructors |
| [Cancellation](../src/script/cancellation.js) | Create an abort controller, use a signal or send XHR |
| [Form data](../src/script/forms.js) | Construct form entries or submit a form |
| [Keyboard](../src/script/keyboard.js) | Dispatch a key or interact with a control |
| [Mutation observers](../src/script/observers.js) | Read `MutationObserver` or `MutationRecord` |
| [Custom elements](../src/script/custom_elements.js) | Read `customElements` or its registry constructor |
| [Links](../src/script/hyperlinks.js) | Wrap an anchor or image-map area |
| [Select controls](../src/script/select.js) | Wrap a select or option |
| [Validation](../src/script/validation.js) | Check a field, sanitize numeric input or validate a submission |
| [Inline frames](../src/script/inline_frames.js) | Connect a parsed frame or wrap an iframe |
| [Dialogs](../src/script/dialog.js) | Wrap a dialog |
| [Tree traversal](../src/script/traversal.js) | Create a tree walker or read `NodeFilter` |
| [Media elements](../src/script/playback.js) | Wrap an audio or video element |
| [Styles](../src/script/styles.js) | Read `CSS`, inline style or computed style |
| [Media queries](../src/script/media.js) | Call `matchMedia` |

The private loaders accept no path or byte buffer. Each returns a
synchronous factory without draining pending promises. This keeps the
first read inside the current callback. The core captures the date,
JSON and event functions needed at setup before running page code.
IndexedDB reads the live event-loop turn through a closure so a later
transaction still follows the current page turn. See the
[measurements and descriptor behavior](results/on-demand-apis/).

The request module shares one object URL store across Fetch, XHR and
workers in a page. Workers read the current task queue and next ID through
closures because the queue changes between host turns. The core captures
byte copying and URL map operations before page code runs. Reading
`fetch` alone keeps the module unloaded. Message channels can clone
ordinary values without loading it and use the page's original Blob class
once it exists. The [500-tab comparison](results/active-tabs/) exercises
the database, socket and date modules on every page while skipping
requests. The [mixed workload](results/mixed-tabs/) also exercises
Blob URLs, fetch, stream readers, ranges and structured cloning.

The core schedules observer delivery and slot changes in one microtask.
Slot changes alone leave the observer module unloaded. The core checks
frame readiness without initializing frames on unrelated pages. It also
keeps the live submission count and pending navigation so click handlers
that move focus or navigate can interrupt a keyboard action.

When several tabs start together in one process, the first compiles the
installer while the others wait for the same immutable bytes. A failed
compilation leaves the cache empty so another tab can retry. Each tab
installs its own functions, globals, module map and task queue. Calls from
JavaScript to the Rust DOM encode a result or error directly into JSON.

The page runtime starts cycle collection at 1 MiB so it can construct
the long-lived browser objects with fewer scans. QuickJS adjusts the
threshold after collecting cycles. The separate 32 MiB page heap limit
applies throughout setup and execution. Each page installs immutable
constants on both the constructor and its prototype from one set of
descriptors. The [paired tests](results/page-startup/) measure elapsed
time and sampled private memory separately.

```mermaid
flowchart LR
    Source[Bundled browser APIs] --> Compiler[Temporary compiler]
    Compiler -->|Success| Bytes[Process bytecode cache]
    Bytes -->|Core| A[Fresh QuickJS runtime A]
    Bytes -->|Core| B[Fresh QuickJS runtime B]
    Bytes -->|Five separate modules| Optional[Private loaders]
    Optional -->|First access in A| A
    Optional -->|First access in B| B
    A --> Tab[Interactive tab]
    Tab --> First[Snapshot at navigation]
    B --> Crawl[Crawl startup checks]
    Crawl --> Wait[Wait for selector and quiet interval]
    Wait --> Ready[Snapshot at the settled revision]
```

The crawler checks the startup turn for errors before waiting. It skips
the initial snapshot and its history copy because no caller reads them.
Ordinary navigation still returns the initial snapshot. Both paths use
the same response, script loader and document policy checks.

In the [ten-session experiment](results/v2.1.0/#ten-concurrent-javascript-opens),
each Windows worker starts with an empty bytecode cache. All ten pages
begin receiving HTML together. The test checks that cookies, JavaScript
state, storage and session history stay separate.

The [500-tab check](results/page-startup/#500-simultaneous-tabs) uses
20 processes with 25 sessions each. The loopback server waits for every
initial request. The driver then checks every original document before
any revisit or close. Static mode reads URLs by snapshot. Scripted mode
requires each tab's own button handler to report its state. Separate
report schemas preserve that distinction during offline verification.

Stripping the installer source changes how a built-in method looks to a script. Its
`Function.prototype.toString` result contains `[native code]`, and its
internal source locations are unavailable. Classic scripts and modules
written by the page retain their source. The [paired experiment](results/quickjs-installer/)
measures cold and warm setup independently of navigation.

### Large HTML documents

The transport enforces the existing 8 MiB input and decoded limits and
finishes character decoding before parsing. For documents larger than
32 KiB the [parser](../src/document/incremental.rs) feeds html5ever up to
32 KiB of UTF-8 per step. It checks the 100,000-node limit after each
step and at EOF. Small documents use a single parser input. DashDOM checks
only the proposed chunk boundaries for byte order marks. If a later chunk
would begin with U+FEFF, it feeds the whole document at once to preserve
the tokenizer's handling of that character.

Ordinary navigation and static crawls release the decoded string before
indexing the DOM. A static comparison can still borrow the response for
its scripted pass. Scripts start after parsing and content policy checks.
Clients receive the complete document. Network delivery, parser input
and script execution remain separate stages.
The [CLI comparison](../benchmarks/PARSER.md) measures the whole read,
including startup, transfer, parsing and extraction.

## Navigation history

Each tab owns a [bounded journal](../src/document/history.rs). Scripts,
MCP and the Playwright bridge use the same current entry. A script can
push two different states with identical URLs. The bridge maps stable
entry IDs to CDP IDs so a Back action visits the correct state.
Same-document traversal retains the live DOM. A reload or a traversal
to another document runs the normal network checks and replaces the DOM
only after a successful load. Clients receive redacted URLs. The engine
uses its own stored destination when it needs to fetch a page.

## Choosing a worker and a destination

The optional [MCP broker](../integrations/isolation/) checks each tool name
against its visible catalog before looking up a session. The operator may
log the permission decision without logging page data or arguments. A
persistent tab owns a worker. A [disposable call](../integrations/isolation/DISPOSABLE.md)
closes its worker after a single navigation or workflow, including failures.
It never repeats an action after a lost response.

With [site assignments](../integrations/isolation/ORIGINS.md), the broker
maps a known session label to one configured HTTP(S) origin at launch.
The engine checks the normalized origin before each request and redirect.
An operator may instead share a list of permitted origins across workers.
Existing private-address, same-origin, CORS and document policies still
apply. The connection is a single trust boundary.

## What the operating system enforces

| Worker mode | Enforced boundary | What remains shared |
| --- | --- | --- |
| Native | Separate memory, minimal environment and temporary working directory | Host account permissions, network and kernel |
| [Windows job](../integrations/isolation/#native-windows-jobs) | One worker, up to 768 MiB of committed memory and 120 seconds of user CPU. Closing the last job handle stops the worker. | Filesystem access, network and host account permissions |
| [macOS limits](../integrations/isolation/REPORT.md#macos-worker-limits) | CPU and open descriptor limits, no regular file growth or core dumps. The launcher reads back limits before executing the worker. | Filesystem visibility, process memory, network and host account permissions |
| Linux x64 and ARM64 sandbox | Landlock file rules, seccomp filters, no new privileges, CPU affinity and resource limits. Setup must succeed before the worker runs. | Host kernel, network and PID namespace |
| [Isolated Linux reads](../integrations/isolation/#isolated-reads-on-linux) | A fresh sandbox for each static HTTPS navigation or CSS extraction. Outbound TCP connections are restricted to port 443. | Host kernel, resolver and broker. UDP traffic requires separate host controls. |
| Docker | Unprivileged user, read-only root, dropped capabilities, CPU, memory and process limits. Networking is off by default. | Host kernel. Enabling bridge networking requires host-level egress controls for stronger restrictions. |

Use the [worker report](../integrations/isolation/REPORT.md) to inspect
the limits on the target host. The broker checks the Windows job limits after assignment. In Docker
mode it creates a stopped container, inspects its settings, then attaches
to that same container ID. A failed check stops startup before the broker
sends any MCP request. The [isolation guide](../integrations/isolation/)
lists the checks and host requirements.

Use a separate deployment for each trust boundary. The broker controls
worker launch and must stay trusted. No mode promises complete browser
isolation. See [deployment guidance](../SECURITY.md), the
[compatibility tests](DEVELOPMENT.md) and the
[dedicated benchmark procedure](DEDICATED_LINUX.md).
