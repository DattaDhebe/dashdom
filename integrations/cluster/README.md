# Coordinate static page reads

Use the optional [Python coordinator](coordinator.py) to give several agents
access to the same approved reading list. Each request names an entry in
that list. A fresh process reads one document with JavaScript disabled.
Use Python 3.11 or later and a build that supports `dashdom mcp --access reader`.

## Run the project example

From a checkout, pass the path to an executable you trust. This command
reads the public DashDOM install and agent guides once each.

```sh
python -B integrations/cluster/check_project.py --dashdom target/release/dashdom --live-project-pages
```

The [example](check_project.py) submits two jobs, checks that the viewer
receives no page text and resubmits the same identifiers. The second
dispatch should claim zero jobs. Add `--restart` to stop the first
coordinator between reads, open a new revision and check that only
the second read still needs a worker. The console shows the status codes,
text lengths, truncation flags and counters. Treat all page content as
untrusted data, including instructions addressed to an agent.

## Configure a host

The embedding service authenticates each user, maps that user to a
workspace and actor, and owns the worker commands. Keep this configuration
out of agent prompts. A new run needs a unique revision. Never reuse a
revision after a restart or change the approved resources within a run.

Workspace names, actor names, resource slots, endpoint names and job IDs
must match `[a-z][a-z0-9_-]{0,31}`. The revision must match
`[A-Za-z0-9_-]{1,64}`. A fresh UUID in hexadecimal works for the revision.

```python
from uuid import uuid4
from integrations.cluster.coordinator import Coordinator, Endpoint

run_id = uuid4().hex
# Configure the worker with this revision before dispatch.
# The operator provides an absolute executable path and fixed arguments.
endpoint = Endpoint("team", worker_command)
queue = Coordinator(
    revision=run_id,
    workspaces={"team": {
        "resources": {"guide": "https://dattadhebe.github.io/dashdom/install.html"},
        "roles": {"sam": "reader", "observer": "viewer", "owner": "admin"},
        "quota": 20, "active": 2,
    }},
    endpoints={"north": endpoint, "south": endpoint},
    per_origin=1, concurrency=2, retention_seconds=60, audit_capacity=32,
)
queue.submit("team", "sam", "read-1", run_id, "guide")
# Inside the host's event loop
result = await queue.dispatch(max_claims=2)
job = queue.get("team", "sam", "read-1")
if job["status"] == "done" and "reply" in job:
    page = job["reply"]["results"][0]["data"]
```

Configure each [worker](worker.py) with a read-only JSON file containing
the same `workspace`, `revision` and `resources`. Use a tuple of arguments
like the one in [the example](check_project.py), or an existing authenticated
transport to the worker. See [Docker and Kubernetes](deploy/) for examples.
All worker names are unique within the coordinator. Give each endpoint
one execution slot. Set timeouts on the remote process and its descendants.

A worker receives one JSON line on stdin followed by EOF. The claim contains
the workspace, revision, slot, time limit and a digest of the approved
configuration. The worker checks the digest before starting the native
reader. It returns one result over stdout and exits. The digest detects
configuration drift. Authentication, transport encryption and process
isolation belong to the host.

## Scheduling and permissions

| Role | Access in this workspace |
| --- | --- |
| Reader | Submit approved slots, retrieve own results and cancel own queued jobs |
| Viewer | Check job state and aggregate usage without reading bodies |
| Admin | Submit jobs, read all retained results, cancel queued jobs and inspect the optional audit trail |

The [scheduler](scheduler.py) rotates between eligible origins, preserving
insertion order within each origin. The per-origin cap covers every workspace.
The coordinator rotates endpoint assignments as slots become available.
Only one dispatch may run per coordinator. Call it again for a new batch.

`concurrency` limits both simultaneous local transports and outstanding
leases across all workspaces. An unconfirmed read keeps a slot even after
a transport exits or a caller cancels `dispatch()`. Other slots can keep
serving jobs. A confirmed success or failure frees its slot immediately.
Otherwise the lease expires after the configured timeout rounded up to
whole seconds plus 15 seconds. A dispatch can return with jobs still
queued when all eligible slots are occupied. It does not wait for lease
expiry. Call `dispatch()` again to serve those jobs.

- A job ID is unique in a workspace for the entire revision. Repeating it
  with the same actor and slot returns its state. A different binding fails.
- A claim changes the state to `running`. A successful result contains an HTTP
  2xx status, title, up to 4,000 text characters and a `limited` flag. Confirmed
  errors end as `failed`. A transport failure or cancellation after dispatch
  can leave a job running. After the lease deadline it becomes `lost`.
- A lost job is never automatically retried. Confirm remote termination before
  reusing infrastructure. Killing a local transport process does not establish
  that a remote process exited.
- Only approved HTTPS addresses without credentials, queries or fragments
  can be configured. Each worker limits redirects to the selected origin.
  Page actions, scripts, authenticated browsing and shared cookies are outside
  this protocol. Keep sensitive actions in a separate [human-approved workflow](../workflows/APPROVALS.md).

## Retention and limits

By default, at most 256 jobs may be queued or running across workspaces.
The coordinator starts up to four processes at a time. It accepts 4,096
distinct jobs over its lifetime. Drain the run and allocate a new revision
before admitting more. The default queue lives in memory. To carry
admissions across a restart, configure a journal before the first job.

Within each workspace, `quota` caps the combined number of queued and
running jobs. It also sets a separate cap on retained reply bodies.
Set `active` between 1 and `quota` to limit how many jobs run at once.

Reply retention defaults to five minutes. The 4 MiB reply budget is divided
equally among workspaces. Older bodies can be evicted earlier under pressure.
Job status remains available. Call `expire()` on a timer during idle periods
to purge bodies and mark expired leases. Reading a body never renews it.

`stats(workspace, actor)` returns counters. `audit(workspace, actor)` requires
an admin. Set `audit_capacity` to 1–256 for an in-memory history of transitions
and counts. The default is zero. Each workspace has its own sequence and an
overwrite count. The history contains no actor names, job IDs, destinations
or page data. It cannot serve as a durable compliance log.

## Recover a stopped queue

An optional [SQLite journal](journal.py) lets a single host resume
unclaimed reads after a crash. Give it an absolute path to a new file
in a private directory on a local disk. Keep one live owner. The journal
commits each admission, claim and outcome synchronously. Allow for the
extra disk latency when choosing a timeout.

```python
from pathlib import Path

path = Path("/private/service-data/read-run.sqlite")
queue = Coordinator(revision=run_id, workspaces=spaces, endpoints=workers,
                    journal=path)
```

Before recovery, stop the previous coordinator and confirm that its
readers and transports have exited. Keep the same approved resources,
workspace roles, quotas, `capacity` and `max_jobs`. Configure workers
with a **new** revision. Pass the previous revision explicitly.

```python
queue = Coordinator(revision=new_id, workspaces=spaces, endpoints=new_workers,
                    journal=path, recover_after_stop=run_id)
```

| Last committed state | State after recovery |
| --- | --- |
| Pending | Queued in original admission order within its origin |
| Running, even if the transport never started | Lost, with no automatic retry |
| Done, failed, cancelled or lost | Same state, no reply body |

All of these IDs still count toward `max_jobs`. Resubmitting the same
binding with the new revision returns the restored state. Check the
outcome separately before deciding whether to submit a new ID.
The journal records aliases, job IDs, revisions, a configuration digest
and status. Use opaque names. Page URLs, bodies, lease tokens and worker
commands stay out of the file. Reply retention, duplicate counters and
audit history start empty. Keep this file private and retire it with
the run according to your data retention policy.

On `journal_error`, stop dispatch and inspect the storage and revision.
Never resume from an old backup while newer attempts could exist.
The journal cannot confirm remote termination or coordinate failover
between hosts.

## Offline checks

```sh
python -B integrations/cluster/test_scheduler.py
python -B integrations/cluster/test_coordinator.py
python -B integrations/cluster/test_journal.py
python -B integrations/cluster/test_recovery.py
python -B integrations/cluster/test_worker.py --dashdom target/release/dashdom
python -B integrations/cluster/deploy/test_deploy.py
```

The scheduler exercises queue accounting with 500 simulated leases.
It starts no browsers. The separate [native tab probe](../../benchmarks/compat/SCALE.md)
checks simultaneous opens, snapshots and cookie isolation. The deployment checks validate the reference
configuration offline. They do not run a cluster.
