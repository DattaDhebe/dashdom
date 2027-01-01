# Can the Lightpanda adapter detect a bad scripted read?

**Eight of eight local controls classified as expected.** On 1 January 2027
the unprivileged Debian Linux x64 guest ran a fresh Lightpanda 1.0.11 MCP
worker per case. Only loopback was available. No public pages or scored
pilot attempts are included. [First attempts](controls.jsonl) ·
[Harness](../../../../benchmarks/compat/lightpanda_control.py)

| Local case | Before | After | Decision |
| --- | --- | --- | --- |
| Inline script | Loading | G24 | Requires scripts |
| Delayed update | Loading | G24 | Requires scripts after waiting |
| External script | Loading | G24 | Requires scripts |
| Initial answer | G24 | G24 | Already present |
| No update | Loading | Loading | Miss |
| Synchronous throw | Loading | G24 | Script error |
| Rejected promise | Loading | G24 | Script error |
| HTTP 403 after setting the value | Loading | G24 | Request error |

The driver parsed the exact source on an empty control page using
`DOMParser` before visiting the fixture. A server recorded the digest of
every response. Only one task HTML request was allowed. The static parse
made no script requests. A mutation observer restarted a 310 ms timer
after changes. The delayed case saw one mutation and returned after 432 ms.
Each record includes a separate interval since the last response.

The MCP `consoleLogs` result was empty for both script failure cases.
The worker's `page_error` log flag distinguished each failure. The HTTP
denial required server evidence. The adapter saves these signals without
copying diagnostic text. An answer alone cannot prove the page worked.

This checks the adapter on fixed, trusted fixtures. It cannot authorize
visits, enforce public network policy or establish that arbitrary pages
have finished all their work. The [ten-task pilot](../pilot/) still needs
reviewed sites and a network broker that enforces the registered limits
for every engine. Until then keep the live rows untested.

## Replay offline

```sh
python3 -B benchmarks/compat/lightpanda_control.py --check docs/results/launch/pilot-control/controls.jsonl
python3 -B benchmarks/compat/test_lightpanda_control.py -v
```

For a fresh run use the [same Linux x64 guest and pinned executable](../protocol-three/).
Run as a non-root user with only loopback, Python 3.11+ and a new output path.
The harness accepts no page URL.

```sh
python3 -B benchmarks/compat/lightpanda_control.py --lightpanda /usr/bin/lightpanda --out controls.jsonl
python3 -B benchmarks/compat/lightpanda_control.py --check controls.jsonl
```
