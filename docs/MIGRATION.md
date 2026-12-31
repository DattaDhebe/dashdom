# Upgrade a local DashDOM deployment

[Español](#español) · [CLI and MCP contract](STABILITY.md) · [SDK examples](../integrations/clients/README.md)

This guide covers v1.9.0 through [v2.1.1](https://github.com/DattaDhebe/dashdom/releases/tag/v2.1.1).
It assumes you already have a trusted executable and matching source
or local packages. The [1.x and 2.x compatibility policy](STABILITY.md)
covers the core CLI and MCP interfaces. Match SDKs, the Playwright bridge
and worker helpers to the engine you deploy. The bridge covers a subset
of Playwright. Test your specific operations separately. DashDOM executes
JavaScript without graphical layout or screenshots.

## Upgrade to 2.1.1

Keep the same CLI commands and MCP configuration. Restart the local MCP
server after replacing the executable. The [Markdown preview](SPEC.md#choose-how-much-to-return)
can include more text and a Results section. Use selectors or structured
tools for exact values. The JSON overview and article offsets retain
their previous limits.

Blocking classic scripts can now [write HTML fragments](SPEC.md#writing-html-from-a-classic-script).
When comparing a scripted crawl against an older baseline, review new
content and links inserted by these scripts. No new permissions are needed.

## Upgrade to 2.1.0

Existing CLI and MCP callers can keep their commands. Crawls still start
with JavaScript off. Scripted pages default to 64 slots and strict error
handling. Only `dashdom crawl --javascript` accepts
[`--max-scripts N`](CRAWLING.md#script-count-per-page), where `N` ranges
from 1 to 256. Leave it out for reviewed button observations.
Navigation, MCP and the
[stable Rust reader](RUST.md#compatibility-in-2x) need no changes.

- **Reading results.** Accept the optional `javascript.max_scripts`
  field. When script statistics are present, an omitted limit means 64.
  With `--recover-scripts`, some module errors that previously stopped
  a page now leave a [partial read](CRAWLING.md#partial-reads). Check
  `pages[].error` and all three `script_issues` counters before using text.
- **Resuming.** The omitted limit and explicit 64 preserve the previous
  export settings digest. Repeat a custom limit on resume. Start a fresh
  export and fingerprint baseline when changing the limit. Use separate
  runs to compare recovery behavior across versions.
- **Rust crawler users.** The lower-level `crawl` structs are outside
  the static reader contract. Add `max_scripts: None` to exhaustive
  `CrawlSettings` and `ScriptStats` literals. A `CrawlSettings` literal
  using `..Default::default()` already selects the default. Use
  `Some(96)` on `CrawlSettings` to request 96 slots with JavaScript
  enabled. Update exhaustive field patterns or add `..`.

The [local fixtures](../benchmarks/compat/script_limits.py) cover the
script count boundary and a module rejection after top-level `await`.
The [three-site study](../benchmarks/compat/SCRIPT_COUNTS.md) uses fresh
responses. Neither adds sites to the compatibility score.

## Upgrade to 2.0.2

Keep the same CLI flags, MCP configuration and crawl checkpoints.
Concurrent tabs in one worker now share the first successful compilation
of the built-in browser APIs. Each page still runs in its own JavaScript
runtime. Separate processes compile their own copies.

The crawler retains its first snapshot after the configured wait. If
you collect content that appears after a timer, keep using an explicit
selector. A quiet network alone cannot predict the next DOM update.
An ordinary navigation still returns its initial snapshot.

The [Windows comparison](results/v2.0.2/#ten-concurrent-javascript-opens)
uses the v2.0.1 and v2.0.2 ZIPs. Follow the [benchmark guide](../benchmarks/compat/STARTUP.md)
to repeat the ten-session test on your own hardware.

## Upgrade to 2.0.1

Existing commands and SDK calls work unchanged. If a crawl uses
`--recover-scripts`, check all three [issue counters](CRAWLING.md#partial-reads)
before accepting text. A missing module dependency or a failing startup
listener can now yield a partial result. Late classic failures can change
an earlier clean classification to partial. Use a fresh checkpoint when
comparing results across versions so a resumed crawl does not mix counts.

## Upgrade to 2.0.0

Keep your current CLI or MCP command and check the same inputs and
outputs before switching. In a complete Git checkout with the v1.0.0
tag available, [replay the original clients](STABILITY.md#replay-the-v100-clients)
against the candidate. Test your own integrations as well.

For Rust applications, pin the matching release and follow the
[reader contract](RUST.md#compatibility-in-2x). Existing browser internals
may change. The [coordinator](../integrations/cluster/) is optional.
Drain queue entries and save required results before a restart or
rollback. Issue a new revision after restarting. To restore pending
reads after a crash, [configure a journal](../integrations/cluster/#recover-a-stopped-queue)
before submitting jobs. Reply bodies and audit records live in memory.
Check whether an interactive action
completed before attempting it again.

## Before switching traffic

1. Record the current executable path, SHA-256, source commit, SDK versions,
   launch flags and worker limits. Keep the old installation intact. Stop
   writers before copying [preference files](PROFILES.md) or crawl checkpoints.
2. Stage the candidate in a separate directory and environment. Verify the
   binary against your trusted checksum. For packaged clients, use a fresh
   Python virtual environment or Node project. Older CLI-only packages
   lack the SDK imports. Check the actual files installed on each target.
3. Run the following from the matching checkout. Substitute the candidate
   path, appending `.exe` on Windows. The client tests need Python 3.11+
   and Node.js 20+. These checks use local fixtures, including loopback.

   ```sh
   target/release/dashdom --version
   python -B scripts/check_v1_contract.py target/release/dashdom
   python -B integrations/clients/test_clients.py target/release/dashdom
   python -B integrations/clients/test_read_pool.py --dashdom target/release/dashdom
   ```

4. Check `tools/list` with the intended launch policy. Confirm required
   inputs such as `dashdom_click.inputSchema.properties.revision`. Test a
   read, shutdown and fresh startup in one staging worker before expanding
   traffic. Stop the rollout if any required capability or cleanup check fails.

## Choose the process boundary

| Deployment | Use | Operational limit |
| --- | --- | --- |
| One static page | Python `read_page` or Node `readPage` | Each call starts and closes a native `mcp --access reader` worker. JavaScript is off. Another offset refetches the URL. |
| Interactive page | `DashDOM` over local MCP stdio | Up to 32 named sessions in one native browser process. Python serializes calls. Node can overlap calls on different tabs. |
| Independent pages | [Python read pool](../integrations/clients/READ_POOL.md) | 1–16 worker slots. Each worker stays on its initial origin and resets the session after each read. |
| Link discovery | [Crawl scheduler](../integrations/clients/CRAWL_POOL.md) | 1–8 native site crawls. Per-domain limits count simultaneous sites. Each origin has its own robots checks and pacing. |

Keep the executable, network policy and resource limits in the host
configuration. Private-network access is off by default. Use `https_only`
and `allow_origins` in Python or `httpsOnly` and `allowOrigins` in Node.
An explicit list accepts 1–64 exact origins, including effective ports.
Include only destinations the workload needs. Page scripts can make
requests with side effects.

The standard process runs with the launching account's OS permissions.
The optional [isolation broker](../integrations/isolation/README.md) and
read pool offer these host-specific controls.

| Native target | Broker flag | Read pool `policy` | Scope |
| --- | --- | --- | --- |
| Windows x64 | `--windows-job` | `"windows-job"` | Process count, committed memory and cumulative user CPU. Filesystem permissions stay unchanged. |
| Linux x64 or ARM64, glibc | `--linux-sandbox` | `"linux-sandbox"` | Requires an unprivileged account, Landlock ABI 4+, libseccomp and compatible library paths. Test on the deployment host. |
| macOS x64 or ARM64 | `--macos-limits` | `"macos-limits"` | [CPU and file limits](../integrations/isolation/REPORT.md#macos-worker-limits). No worker memory quota. |

## Handle changing pages and uncertain actions

The examples use the source checkout. Set `DASHDOM_BIN` to the absolute
executable path for these examples. Replace `https://staging.example.org`
with an authorized HTTPS origin serving the [timetable](routes.html) and
its adjacent JavaScript files. With SDK-bearing packages, import
`from dashdom import DashDOM` or `import { DashDOM } from "dashdom"`.

For two adjacent text slices, pin the second read to the first revision.
If the worker reports `stale_reference`, the helper reads from zero once.
Discard all earlier text when `restarted` is true.

```python
import os
from integrations.clients.dashdom import DashDOM

origin = "https://staging.example.org"
with DashDOM(os.environ["DASHDOM_BIN"], https_only=True, allow_origins=[origin]) as browser:
    tab = browser.tab("review")
    tab.read(origin + "/routes.html", javascript=False)
    first = tab.text_window(limit=500)["page"]
    text = first["text"]
    if first["next_offset"] is not None:
        step = tab.text_window(limit=500, offset=first["next_offset"], revision=first["revision"])
        text = ("" if step["restarted"] else text) + step["page"]["text"]
```

For a single approved action, supply a host-assigned ID and a fresh
revision. This Node example uses the fictional timetable with scripts
enabled. Save it as an ES module in the checkout root.

```js
import { DashDOM } from "./integrations/clients/dashdom.mjs"

const origin = "https://staging.example.org"
const browser = await DashDOM.open(process.env.DASHDOM_BIN, {
  httpsOnly: true, allowOrigins: [origin]
})
let completed = false
try {
  const tab = browser.tab("routes")
  await tab.read(origin + "/routes.html", {idle_ms: 100})
  await tab.call("dashdom_select", {
    target: {role: "listbox", name: "Route features"}, values: ["bike", "step-free"]
  })
  const {page} = await tab.textWindow({limit: 500})
  await tab.clickOnce("routes-check-1", "button", "Find trains", {revision: page.revision})
  await tab.wait("#result", {text: "G24"})
  completed = true
} finally {
  try {
    await browser.close()
  } catch (error) {
    if (completed) throw error
    console.error("Worker cleanup also failed")
  }
}
```

Python's equivalent is `tab.click_once(action_id, "button", "Find trains", revision=rev)`.
Use 1–128 ASCII letters, digits, dots, underscores or hyphens for the ID.
The client reserves up to 1,024 IDs across tabs before dispatch. The guard
ends with that client instance. Plain clicks, other clients and restarts
have independent behavior. Keep an external action record if jobs can move
between processes. After a lost reply, check the outcome at the destination
before authorizing any further action. Never replay a click automatically.

## Drain and recover

For independent reads, bound admission as well as concurrency. This
source-only pool uses static reads and leaves OS resource policies unset.

```python
import os
from integrations.clients.read_pool import ReadPool

origin = "https://staging.example.org"
with ReadPool(os.environ["DASHDOM_BIN"], workers=2, per_origin=1,
              capacity=8, allowed_origins=[origin]) as pool:
    result = pool.submit(origin + "/routes.html", selector="h1").result()
    if result["status"] != 200 or not result["texts"]:
        raise RuntimeError("Staging read failed")
```

Stop accepting jobs before shutdown. A normal pool exit drains work.
`close(cancel_pending=True)` cancels queued jobs and waits for active ones.
Timing out a caller's `Future.result()` leaves the running GET in progress.
A full pool raises `BufferError`. A failed read retires its worker without
retry. If cleanup fails, check `stats()["cleanup_errors"]`, stop dispatch
and verify the old process has exited before starting a replacement.

For a direct SDK client, use Python's context manager or await Node's
`browser.close()` in `finally`. Closing the client rejects outstanding
requests across tabs. It cannot undo completed actions. The SDK transport
deadline is 70 seconds per request. Close allows three seconds for EOF,
then escalates with bounded waits. Allow additional time for process
cleanup in your supervisor. Neither SDK exposes per-call cancellation here.

| Observation | Response |
| --- | --- |
| `transport_timeout`, `transport_closed` or `transport_error` | Retire the client. Check pending actions and verify cleanup. A new process needs fresh navigation and references. |
| `duplicate_action`, `action_limit` or `unsupported_revision` | Stop dispatch. Inspect the action record or the worker's advertised schema. |
| `revision_mismatch` | Discard the inconsistent text window and inspect the page again. |

Diagnostics are optional. Python timeouts raise `TimeoutError`. A Python
EOF error can have no diagnostic. Check `getattr(error, "diagnostic", None)`
or `error.diagnostic?.code` before branching. A cleanup failure may appear
as a Python exception note or a rejected Node close. Record counts and
codes without copying page text, raw errors or URLs into logs.

## Roll back

Drain the candidate and verify all its workers have stopped. Restore the
previous binary, client environment, worker settings and matching state
copies together. Recheck the CLI and MCP contract, then start one fresh
read. URL profiles omit cookies and form state. Restoring one can navigate
and execute scripts. Closing a tab explicitly forgets its saved preferences.
Keep crawl outputs separate. Batch `--resume` requires matching inputs,
settings and executable and starts only pending sites. Inspect interrupted
sites individually before continuing from a native checkpoint.

## Español

Esta guía cubre desde la versión 1.9.0 hasta la 2.1.1. Reinicia el servidor
MCP al sustituir el ejecutable. La vista Markdown puede incluir más texto
y resultados de formularios. Los scripts clásicos que bloquean el análisis
pueden insertar fragmentos completos de HTML con `document.write()`.
Se mantienen los contratos de la CLI y de MCP. En la versión 2.1.0,
`crawl --javascript` permite ajustar el límite de scripts por página
con `--max-scripts N` (de 1 a 256, con 64 por defecto). Si activa
`--recover-scripts`, revise `script_issues` antes de aceptar el texto.
Un error al ejecutar un módulo puede dejar una lectura parcial.
Si usa el coordinador opcional, termine
las tareas y guarde los resultados antes de reiniciar. Para recuperar las lecturas
pendientes, [configure el registro local](../integrations/cluster/#recover-a-stopped-queue)
antes de enviar tareas. Use una revisión nueva al reiniciar. Para actualizar una instalación
local, conserve juntos el ejecutable, los clientes y la configuración de
cada entorno.

1. **Anote la ruta y el SHA-256** del ejecutable actual. Detenga
   las escrituras y copie las preferencias y los puntos de control. Pruebe
   el candidato en otro directorio con los comandos de
   [verificación](#before-switching-traffic). Revise `tools/list`.
2. **Use Python 3.11+ o Node.js 20+.** Restrinja los orígenes
   HTTPS desde el servidor. Para una página estática, use `read_page` o
   `readPage`. Para varias páginas, limite la cola y la concurrencia por
   origen con [ReadPool](../integrations/clients/READ_POOL.md). Compruebe
   los [límites del sistema](#choose-the-process-boundary) en cada equipo.
3. **Si `restarted` es verdadero**, descarte los fragmentos
   anteriores. Use `click_once` o `clickOnce` con una revisión reciente y un
   identificador único por acción. El registro local se pierde al reiniciar.
   Si se pierde la respuesta, verifique el resultado antes de continuar.
4. **Deje de aceptar tareas.** `close(cancel_pending=True)` cancela
   la cola y espera a las tareas activas. Cierre el cliente con `with` en
   Python o `await browser.close()` en Node. Puede faltar el diagnóstico.
   Si falla el cierre, compruebe que el proceso haya terminado.
5. **Para volver al entorno anterior**, restaure sus propias copias de
   estado. Repita las pruebas y una lectura. Revise las acciones inciertas
   y los rastreos interrumpidos por separado. Evite repetirlos automáticamente.

## Continuous operation

Use the [seven-day test plan](../benchmarks/compat/SEVEN_DAY.md) before
adopting a build for sustained operation. The CI smoke only exercises two
local sessions. The checker requires 168 uninterrupted hours with the
same executable digest, version, cadence and memory budget. Short runs
and previous builds do not count toward that result.
