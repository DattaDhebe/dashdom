"""Example operator-owned transports. Import from the checkout root. No automatic dispatch."""
from pathlib import Path
import re

from ..coordinator import Endpoint

TIMEOUT_MS = 30000
READ_ONCE = ("/usr/bin/timeout", "--kill-after=1s", "33s", "/usr/local/bin/python3", "-I", "-B",
             "/opt/dashdom/cluster/worker.py", "--config", "/etc/dashdom/worker.json",
             "--binary", "/usr/local/bin/dashdom")


def docker(config, image_id, *, network="none", executable="/usr/bin/docker"):
    """Run one disposable container on the operator's local Linux Docker daemon."""
    path = Path(config).resolve(strict=True)
    if (not path.is_file() or "," in str(path) or not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id)
            or not re.fullmatch(r"[a-z][a-z0-9_-]{0,62}", network) or network in ("host", "bridge", "default")):
        raise ValueError("Expected a worker file, local image ID and dedicated network")
    return Endpoint("team", (
        executable, "run", "--rm", "--init", "-i", "--pull=never", "--log-driver=none",
        "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges=true",
        "--pids-limit=64", "--cpus=1", "--memory=256m", "--memory-swap=256m",
        "--network=" + network, f"--mount=type=bind,src={path},dst=/etc/dashdom/worker.json,readonly",
        image_id,
    ))


def kubernetes(context, *, pod="dashdom-reader-a", executable="/usr/bin/kubectl"):
    """Use an authenticated operator context and one already-running, named worker slot."""
    if not context or context.startswith("-") or not re.fullmatch("dashdom-reader-[a-z0-9]{1,16}", pod):
        raise ValueError("Expected an explicit context and named reader pod")
    return Endpoint("team", (
        executable, "--context=" + context, "--namespace=dashdom-workers", "exec", "-i",
        "pod/" + pod, "-c", "reader", "--", *READ_ONCE,
    ))
