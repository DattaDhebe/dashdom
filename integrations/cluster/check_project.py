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


async def check(binary, restart=False):
    revision = uuid4().hex
    with TemporaryDirectory() as tmp:
        config = Path(tmp, "worker.json")
        command = (sys.executable, "-I", "-B", str(HERE / "worker.py"),
                   "--binary", str(binary), "--config", str(config))
        endpoint = Endpoint("team", command)
        space = dict(resources=RESOURCES, roles={"reader": "reader", "ops": "admin", "view": "viewer"},
                     quota=3, active=2)
        journal = Path(tmp, "queue.sqlite").absolute() if restart else None

        def start(current, previous=None):
            spec = dict(workspace="team", revision=current, resources=RESOURCES)
            config.write_text(json.dumps(spec), encoding="utf-8")
            return Coordinator(revision=current, workspaces={"team": space},
                               endpoints={"first": endpoint, "second": endpoint},
                               timeout_ms=20000, per_origin=1, audit_capacity=16,
                               journal=journal, recover_after_stop=previous)

        c = start(revision)
        for slot in RESOURCES:
            c.submit("team", "reader", "job-" + slot, revision, slot)
        for index, slot in enumerate(RESOURCES):
            if restart and index:
                del c
                previous, revision = revision, uuid4().hex
                c = start(revision, previous)
                done = c.submit("team", "reader", "job-install", revision, "install")
                if (done["status"] != "done" or "reply" in c.get("team", "reader", "job-install")
                        or c.get("team", "reader", "job-agents")["status"] != "pending"):
                    raise RuntimeError("Incorrect recovery state")
                print("Recovered one pending job. The completed reply was discarded.")
            if restart or not index:
                expected = 1 if restart else len(RESOURCES)
                result = await c.dispatch(max_claims=expected)
                if result["done"] != expected or result["claimed"] != expected:
                    raise RuntimeError(f"Project read incomplete: {result}")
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
    parser.add_argument("--restart", action="store_true", help="Reopen a local journal between reads")
    parser.add_argument("--live-project-pages", action="store_true", required=True,
                        help="Allow one static HTTPS read of each public project page")
    args = parser.parse_args()
    asyncio.run(check(args.dashdom.resolve(strict=True), args.restart))
