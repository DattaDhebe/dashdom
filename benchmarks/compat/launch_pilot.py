"""Prepare independent public candidates, check rehearsals and replay first attempts.

This command never launches a browser or requests a URL. Review records and
rehearsals stay outside the public results folder. Offline is the default.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from math import ceil
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect
import preflight_scripted as probe
import protocol_smoke as smoke
import review_tasks
import roster as r

RESULTS = HERE.parents[1] / "docs/results"
PLAN = HERE / "pilot/candidates-v2.json"
PIN = "6e023a10ada48ecb3e3efdf14dad5b6ddca51742448233a4275bfd57f426673e"
ORIGINAL = "0c286ab6c5e8574a480745adbe31297cc51b3b296e2c524380931f311f91f7fa"
HOST = "Linux x64"
DATE = "2027-01-01"
SAMPLE_MS = 5
QUIET_MS = 300
# The task begins after initialization. Only the scripted phase earns a
# cold measurement. Keep handshake traffic outside the task byte count.
COMMANDS = {
    "dashdom": [["dashdom_navigate", "dashdom_extract"]] * 2,
    "lightpanda": [["goto", "evaluate"]] * 2,
    "chromium": [["Runtime.evaluate"], ["Page.navigate", "Runtime.evaluate"]],
}
PINS = {
    "dashdom": ("DashDOM", "2.1.1", "d288ebb123374815073d494e9d25d8dc87d7cdc2bc98bc7003c9c3a4fc07a1f8"),
    "lightpanda": ("Lightpanda", "1.0.11", "8734662871929c56651670a4ce382d5a08e8aa701db5cff333fff8296a1ec120"),
    "chromium": ("Chromium", "156.0.8078.79", "b1e32173f639e0eee91aae2fef4c370c623e3a26a7c9ba68a20349657ff41933"),
}


def candidates(archived=False):
    tasks = r.read(PLAN.with_name("candidates.json") if archived else PLAN)
    r.require(len(tasks) == 10 and r.digest(tasks) == (ORIGINAL if archived else PIN),
              "Candidate definitions changed")
    rows = [probe.candidate(task) for task in tasks]
    sites = [row["site"] for row in rows]
    r.require(len(set(sites)) == 10 and not any(a.endswith("." + b) for a in sites for b in sites),
              "Overlapping sites")
    r.require(len({r.definition_key("scripted", row) for row in rows}) == 10, "Duplicate question")
    return rows


def schedule(archived=False):
    rows = candidates(archived)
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
    engines = r.read(RESULTS / "launch/protocol-three/report.json")["schedule"]["engines"]
    write(folder / "host.json", dict(os=None, cpu=None, logical_cpus=None, host=None, runtime=None,
                                    engines=engines, concurrency=1, deadline_s=80, sample_ms=SAMPLE_MS,
                                    startup="fresh", quiet_ms=QUIET_MS))
    for i, row in enumerate(rows, 1):
        task = {k: v for k, v in row.items() if k != "id"}
        draft = review_tasks.template("scripted", "id" if "target_id" in task else "css")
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
        # Review notes store the task fields. Preflight also derives id from
        # the validated URL, so compare both definitions in preflight form.
        r.require(review and r.digest(probe.candidate(matched)) == r.digest(row),
                  "Review does not bind this task")
        file = r.read(rehearsals / f"{i:02}.json")
        r.require(probe.inspect(row, file)["ready_for_review"], "Unverified script requirement")
        approved.append(dict(task_sha256=r.digest(row), review_sha256=review, rehearsal_sha256=r.digest(file),
                             rehearsal_finished=file["attempts"][-1]["finished"]))
    return approved


def timepoint(value):
    moment = datetime.fromisoformat(value)
    r.require(moment.tzinfo == timezone.utc, "UTC time required")
    return moment


def host_digest(host):
    # Bind the machine and worker policy before any public attempts. Retain
    # hardware details locally, and compare with the release pins on replay.
    r.fields(host, ["os", "cpu", "logical_cpus", "host", "runtime", "engines", "concurrency",
                    "deadline_s", "sample_ms", "startup", "quiet_ms"])
    for key in ("os", "cpu", "host", "runtime"):
        r.string(host[key])
    r.require(host["os"].startswith("Linux-") and "x86_64" in host["os"]
              and smoke.integer(host["logical_cpus"], 1) and host["startup"] == "fresh",
              "Expected a Linux x64 host with fresh workers")
    for key, value in (("concurrency", 1), ("deadline_s", 80), ("sample_ms", SAMPLE_MS), ("quiet_ms", QUIET_MS)):
        r.require(r.number(host[key], value) == value, "Mixed pilot policy")
    expected = r.read(RESULTS / "launch/protocol-three/report.json")["schedule"]["engines"]
    r.require(host["engines"] == expected and set(expected) == set(PINS)
              and all(expected[e]["sha256"] == pin for e, (_, _, pin) in PINS.items()),
              "Different engine, protocol or version")
    return r.digest(host)


def request_gap(kind, rules, path, previous_finish_ns, request_start_ns):
    """Reduce a collector's local timestamps and robots rules to an anonymous entry."""
    r.require(kind in ("document", "script", "fetch", "xhr")
              and smoke.integer(previous_finish_ns) and smoke.integer(request_start_ns)
              and previous_finish_ns <= request_start_ns, "Unexpected resource or request order")
    return dict(kind=kind, minimum_ns=ceil(collect.robots_delay(rules, path) * 1e9),
                waited_ns=request_start_ns - previous_finish_ns)


def check_gaps(gaps, count, attempt_ns):
    # The first gap starts when robots.txt completes. Each following gap
    # starts after the preceding response. No URL or robots text is exported.
    if gaps is None:
        return None, "missing_pacing"
    r.require(type(gaps) is list and len(gaps) <= 9, "Invalid request gaps")
    policy = []
    total = 0
    short = False
    for index, gap in enumerate(gaps):
        r.fields(gap, ["kind", "minimum_ns", "waited_ns"])
        kind, minimum, waited = gap["kind"], gap["minimum_ns"], gap["waited_ns"]
        r.require(kind in (("script", "fetch", "xhr") if index else ("document",))
                  and smoke.integer(minimum, 2_000_000_000) and minimum <= 30_000_000_000
                  and smoke.integer(waited), "Invalid request policy")
        policy.append([kind, minimum])
        short |= waited < minimum
        total += waited
    if len(gaps) != count:
        return None, "missing_pacing"
    if short or total > attempt_ns + 1000:
        return None, "request_pacing"
    return policy, None


def input_identity(item, outcome, *, attempt_ns=None):
    # A static-control match flag is insufficient unless both modes saw
    # the same document. Recompute the fingerprint from ordered body hashes.
    trace = item["inputs"]
    if trace is None:
        return None, "missing_inputs" if outcome == "pass" else outcome
    public = attempt_ns is not None
    r.fields(trace, ["static_sha256", "responses"] + (["gaps"] if public else []))
    r.pin(trace["static_sha256"])
    bodies = trace["responses"]
    r.require(isinstance(bodies, list) and 1 <= len(bodies) <= 9, "Invalid response trace")
    for body in bodies:
        r.pin(body)
    if outcome == "pass":
        if trace["static_sha256"] != bodies[0]:
            outcome = "changed_control"
        elif len(bodies) != 1 + item["observation"]["subrequests"]:
            outcome = "incomplete_inputs"
    if public:
        # The worker's final quiet window cannot overlap an earlier request.
        quiet = item["metrics"]["quiet_ns"] if item["metrics"] is not None else 0
        policy, issue = check_gaps(trace["gaps"], len(bodies), attempt_ns - quiet)
        if issue:
            return None, issue if outcome == "pass" else outcome
        # Actual waits naturally vary. Only the limits and order must match.
        return r.digest([bodies, policy]), outcome
    return r.digest(bodies), outcome


def metrics(item, duration):
    # A failed or incomplete measurement cannot earn a timing.
    sample = item["metrics"]
    if sample is None:
        return False
    r.fields(sample, ["wall_ns", "startup_ns", "quiet_ns", "handshake_bytes", "calls",
                      "peak_tree_rss_bytes", "memory_samples", "response_bytes", "mcp_calls", "clean"])
    r.require(all(smoke.integer(sample[k]) for k in
                  ("peak_tree_rss_bytes", "memory_samples", "response_bytes"))
              and type(sample["clean"]) is bool and smoke.integer(sample["wall_ns"], 1)
              and sample["wall_ns"] <= round(duration * 1e9) + 1000,
              "Invalid counters or wall time outside attempt")
    r.require(all(smoke.integer(sample[k]) for k in ("startup_ns", "quiet_ns", "handshake_bytes"))
              and sample["startup_ns"] + sample["quiet_ns"] <= sample["wall_ns"],
              "Quiet interval overlaps startup or falls outside the read")
    # The sampler can read immediately, then waits a full interval between reads.
    r.require(sample["memory_samples"] <= 1 + sample["wall_ns"] // (SAMPLE_MS * 1_000_000),
              "Too many memory samples for measured wall time")
    calls = sample["mcp_calls"]
    engine = item["engine"]
    names = sample["calls"]
    r.require(type(names) is list and len(names) <= 2
              and all(name in COMMANDS[engine][1] for name in names), "Unexpected task commands")
    r.require(calls is None if engine == "chromium" else smoke.integer(calls) and calls == len(names),
              "Wrong protocol counters")
    return bool(sample["clean"] and sample["memory_samples"] and sample["peak_tree_rss_bytes"]
                and sample["response_bytes"] and calls != 0 and sample["wall_ns"] <= 80 * 10**9)


def scripted_issue(engine, sample):
    # An observation's settled flag alone does not establish the quiet window.
    # Preserve incomplete first attempts even when a worker obtained an answer.
    if sample is None:
        return "missing_worker_evidence"
    if not sample["startup_ns"] or not sample["handshake_bytes"] or sample["calls"] != COMMANDS[engine][1]:
        return "incomplete_worker"
    if sample["quiet_ns"] < QUIET_MS * 1_000_000:
        return "unsettled"
    return None


def waits_fit_read(gaps, sample, attempt_ns):
    """Check the serial broker's waits against the scripted worker clock."""
    # The document is cached before either worker starts. UTC attempt
    # timestamps have microsecond precision. Worker counters use nanoseconds.
    if gaps[0]["waited_ns"] + sample["wall_ns"] > attempt_ns + 1000:
        return False
    if len(gaps) == 1:
        return True
    # Only the first subrequest gap spans the static control and startup.
    # Its mandatory sleep begins after initialization. All later gaps are
    # between two scripted requests and must fit in full before quiet.
    first = gaps[1]
    if first["waited_ns"] < sample["startup_ns"] + first["minimum_ns"]:
        return False
    active = sample["wall_ns"] - sample["startup_ns"] - sample["quiet_ns"]
    return first["minimum_ns"] + sum(g["waited_ns"] for g in gaps[2:]) <= active


def check_attempt(task, item, duration):
    """Score one worker reply. Registration and schedule checks remain separate."""
    outcome = r.outcome("scripted", task, item["observation"])
    r.require(duration <= 80 or outcome == "timeout", "Deadline exceeded")
    complete = metrics(item, duration)
    attempt_ns = round(duration * 1e9)
    fingerprint, outcome = input_identity(item, outcome, attempt_ns=attempt_ns)
    if outcome == "pass":
        outcome = scripted_issue(item["engine"], item["metrics"]) or outcome
    if outcome == "pass" and not waits_fit_read(item["inputs"]["gaps"], item["metrics"], attempt_ns):
        outcome = "request_pacing"
    return outcome, fingerprint, complete


def classify(attempts, registration=None, *, archived=False):
    return _inspect(attempts, registration, archived=archived, prefix=False)


def validate_prefix(attempts, registration):
    """Validate a journal before dispatch, without scoring partial data."""
    r.require(registration is not None, "Missing registration")
    _inspect(attempts, registration, archived=False, prefix=True)


def _inspect(attempts, registration, *, archived, prefix):
    r.require(not archived or registration is None, "The superseded plan cannot be scored")
    scheduled = list(schedule(archived))
    tasks = candidates(archived)
    if prefix:
        scheduled = scheduled[:len(attempts)]
    r.require(len(attempts) == len(scheduled), "Every first attempt or pending slot is required")
    counts = {e: Counter() for e in PINS}
    last = None
    visit = {}
    first_dates = {}
    measured = {e: [] for e in PINS}
    inputs = {}
    misses = []
    withheld = set()
    if registration is not None:
        r.fields(registration, ["plan_sha256", "host_sha256", "reviews", "registered_at"])
        r.pin(registration["host_sha256"])
        r.require(registration["plan_sha256"] == PIN and len(registration["reviews"]) == 10,
                  "Unexpected registration")
        last = timepoint(registration["registered_at"])
        now = datetime.now(timezone.utc)
        r.require(last <= now, "Registration is in the future")
        for case, (task, check) in enumerate(zip(tasks, registration["reviews"], strict=True), 1):
            r.fields(check, ["task_sha256", "review_sha256", "rehearsal_sha256", "rehearsal_finished"])
            r.require(check["task_sha256"] == r.digest(task), "Mismatched review")
            r.pin(check["review_sha256"])
            r.pin(check["rehearsal_sha256"])
            # Preflight also visited this origin. Remember its last completion
            # when checking the first dispatch and each subsequent replay.
            visit[case] = timepoint(check["rehearsal_finished"])
            r.require(visit[case] <= last, "Rehearsal finished after registration")
        # Each file has a distinct schema or task. A task or host cannot
        # stand in for a review, or a review for a separate rehearsal.
        digests = [registration["plan_sha256"], registration["host_sha256"]]
        for check in registration["reviews"]:
            digests.extend(check[k] for k in ("task_sha256", "review_sha256", "rehearsal_sha256"))
        r.require(len(set(digests)) == len(digests), "Repeated evidence")
    for expected, item in zip(scheduled, attempts, strict=True):
        r.require(isinstance(item, dict) and type(item.get("case")) is int
                  and all(item.get(k) == v for k, v in expected.items()),
                  "Duplicated, reordered or different task")
        e = expected["engine"]
        if registration is None:
            r.require(item == dict(expected, status="untested", reason="review_pending"),
                      "An unregistered plan cannot claim outcomes")
            counts[e]["untested"] += 1
            continue
        r.fields(item, [*expected, "registration", "start", "finish", "observation", "inputs", "metrics"])
        r.require(item["registration"] == r.digest(registration), "Different registration")
        begin, end = timepoint(item["start"]), timepoint(item["finish"])
        r.require(end <= now, "Attempt is in the future")
        case = expected["case"]
        r.require(last <= begin <= end and (begin - visit[case]).total_seconds() >= probe.REVISIT_SECONDS,
                  "Invalid order or pacing")
        visit[case] = last = end
        first_dates.setdefault(e, begin.date().isoformat())
        outcome, fingerprint, complete = check_attempt(tasks[case - 1], item, (end - begin).total_seconds())
        if fingerprint and inputs.setdefault(case, fingerprint) != fingerprint:
            withheld.add("different_inputs")
        state = {"pass": "correct", "denied": "unavailable", "unavailable": "unavailable",
                 "partial": "partial"}.get(outcome, "failed")
        counts[e][state] += 1
        if outcome != "pass":
            misses.append(dict(engine=e, case=case, reason=outcome))
            withheld.add("incorrect_or_unavailable")
        if not complete:
            withheld.add("incomplete_measurements")
        else:
            measured[e].append(item["metrics"])
    if prefix:
        return
    rows = []
    for engine, (label, version, _) in PINS.items():
        totals = {k: counts[engine][k] for k in ("correct", "partial", "failed", "unavailable", "untested")}
        rows.append(dict(engine=label, version=version, channel="release" if engine == "dashdom" else "reference",
                         platform=HOST, date=first_dates.get(engine, DATE), workload="Scripted public pilot",
                         total=10, **totals))
    report = dict(schema="scripted-pilot-v1", plan_sha256=ORIGINAL if archived else PIN, public_corpus_credit=0,
                  status="planned" if registration is None else "first_attempts", rows=rows)
    if registration is not None:
        report.update(misses=misses, timing_withheld=sorted(withheld))
        if not withheld:
            report["cold"] = {
                e: dict(smoke.timing(group, e),
                        peak_tree_rss_bytes=max(x["peak_tree_rss_bytes"] for x in group))
                for e, group in measured.items()
            }
    return report


def derive(folder):
    with (folder / "raw.jsonl").open("rb") as stream:
        raw = stream.read(r.BOUND + 1)
    r.require(len(raw) <= r.BOUND, "Oversize evidence")
    records = [json.loads(line, object_pairs_hook=r.unique) for line in raw.splitlines()]
    registration = folder / "registration.json"
    if not registration.exists():
        # The first plan was retired before registration. Only its exact
        # unscored schedule may replay. Never mix slots from two plans.
        archived = records == [dict(key, status="untested", reason="review_pending")
                               for key in schedule(archived=True)]
        return classify(records, archived=archived)
    marker = r.read(registration)
    r.require(host_digest(r.read(folder / "host.json")) == marker["host_sha256"], "Host record changed")
    return classify(records, marker)


def verify(folder):
    result = derive(folder)
    r.require(r.digest(result) == r.digest(r.read(folder / "report.json")),
              "Pilot report differs from first attempts")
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
        if args.host_record.resolve() != (args.register.parent / "host.json").resolve():
            cli.error("Keep host.json with the new registration for independent replay")
        registration = dict(plan_sha256=PIN, reviews=qualify(args.reviews, args.rehearsals),
                            host_sha256=host_digest(r.read(args.host_record)), registered_at=probe.clock())
        validate_prefix([], registration)
        write(args.register, registration)
        print(r.digest(registration))
    elif args.summarize:
        r.require((args.summarize / "registration.json").is_file(), "Missing registration")
        write(args.summarize / "report.json", derive(args.summarize))
        print(json.dumps(verify(args.summarize), indent=2))
    else:
        print(json.dumps(practice() if args.practice else plan(args.plan) if args.plan else verify(args.check),
                         indent=2))
