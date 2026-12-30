"""Opt-in read of two DashDOM project pages using local subprocesses."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from coordinator import Coordinator, Endpoint

RESOURCES = {"install": "https://dattadhebe.github.io/dashdom/install.html",
             "agents": "https://dattadhebe.github.io/dashdom/agents.html"}


async def check(binary):
    revision = uuid4().hex
    with TemporaryDirectory() as tmp:
        config = Path(tmp, "worker.json")
        config.write_text(json.dumps(dict(workspace="team", revision=revision, resources=RESOURCES)),
                          encoding="utf-8")
        command = (sys.executable, "-I", "-B", str(HERE / "worker.py"),
                   "--binary", str(binary), "--config", str(config))
        endpoint = Endpoint("team", command)
        space = dict(resources=RESOURCES, roles={"reader": "reader", "ops": "admin", "view": "viewer"},
                     quota=3, active=2)
        c = Coordinator(revision=revision, workspaces={"team": space},
                        endpoints={"first": endpoint, "second": endpoint},
                        timeout_ms=20000, per_origin=1, audit_capacity=16)
        for slot in RESOURCES:
            c.submit("team", "reader", "job-" + slot, revision, slot)
        result = await c.dispatch()
        if result["done"] != 2:
            raise RuntimeError(f"Project read incomplete: {result}")
        for slot in RESOURCES:
            job = "job-" + slot
            data = c.get("team", "reader", job)["reply"]["results"][0]["data"]
            if (data["status"] != 200 or "DashDOM" not in data["title"] or len(data["text"]) < 50
                    or "reply" in c.get("team", "view", job)
                    or c.submit("team", "reader", job, revision, slot)["status"] != "done"):
                raise RuntimeError("Unexpected project response or access policy")
            print(slot, data["status"], len(data["text"]), "characters", "limited", data["limited"])
        if (await c.dispatch())["claimed"]:
            raise RuntimeError("Duplicate read dispatched")
        print(json.dumps(c.stats("team", "ops"), sort_keys=True))
        print(json.dumps(c.audit("team", "ops"), sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--live-project-pages", action="store_true", required=True,
                        help="Allow one static HTTPS read of each public project page")
    args = parser.parse_args()
    asyncio.run(check(args.dashdom.resolve(strict=True)))
