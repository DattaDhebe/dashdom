"""Replay the original v1.0.0 CLI contract and Python and Node clients on loopback."""

import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
COMMIT = "a135112c697a57ea57decbb577737683bdc0d5ee"
CONTRACT = "scripts/check_v1_contract.py"
CLIENTS = "integrations/clients/test_clients.py"
FILES = {
    CONTRACT: "afbf33b1869cc5a281ff890e9ecb82deba8c115c2f59bb86efe2036376adce1b",
    "scripts/v1_contract.json": "449d298fcd8c9eba264bee70c875d62dfeb6db666112767010b2c17c52cf50b9",
    "integrations/clients/dashdom.py": "0d5e55444b3e00799084085607b2183a089430c6b9c81a6fbd46ff180d89d8e8",
    "integrations/clients/dashdom.mjs": "16ea6426d965e484562d671300fa4280516723430685e777ea0e6be8a65922ef",
    CLIENTS: "db1e29b41e4969f07a40d963a7b27f046b1a80868f31324cef1d6f266202e881",
    "integrations/clients/test_clients.mjs": "5082020893f15fe124d030f1b6bba0f3f9eab30d4cbb32ae2212620e3688cfe6",
}


def stage(destination, source=None):
    """Put only the six verified LF-normalized files in a fresh isolated tree."""
    for name, expected in FILES.items():
        if source is None:
            raw = subprocess.check_output(
                ["git", "--no-pager", "show", "--no-textconv", f"{COMMIT}:{name}"],
                cwd=ROOT, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="",
                         GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0"))
        else:
            path = source / name
            if not path.is_file() or path.stat().st_size > 32768:
                raise ValueError("Missing or oversized source")
            raw = path.read_bytes()
        data = raw.replace(b"\r\n", b"\n")
        if sha256(data).hexdigest() != expected:
            raise ValueError("Source digest mismatch")
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


# HTTPServer would otherwise perform a reverse lookup on the loopback IP.
# Keep this adaptation in the test process and leave both pinned files intact.
RUNNER = """
import runpy, socket, sys
socket.getfqdn = lambda host: host
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def replay(root, binary, script):
    command = [sys.executable, "-I", "-S", "-B", "-c", RUNNER, str(root / script), str(binary)]
    if script == CLIENTS:
        command += ["LiveClients.test_loopback", "-v"]
    env = dict(os.environ, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    env.pop("NODE_OPTIONS", None)
    env.pop("NODE_PATH", None)
    result = subprocess.run(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=180, check=True)
    if script == CONTRACT:
        if not result.stdout.startswith(b"Verified 22 MCP tools,"):
            raise ValueError("Incomplete contract check")
    elif b"Ran 1 test in " not in result.stderr or result.stderr.splitlines()[-1:] != [b"OK"]:
        raise ValueError("Missing or skipped client check")


def digest(binary):
    with binary.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def check(binary, source=None):
    report = dict(schema="dashdom-legacy-clients-v1", status="failed", baseline="1.0.0",
                  baseline_commit=COMMIT, phase="binary")
    try:
        binary = binary.resolve(strict=True)
        report["executable_sha256"] = digest(binary)
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            report["phase"] = "source"
            stage(root, source)
            report["phase"] = "contract"
            replay(root, binary, CONTRACT)
            report["phase"] = "clients"
            replay(root, binary, CLIENTS)
        report["phase"] = "binary"
        if digest(binary) != report["executable_sha256"]:
            raise ValueError("Executable changed")
        report.update(status="passed", phase="complete", tool_schemas=22, client_loopback_requests=11)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        report["reason"] = type(exc).__name__
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="trusted candidate executable")
    parser.add_argument("--source", type=Path, help="v1.0.0 checkout root, defaults to local Git objects")
    args = parser.parse_args()
    result = check(args.binary, args.source)
    print(json.dumps(result, indent=2))
    sys.exit(int(result["status"] != "passed"))
