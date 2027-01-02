"""Check contributor links, issue fields and the train article's two release comparisons."""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_home as home
from check_home import DOCS, VALUES, mcp_reads, require

ROOT = DOCS.parent
BEFORE, AFTER = "2.1.0", "2.1.1"
FORM = ROOT / ".github/ISSUE_TEMPLATE/reproduction.yml"
REPLAY = DOCS / "results/launch/train/preview-regression.json"


def check_links():
    for path in (ROOT / "CONTRIBUTING.md", DOCS / "TRAIN_RESULT.md",
                 DOCS / "WINDOWS_TRAIN.md", DOCS / "STARTER_ISSUES.md"):
        for href in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
            if not href.startswith("https://"):
                destination = (path.parent / href.split("#")[0]).resolve()
                require(destination.is_relative_to(ROOT) and destination.exists(), f"bad link {href}")


def check_form():
    import yaml

    form = yaml.safe_load(FORM.read_bytes())
    require(form["name"] and form["description"] and form["title"], "missing issue form metadata")
    warning, *fields = form["body"]
    require(warning["type"] == "markdown" and "/SECURITY.md" in warning["attributes"]["value"],
            "missing reporting policy")
    expected = {"version": "input", "platform": "input", "command": "textarea",
                "expected": "textarea", "observed": "textarea", "fixture": "textarea"}
    require(len(fields) == len(expected) and {item["id"]: item["type"] for item in fields} == expected,
            "missing, duplicate or misconfigured fields")
    require(all(item["validations"]["required"] is True and item["attributes"]["label"] for item in fields)
            and len({item["attributes"]["label"] for item in fields}) == len(fields),
            "every field needs a unique label and a required response")
    print("Issue form parsed and six required fields verified")


def digest(version):
    release = json.loads((DOCS / f"results/v{version}/packages.json").read_bytes())
    require(release["version"] == version, "release record mismatch")
    return release["executables"]["win32-x64"]


def check_history():
    cases, schedule = mcp_reads.plan()
    before = json.loads((mcp_reads.RESULTS / "cases.json").read_bytes())["paired_run"]
    after = json.loads((mcp_reads.RESULTS / f"v{AFTER}.json").read_bytes())
    require(before["dashdom_version"] == BEFORE and before["dashdom_sha256"] == digest(BEFORE)
            and after["version"] == AFTER and after["sha256"] == digest(AFTER) and after["closed"]
            and after["definitions_sha256"] == mcp_reads.source_digest("cases.json")
            and after["schedule_sha256"] == mcp_reads.source_digest("observations.csv"),
            "unverified live results")
    task = cases["routes"]
    require((task["url"], task["selector"], task["expected_text"]) == (home.URL, "#result", VALUES["on"]),
            "train answers changed")
    with (mcp_reads.RESULTS / "observations.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for key, old, new in zip(schedule, rows, after["observations"], strict=True):
        require(key == (new["case"], new["mode"], new["repetition"])
                and key == (old["case"], old["mode"], int(old["repetition"])), "read schedule changed")
        if key[0] == "routes":
            expected = "mismatch" if key[1] == "md" else "pass"
            require(old["v210_result"] == expected and new["result"] == "pass", "train read changed")
    require(sum(old["v210_result"] == "pass" for old in rows) == 52
            and all(row["result"] == "pass" for row in after["observations"]), "overall counts changed")
    print("Pinned train reads verified: v2.1.0 4/8, v2.1.1 8/8")


def measure(before, after):
    require(sys.platform == "win32", "the pinned pair uses native Windows x64 packages")
    versions = {}
    with home.serve(home.routes.Fixture) as (server, origin):
        for version, binary in ((BEFORE, before), (AFTER, after)):
            require(sha256(binary.read_bytes()).hexdigest() == digest(version), f"wrong v{version} executable")
            runs = {}
            for mode in VALUES:
                row = {name: home.read(binary.resolve(), mode, name, origin) for name in home.CHECKS}
                require(row["mcp"]["markdown"] == row["markdown"], "CLI and MCP preview differed")
                requests = [home.PATH, "/routes.js"] if mode == "on" else [home.PATH]
                require(server.requests == requests * 3, "unexpected requests")
                server.requests.clear()
                runs[mode] = dict(extract=row["extract"], mcp=row["mcp"])
            versions[version] = dict(executable_sha256=digest(version), runs=runs)
    return versions


def check_replay(versions):
    require(set(versions) == {BEFORE, AFTER}, "both release samples required")
    for version, result in versions.items():
        require(result["executable_sha256"] == digest(version) and result["runs"].keys() == VALUES.keys(),
                "unexpected identity or missing run")
        for mode, row in result["runs"].items():
            mcp = row["mcp"]
            require(mcp["version"] == version and mcp["texts"] == [VALUES[mode]]
                    and row["extract"] == [{"text": VALUES[mode], "tag": "output"}],
                    "wrong DOM answer")
            if version == AFTER:
                home.verify(mode, dict(row, markdown=mcp["markdown"]))
            else:
                require("First matching departure" in mcp["markdown"] and "## Controls" in mcp["markdown"]
                        and all(text not in mcp["markdown"] for text in VALUES.values()),
                        "expected v2.1.0 to omit the output")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--form", action="store_true", help="parse the GitHub issue form with PyYAML")
    parser.add_argument("--before", type=Path, help="Windows x64 v2.1.0 executable")
    parser.add_argument("--after", type=Path, help="Windows x64 v2.1.1 executable")
    parser.add_argument("--save", type=Path, help="preserve a new local replay in a fresh file")
    args = parser.parse_args()
    if bool(args.before) != bool(args.after) or (args.save and not args.before):
        parser.error("supply both --before and --after for an offline rerun")
    check_history()
    if args.form:
        check_form()
    inputs = dict(path=home.PATH, fixture_sha256_lf=home.identity()["fixture_sha256_lf"],
                  protocol=mcp_reads.PROTOCOL, selector="#result", target="win32-x64")
    if args.before:
        runs = measure(args.before, args.after)
        check_replay(runs)
        print("Both Windows releases reproduced the recorded DOM and Markdown behavior on loopback")
        if args.save:
            report = dict(inputs=inputs, captured_at=mcp_reads.now(), host=platform.platform(), versions=runs)
            with args.save.open("x", encoding="utf-8", newline="\n") as stream:
                json.dump(report, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
            return
    archived = json.loads(REPLAY.read_bytes())
    require(archived["inputs"] == inputs, "replay inputs changed")
    check_replay(archived["versions"])
    if args.before:
        require(runs == archived["versions"], "output drift between local replays")
    check_links()
    print("Archived offline comparison and local contributor links verified")


if __name__ == "__main__":
    main()
