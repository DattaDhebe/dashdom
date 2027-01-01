"""Prepare independent public candidates, check rehearsals and replay first attempts.

This command never launches a browser or requests a URL. Review records and
rehearsals stay outside the public results folder. Offline is the default.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import preflight_scripted as probe
import review_tasks
import roster as r

RESULTS = HERE.parents[1] / "docs/results"
PLAN = HERE / "pilot/candidates.json"
PIN = "0c286ab6c5e8574a480745adbe31297cc51b3b296e2c524380931f311f91f7fa"
HOST = "Linux x64"
DATE = "2027-01-01"
PINS = {
    "dashdom": ("DashDOM", "2.1.1", "d288ebb123374815073d494e9d25d8dc87d7cdc2bc98bc7003c9c3a4fc07a1f8"),
    "lightpanda": ("Lightpanda", "1.0.11", "8734662871929c56651670a4ce382d5a08e8aa701db5cff333fff8296a1ec120"),
    "chromium": ("Chromium", "156.0.8078.79", "b1e32173f639e0eee91aae2fef4c370c623e3a26a7c9ba68a20349657ff41933"),
}


def candidates():
    tasks = r.read(PLAN)
    r.require(len(tasks) == 10 and r.digest(tasks) == PIN, "Candidate definitions changed")
    rows = [probe.candidate(task) for task in tasks]
    sites = [row["site"] for row in rows]
    r.require(len(set(sites)) == 10 and not any(a.endswith("." + b) for a in sites for b in sites),
              "Overlapping sites")
    r.require(len({r.definition_key("scripted", row) for row in rows}) == 10, "Duplicate question")
    return rows


def schedule():
    rows = candidates()
    for engine, (_, _, sha) in PINS.items():
        for number, row in enumerate(rows, 1):
            yield dict(engine=engine, binary_sha256=sha, case=number, task_sha256=r.digest(row))


def practice():
    row = probe.candidate(r.read(HERE / "practice/quotes.json"))
    folder = RESULTS / "scripted-preflight"
    results = [probe.inspect(row, r.read(folder / file)) for file in ("first.json", "quotes.json")]
    r.require([out["ready_for_review"] for out in results] == [False, True]
              and all(out["public_corpus_credit"] == 0 for out in results), "Rehearsal changed")
    return results


def write(path, data):
    with path.open("x", encoding="utf8", newline="\n") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


def drafts(folder):
    rows = candidates()
    folder.mkdir(parents=True, exist_ok=False)
    for i, row in enumerate(rows, 1):
        task = {k: v for k, v in row.items() if k != "id"}
        draft = review_tasks.template("scripted", "css")
        draft["task"] = task
        write(folder / f"{i:02}.json", task)
        write(folder / f"{i:02}-review.json", draft)


def qualify(reviews, rehearsals):
    # A plan alone never grants permission. Require a private task-specific
    # review and a successful four-engine same-response preflight per site.
    checked = review_tasks.reviewed(reviews)["scripted"]
    r.require(len(checked) == 10, "Expected ten independent reviews")
    by_site = {row["site"]: row for row in checked}
    approved = []
    for i, row in enumerate(candidates(), 1):
        matched = by_site.get(row["site"], {}).copy()
        review = matched.pop("review_sha256", None)
        r.require(review and r.digest(matched) == r.digest(row), "Review does not bind this task")
        file = r.read(rehearsals / f"{i:02}.json")
        r.require(probe.inspect(row, file)["ready_for_review"], "Unverified script requirement")
        approved.append(dict(task_sha256=r.digest(row), review_sha256=review, rehearsal_sha256=r.digest(file)))
    return approved


def timepoint(value):
    moment = datetime.fromisoformat(value)
    r.require(moment.tzinfo == timezone.utc, "UTC time required")
    return moment


def classify(attempts, registration=None):
    scheduled = list(schedule())
    tasks = candidates()
    r.require(len(attempts) == len(scheduled), "Every first attempt or pending slot is required")
    counts = {e: Counter() for e in PINS}
    last = None
    visit = {}
    day = DATE
    if registration is not None:
        r.fields(registration, ["plan_sha256", "host_sha256", "reviews", "registered_at"])
        r.pin(registration["host_sha256"])
        r.require(registration["plan_sha256"] == PIN and len(registration["reviews"]) == 10,
                  "Unexpected registration")
        last = timepoint(registration["registered_at"])
        day = last.date().isoformat()
        for task, check in zip(tasks, registration["reviews"], strict=True):
            r.fields(check, ["task_sha256", "review_sha256", "rehearsal_sha256"])
            r.require(check["task_sha256"] == r.digest(task), "Mismatched review")
            r.pin(check["review_sha256"])
            r.pin(check["rehearsal_sha256"])
        for key in ("review_sha256", "rehearsal_sha256"):
            r.require(len({check[key] for check in registration["reviews"]}) == 10, "Repeated evidence")
    for expected, item in zip(scheduled, attempts, strict=True):
        r.require(all(item[k] == v for k, v in expected.items()), "Duplicated, reordered or different task")
        e = expected["engine"]
        if registration is None:
            r.require(item == dict(expected, status="untested", reason="review_pending"),
                      "An unregistered plan cannot claim outcomes")
            counts[e]["untested"] += 1
            continue
        r.fields(item, [*expected, "registration", "start", "finish", "observation"])
        r.require(item["registration"] == r.digest(registration), "Different registration")
        begin, end = timepoint(item["start"]), timepoint(item["finish"])
        case = expected["case"]
        r.require(last <= begin <= end and (case not in visit or
                  (begin - visit[case]).total_seconds() >= 60), "Invalid order or pacing")
        visit[case] = last = end
        outcome = r.outcome("scripted", tasks[case - 1], item["observation"])
        r.require((end - begin).total_seconds() <= 80 or outcome == "timeout", "Deadline exceeded")
        state = {"pass": "correct", "denied": "unavailable", "unavailable": "unavailable",
                 "partial": "partial"}.get(outcome, "failed")
        counts[e][state] += 1
    rows = []
    for engine, (label, version, _) in PINS.items():
        totals = {k: counts[engine][k] for k in ("correct", "partial", "failed", "unavailable", "untested")}
        rows.append(dict(engine=label, version=version, channel="release" if engine == "dashdom" else "reference",
                         platform=HOST, date=day, workload="Scripted public pilot", total=10, **totals))
    return dict(schema="scripted-pilot-v1", plan_sha256=PIN, public_corpus_credit=0,
                status="planned" if registration is None else "first_attempts", rows=rows)


def derive(folder):
    raw = (folder / "raw.jsonl").read_bytes()
    r.require(len(raw) <= r.BOUND, "Oversize evidence")
    records = [json.loads(line, object_pairs_hook=r.unique) for line in raw.splitlines()]
    registration = folder / "registration.json"
    return classify(records, r.read(registration) if registration.exists() else None)


def verify(folder):
    result = derive(folder)
    r.require(result == r.read(folder / "report.json"), "Pilot report differs from first attempts")
    return result


def plan(folder):
    rows = [dict(key, status="untested", reason="review_pending") for key in schedule()]
    folder.mkdir(parents=True, exist_ok=False)
    with (folder / "raw.jsonl").open("x", encoding="ascii", newline="\n") as f:
        for row in rows:
            print(json.dumps(row, separators=(",", ":")), file=f)
    write(folder / "report.json", derive(folder))
    return verify(folder)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--practice", action="store_true")
    mode.add_argument("--drafts", type=Path)
    mode.add_argument("--plan", type=Path)
    mode.add_argument("--check", type=Path)
    mode.add_argument("--register", type=Path, help="Create an exclusive registration file before collection")
    mode.add_argument("--summarize", type=Path, help="Score a complete registered first-attempt log")
    cli.add_argument("--reviews", type=Path)
    cli.add_argument("--rehearsals", type=Path)
    cli.add_argument("--host-record", type=Path)
    args = cli.parse_args()
    if args.drafts:
        drafts(args.drafts)
    elif args.register:
        if not (args.reviews and args.rehearsals and args.host_record):
            cli.error("--reviews, --rehearsals and --host-record are required")
        registration = dict(plan_sha256=PIN, reviews=qualify(args.reviews, args.rehearsals),
                            host_sha256=r.digest(r.read(args.host_record)), registered_at=probe.clock())
        write(args.register, registration)
        print(r.digest(registration))
    elif args.summarize:
        r.require((args.summarize / "registration.json").is_file(), "Missing registration")
        write(args.summarize / "report.json", derive(args.summarize))
        print(json.dumps(verify(args.summarize), indent=2))
    else:
        print(json.dumps(practice() if args.practice else plan(args.plan) if args.plan else verify(args.check),
                         indent=2))
