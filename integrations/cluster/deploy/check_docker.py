"""Check a prebuilt local reader image with networking disabled and no image pulls."""

import argparse
import asyncio
from hashlib import file_digest
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from integrations.cluster import coordinator, worker
from integrations.cluster.deploy import endpoints

CONFIG = HERE / "worker.example.json"
SAMPLE = dict(workspace="team", revision="run1", resources={"guide": "https://docs.example.invalid/start"})

# The public failure reply intentionally hides whether a reader was launched.
# Count subprocess launches in a separate disposable container with the same
# user, limits and mount. Pass no page data or internal diagnostics to the host.
PROBE = r"""
import hashlib, io, json, os, pathlib, sys
expected, script, *options = sys.argv[1:]
sys.path.insert(0, str(pathlib.Path(script).parent))
import worker

def require(condition):
    if not condition:
        sys.exit(1)

require((os.geteuid(), os.getegid()) == (65532, 65532))
config, native = options[1], options[3]
with open(native, "rb") as binary:
    require(hashlib.file_digest(binary, "sha256").hexdigest() == expected)
raw = sys.stdin.buffer.read(1025)
require(len(raw) <= 1024 and raw.endswith(b"\n"))
claim = json.loads(raw)
with open(config, "rb") as policy:
    require(worker.binding(**json.loads(policy.read(1048577))) == claim["binding"])
require(not os.access(config, os.W_OK))
calls = []
def observe(event, args):
    if event == "subprocess.Popen":
        calls.append(args[1])
sys.addaudithook(observe)

def reject(line):
    sink = io.BytesIO()
    require(worker.main(options, io.BytesIO(line), sink) == 0)
    require(sink.getvalue() == b'{"ok":false}\n')

reject(json.dumps(dict(claim, binding="0" * 64)).encode() + b"\n")
require(not calls)
reject(raw)
require(calls == [[native, "--https-only", "--allow-origin", "https://docs.example.invalid",
                   "mcp", "--access", "reader"]])
print("verified")
"""


async def check(image, binary):
    with binary.open("rb") as stream:
        sha = file_digest(stream, "sha256").hexdigest()
    config = json.loads(CONFIG.read_bytes(), object_pairs_hook=worker._unique)
    if config != SAMPLE:
        raise ValueError("Expected the fixed offline example")
    endpoint = endpoints.docker(CONFIG, image)
    # Ignore any selected remote Docker context. Use the local Linux socket.
    docker, *args = endpoint.command
    command = (docker, "--host=unix:///var/run/docker.sock", *args)
    claim = dict(workspace=config["workspace"], revision=config["revision"], slot="guide",
                 binding=worker.binding(**config), timeout_ms=endpoints.TIMEOUT_MS)
    request = json.dumps(claim, separators=(",", ":")).encode("ascii")
    stale = json.dumps(dict(claim, binding="0" * 64), separators=(",", ":")).encode("ascii")
    entry = endpoints.READ_ONCE
    probe = (*command[:-1], "--entrypoint=" + entry[0], image, *entry[1:6],
             "-c", PROBE, sha, *entry[6:])
    for phase, argv, payload, expected in (
        ("mismatch", command, stale, coordinator.FAILED),
        ("offline", command, request, coordinator.FAILED),
        ("probe", probe, request, b"verified"),
    ):
        reply = await coordinator._exchange(argv, payload, endpoints.TIMEOUT_MS / 1000 + 5)
        if reply != expected:
            return dict(status="failed", phase=phase)
    return dict(status="passed", image=image, executable_sha256=sha, uid=65532, network="none",
                mismatched_binding="rejected", reserved_destination="failed_closed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, help="local image ID including sha256: prefix")
    parser.add_argument("--binary", type=Path, required=True, help="locally built Linux executable")
    args = parser.parse_args()
    try:
        result = asyncio.run(check(args.image, args.binary))
    except (OSError, ValueError):
        result = dict(status="failed", phase="inputs")
    print(json.dumps(result))
    sys.exit(int(result["status"] != "passed"))
