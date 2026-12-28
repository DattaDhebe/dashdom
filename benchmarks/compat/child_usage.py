"""Measure one MCP worker in a fresh Unix process, without any other children."""
import json
from pathlib import Path
import resource
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcp_client import Worker


def main():
    if sys.platform not in ("darwin", "linux"):
        raise SystemExit("Child usage requires macOS or Linux")
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    if before.ru_maxrss or before.ru_utime or before.ru_stime:
        raise SystemExit("Measurement process has already run a child")
    worker = Worker("dashdom", Path(sys.argv[1]).resolve(strict=True), subprocess.DEVNULL)
    try:
        info = worker.handshake()
    finally:
        clean = worker.close()
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    if not clean or usage.ru_maxrss <= 0 or "dashdom_navigate" not in info["tools"]:
        raise SystemExit("No valid child measurement")
    print(json.dumps({
        "scope": "one process, MCP initialization, discovery and clean shutdown",
        "os": sys.platform,
        "cpu_user_s": usage.ru_utime,
        "cpu_system_s": usage.ru_stime,
        "peak_resident_bytes": usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    }, indent=2))


if __name__ == "__main__":
    main()
