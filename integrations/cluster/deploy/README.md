# Run a static reader in a container

These optional examples connect the [coordinator](../coordinator.py) to
one [worker](../worker.py) over standard input and output. Use an existing
trusted local Docker daemon or an authenticated Kubernetes context.
Only the operator selects the transport, image, configuration and workspace.
The examples add no listener, Service, token or remote browser endpoint.

Both examples start with networking denied. The [sample configuration](worker.example.json)
uses a reserved invalid domain. Keep it for setup checks. For an authorized
read, prepare a deployment copy with the approved HTTPS resources and a
fresh revision. Give the coordinator and worker the same configuration.
Use public, non-sensitive destinations without credentials, queries or
fragments. Each claim names one slot. The worker checks the configuration
digest and starts a fresh static reader pinned to that slot's origin.

## Check the examples offline

Run from the repository root with Python 3.11 or newer.

~~~sh
python3 -B integrations/cluster/deploy/test_deploy.py -v
~~~

This checks the image inputs, command vectors, Pod settings and network
policy. It sends a claim through the real coordinator and worker parser
in memory with a simulated native read. It also tests the smoke check with
a simulated Docker client. This command requires no running daemon.

## Build the Linux worker

Use BuildKit and a matching Linux GNU build of DashDOM with reader support.
Set `PYTHON_IMAGE` to a trusted, locally available Python 3.11+ image pinned
by digest, with compatible glibc, GNU coreutils and Python at
`/usr/local/bin/python3`. Build for the same architecture as the worker.
These commands assume a populated Cargo cache, the default target directory
and PowerShell 7 for the existing license collector.

~~~sh
deploy=integrations/cluster/deploy
cargo build --locked --offline --release
triple=$(rustc -vV | sed -n 's/^host: //p')
pwsh -NoProfile -File scripts/notices.ps1 -Target "$triple" \
  -OutputPath target/release/THIRD-PARTY-NOTICES.txt
docker build --network=none --build-arg PYTHON_IMAGE="$PYTHON_IMAGE" \
  -f "$deploy/Dockerfile" -t dashdom-reader:local .
export READER_IMAGE=$(docker image inspect --format '{{.Id}}' dashdom-reader:local)
~~~

The [Dockerfile-specific ignore file](Dockerfile.dockerignore) allows
only the trusted executable, notices, license and three Python modules into
the build. The image checks the native MCP reader handshake as UID 65532.
The handshake only discovers tools. The native origin policy rejects the
reserved example hostname during startup, so the smoke check supplies
that origin only when it expects a denial. The image contains no
workspace configuration. On the coordinator host, export
`WORKER_CONFIG` with the absolute path of your JSON copy. For the Docker
bind mount, make that file readable by UID 65532. A mode 0444 file inside
a private operator directory is one option.

## Check the local Docker image with networking disabled

Run the [smoke check](check_docker.py) after building the image above.
It requires Python 3.11+, the local Linux Docker socket at
`/var/run/docker.sock` and the CLI at `/usr/bin/docker`. Use the same
local daemon for the build and check. Keep `worker.example.json` unchanged
and readable by UID 65532. No live destination or credentials are needed.

~~~sh
python3 -B integrations/cluster/deploy/check_docker.py \
  --image "$READER_IMAGE" --binary target/release/dashdom
~~~

Two disposable containers receive a single bounded claim through the
ordinary entrypoint. A mismatched configuration digest and a correctly
bound offline request must each return exactly `{"ok":false}` and exit
successfully. The checker uses the coordinator's bounded transport and
requires an exact reply, so a timeout or failed container start fails
the check.

A third container runs a diagnostic with the same limits, read-only
mount and network settings. It checks UID and GID 65532, the configuration
digest and the native executable SHA-256 against the local build.
A Python audit hook counts native launches through the worker parser.
The mismatched claim must start none. The correctly bound request must
start one reader pinned to the reserved origin. All three runs use
`--network=none` and `--pull=never`. A pass checks local deployment and
failure handling only. Successful external reads and Kubernetes policy
enforcement need separate verification.

## Choose one transport

**Docker** uses a fresh container per request. The example below runs with
`--network=none`. For approved reads, pass a dedicated network name to
`docker(..., network=...)` after enforcing DNS and destination limits with
host policy. A named Docker network alone does not restrict outbound traffic.
The endpoint disables image pulls and container logging. It sets one CPU,
256 MiB memory, 64 processes, a read-only root and no Linux capabilities.

**Kubernetes** uses an idle [Pod](pod.json) for one slot. Each claim
starts a single worker process with `kubectl exec -i` and no TTY.
Use a dedicated namespace named `dashdom-workers` with a network policy
provider. Preload the verified image under the manifest's local name on
eligible Linux nodes or replace that name with its preloaded digest.
Export `KUBE_CONTEXT` with the name of the operator's existing context.
Run the following only when deploying to that namespace.

~~~sh
kubectl --context="$KUBE_CONTEXT" apply -f "$deploy/deny-network.json"
kubectl --context="$KUBE_CONTEXT" -n dashdom-workers create configmap dashdom-team-run1 \
  --from-file=worker.json="$WORKER_CONFIG"
kubectl --context="$KUBE_CONTEXT" create -f "$deploy/pod.json"
kubectl --context="$KUBE_CONTEXT" -n dashdom-workers wait \
  --for=condition=Ready pod/dashdom-reader-a --timeout=60s
~~~

Verify that the [deny policy](deny-network.json) is effective and no
other policy grants broad egress. For a live read add a separate, reviewed
egress policy limited to your resolver and approved destination addresses
and ports. The Pod has a read-only ConfigMap mount, no service account
token and limits of one CPU, 256 MiB memory and 32 MiB ephemeral storage.
Set a Pod PID limit at the node level if required. Reserve Pod execution
rights for the trusted operator because they permit arbitrary commands in
that Pod. Do not give agents cluster or Docker access.

## Dispatch one claim

Run this Python example from the checkout root in the shell where you
exported the variables. The example expects workspace `team` and resource
slot `guide` in the worker configuration. The default Docker command
and the commented Kubernetes alternative assume Linux client paths. Supply
`executable=` to use another trusted absolute path. The host must authenticate
the actor before calling `submit`.

~~~python
import asyncio
import json
import os
from pathlib import Path

from integrations.cluster.coordinator import Coordinator
from integrations.cluster.deploy.endpoints import TIMEOUT_MS, docker, kubernetes

config = Path(os.environ["WORKER_CONFIG"])
host = json.loads(config.read_text(encoding="utf-8"))
slot = docker(config, os.environ["READER_IMAGE"])
# For the prepared Pod use the following line in place of the Docker line.
# slot = kubernetes(os.environ["KUBE_CONTEXT"])
service = Coordinator(
    revision=host["revision"], timeout_ms=TIMEOUT_MS, concurrency=1,
    workspaces={"team": {"roles": {"agent": "reader"}, "resources": host["resources"],
                         "quota": 4, "active": 1}},
    endpoints={"slot_a": slot},
)
service.submit("team", "agent", "job1", host["revision"], "guide")
print(asyncio.run(service.dispatch(max_claims=1)))
~~~

This prints counts only. With the sample configuration expect a failed
read. Successful page content is untrusted. Keep it out of logs. To add
capacity, provision another distinct Pod or disposable container slot,
register a second endpoint and raise both concurrency and the workspace
active limit. Keep one coordinator per revision.

The worker has 30 seconds after receiving the claim and EOF. The container
command sends a termination signal after 33 seconds and forces exit one
second later. The coordinator waits 35 seconds for transport and holds the
lease for 45 seconds. These budgets assume prompt dispatch. Transport loss
can leave remote work in progress. Stop further dispatch if the transport
cannot enforce those bounds. Inspect and stop any remaining worker before
reusing its slot. Never resubmit an unconfirmed claim. Drain before replacing
a Pod or its ConfigMap and start a new revision after a coordinator restart.
