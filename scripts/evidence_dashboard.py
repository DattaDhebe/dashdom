"""Render the three evidence tables from local, versioned reports. Python 3.11+."""

import argparse
from collections import Counter
import csv
from datetime import date, datetime, timedelta
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DOCS = ROOT / "docs"
DATA = DOCS / "results"
OUTPUT = DATA / "launch/dashboard.json"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "integrations/cdp"))
sys.path.insert(0, str(ROOT / "benchmarks"))
from compat.protocol_smoke import unique_fields

GITHUB = "https://github.com/DattaDhebe/dashdom/"
COUNTS = ("correct", "partial", "failed", "unavailable", "untested")
DATE_BASES = {
    "start_utc": "Run start (UTC)",
    "archive_utc": "Archive date (UTC)",
    "study": "Study date",
    "study_ist": "Study date (UTC+05:30)",
    "plan": "Plan date",
}
WINDOWS = "Windows x64"
DEV_DATE = "2027-01-01"  # See results/launch/{compact,playwright}/README.md.
DEV = "3905adc43967d91170205f461a787dcdf7bf54dc068f27a7a11406df77ad4fbd"
PROMISE = "c769cb05a6c62193e19e6cacb04cb52656ea7a8d2c074d9610d1bb61f1716c6a"
CALLBACKS = "12c02607142412e63c27d27bd00bca6924da068cba25858a94b0576e66ff2804"
WINDOW_IDS = "4df953a7b058b08ab58bceb1006484030af6bc05bcec048dd2a054db3f253897"
IMPORTS = "e843421f86c03cabc8675fe36c70303b247169ab6b81eaf2fb3af6cf19bb14c6"
RECHECKS = (
    ("imports", "8d0d28e", DEV_DATE, IMPORTS, "study"),
    ("callbacks", "642782c", "2027-01-02", CALLBACKS, "study_ist"),
    ("window-ids", "6f7a1ef", "2027-01-02", WINDOW_IDS, "study_ist"),
    ("background-reads", "a24e164", "2027-01-02",
     "caa48bef4c5a19642a4c90036f57ec7fdc4aa4ed94ac5a48a22412ae402fdcaa", "study_ist"),
)
START = "b5a7aed7d394b1870bae9d2a94f2529af33d7a137e322796d0b56a1916ba906b"
CHROME = "4b1329067f1aff5e187ddee67383f26281951f6435569cd5129659b7b429d521"
PAGES = {"compatibility": "Public reads", "playwright": "Playwright", "history": "All studies"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(name):
    return json.loads((DATA / name).read_bytes(), object_pairs_hook=unique_fields)


def start_day(stamp):
    started = datetime.fromisoformat(stamp)
    require(started.utcoffset() == timedelta(0), "Expected a UTC run start")
    return started.date().isoformat()


def record(study, workload, version, channel, day, platform, total, correct, failed, raw, reproduce,
           *, date_basis, partial=0, unavailable=0, untested=0, engine="DashDOM", series=None, note="", binary=None):
    counts = (correct, partial, failed, unavailable, untested)
    require(all(type(value) is int and value >= 0 for value in (*counts, total))
            and total > 0 and sum(counts) == total, f"{workload}: incorrect denominator")
    require(channel in ("release", "development", "reference") and date.fromisoformat(day).isoformat() == day
            and all(isinstance(v, str) and v.strip() for v in (workload, engine, version, platform)),
            f"{workload}: incomplete build information")
    require((DATA / raw).is_file(), f"missing download {raw}")
    require(date_basis in DATE_BASES, f"{workload}: unknown date source")
    return dict(study=study, workload=workload, engine=engine, version=version, channel=channel,
                date=day, date_basis=date_basis, platform=platform, total=total, **dict(zip(COUNTS, counts)), series=series,
                raw="results/" + raw, reproduce=reproduce, note=note, binary_sha256=binary)


def web_rows():
    import check_read_dashboard as reads

    unavailable = {"access_error", "access_request", "cross_origin_redirect", "http_status", "request_failed"}
    failures = {"javascript", "lost_match", "text_mismatch", "timeout", "document"}
    for name, config in reads.RUNS.items():
        raw = f"web-reads/{name}.json"
        report = reads.validate(DATA / raw, config.policy)
        outcomes = Counter(row["result"] for row in report["cases"])
        require(outcomes.keys() <= unavailable | failures | {"matched", "partial_match"}, "unknown site outcome")
        policy = "strict" if config.policy == "strict" else "wider recovery" if config.wider else "recovery"
        yield record("compatibility", "100 public sites", config.version.replace("dashdom ", "v") + " · "
                     + config.commit[:7], "development", start_day(report["started"]), "Linux x64",
                     report["summary"]["planned"], outcomes["matched"], sum(outcomes[k] for k in failures),
                     raw, GITHUB + "tree/main/benchmarks/compat#public-reads-with-javascript",
                     partial=outcomes["partial_match"], unavailable=sum(outcomes[k] for k in unavailable),
                     date_basis="start_utc", series=policy, note=policy.capitalize(), binary=report["binary_sha256"])


def mcp_rows():
    from check_contributing import check_history

    check_history()
    source = "mcp-reads/observations.csv"
    with (DATA / source).open(encoding="utf-8", newline="") as stream:
        old = list(csv.DictReader(stream))
    release = read("mcp-reads/v2.1.1.json")
    previous = read("mcp-reads/cases.json")["paired_run"]
    for version, stamp, digest, raw, states in (
        ("2.1.0", previous["start"], previous["dashdom_sha256"], source, [r["v210_result"] for r in old]),
        ("2.1.1", release["start"], release["sha256"], "mcp-reads/v2.1.1.json",
         [r["result"] for r in release["observations"]]),
    ):
        yield record("compatibility", "Eight URLs via MCP", "v" + version, "release", start_day(stamp), WINDOWS,
                     len(states), states.count("pass"), sum(state != "pass" for state in states), raw,
                     GITHUB + "tree/main/benchmarks/compat#public-mcp-read-checks",
                     date_basis="start_utc", series="original answers", note="Two modes × four rounds", binary=digest)


def playwright_rows():
    from matrix.results import load_report
    from test_shadow import replay

    replay()
    method = GITHUB + "tree/main/docs/results/launch/playwright#reproduce"
    release = "v2.1.1"
    native = read(release + "/packages.json")["executables"]["win32-x64"]
    # The locked matrix and the additional fixture have different operation lists.
    for case, file, version, channel, day, digest, basis in [
        ("locked", f"release-windows/{release}/playwright.json", release, "release", "2026-12-31", native, "archive_utc"),
        ("locked", "mixed-tabs/playwright.json", "86a9d63", "development", DEV_DATE, START, "archive_utc"),
        ("locked", "launch/playwright/playwright.json", "75edc50", "development", DEV_DATE, DEV, "study"),
        ("locked", "launch/verification/matrix.json", "1527729", "development", DEV_DATE, PROMISE, "study"),
        *(("locked", f"launch/{folder}/matrix.json", commit, "development", day, digest, basis)
          for folder, commit, day, digest, basis in RECHECKS),
        ("locked", "playwright/chromium.json", "159.0.8154.112", "reference", "2026-12-29", CHROME, "archive_utc"),
        ("roots", "launch/playwright/release.json", release, "release", DEV_DATE, native, "study"),
        ("roots", "launch/playwright/before.json", "86a9d63", "development", DEV_DATE, START, "study"),
        ("roots", "launch/playwright/after.json", "75edc50", "development", DEV_DATE, DEV, "study"),
        ("roots", "launch/playwright/consumer.json", "75edc50 · ZIP", "development", DEV_DATE, DEV, "study"),
        ("roots", "launch/verification/components.json", "1527729 · ZIP", "development", DEV_DATE, PROMISE, "study"),
        *(("roots", f"launch/{folder}/components.json", commit + " · ZIP", "development", day, digest, basis)
          for folder, commit, day, digest, basis in RECHECKS),
        ("roots", "launch/playwright/chrome.json", "159.0.8154.112", "reference", DEV_DATE, CHROME, "study"),
    ]:
        locked = case == "locked"
        chromium = channel == "reference"
        report = load_report(DATA / file, "chromium" if chromium else "dashdom") if locked else read(file)
        require(report["binary_sha256"] == digest, "unexpected Playwright executable")
        total, passed = report["defined"], report["passed_in_both"]
        yield record("playwright", "Locked operations" if locked else "Open shadow roots", version, channel,
                     day, WINDOWS, total, passed, total - passed, file, method, date_basis=basis,
                     series=case if "ZIP" not in version and not chromium else None,
                     engine="Chrome" if chromium else "DashDOM", binary=digest,
                     note=("Archived · " if locked and chromium else "Two clients · ") + report["playwright"])


def compact_rows():
    for check in RECHECKS:
        yield from compact_trial_rows(*check)


def compact_trial_rows(name, candidate, day, digest, basis):
    folder = f"launch/{name}/compact/"
    # Both benchmark packages use a top-level module named run. Keep their imports separate.
    report = json.loads(subprocess.check_output(
        [sys.executable, "-B", HERE / "measure_replies.py", "--replay", DATA / folder], timeout=90))
    require(report["binaries"]["candidate"]["sha256"] == digest, "compact worker does not match development")
    require(not any(report[k] for k in ("failures", "timeouts", "retries")), "review incomplete compact run")
    for trial in report["trials"]:
        for side, version in (("baseline", "88cc799"), ("candidate", candidate)):
            result = trial["totals"][side]
            note = f'{result["response_bytes"]:,} bytes · {result["calls"]:,} calls'
            if side == "candidate":
                note += f' · {(1-trial["ratio"])*100:.2f}% fewer bytes'
            else:
                note += f" · Paired with {candidate}"
            row = record("history", f'Local replies · trial {trial["trial"]}', version, "development",
                         day, WINDOWS, 800, result["tasks"], 0, folder + "raw.jsonl",
                         GITHUB + "tree/main/docs/results/launch/" + name, date_basis=basis, note=note,
                         binary=report["binaries"][side]["sha256"])
            yield dict(row, measurements=result)


def paired_rows():
    folder = "launch/paired-linux/"
    # Replay the tagged harness separately from the public-site modules.
    report = json.loads(subprocess.check_output(
        [sys.executable, "-B", ROOT / "benchmarks/compat/launch_pair.py", "--check"], timeout=90))
    for trial in report["trials"]:
        for key, engine in (("dashdom", "DashDOM"), ("lightpanda", "Lightpanda")):
            binary = report["binaries"][key]
            measures = trial["engines"][key]
            note = "Comparison withheld"
            if report["accepted"]:
                note = f'{measures["median_ms"]:.3f} ms median · {measures["p95_ms"]:.3f} ms p95'
            row = record("paired", f'Local paired time · trial {trial["trial"]}',
                         binary["version"].split()[-1], "release" if key == "dashdom" else "reference",
                         DEV_DATE, "Linux x64", measures["samples"], measures["successes"],
                         measures["samples"] - measures["successes"], folder + "paired/raw.jsonl",
                         GITHUB + "tree/main/docs/results/launch/paired-linux", engine=engine,
                         date_basis="study", note=note, binary=binary["sha256"])
            if report["accepted"]:
                row.update(measurements=measures, median_ratio=trial["median_ratio"], ci95=trial["ci95"])
            yield row


def protocol_rows(*, earlier=False):
    # Recalculate every cold and warm group from the same ordered raw stream as the report.
    from compat.protocol_smoke import summarize

    name = "protocol" if earlier else "protocol-three"
    folder = "launch/" + name + "/"
    raw = folder + "raw.jsonl"
    report = summarize(json.loads(line, object_pairs_hook=unique_fields)
                       for line in (DATA / raw).read_bytes().splitlines())
    require(json.dumps(report, sort_keys=True) == json.dumps(read(folder + "report.json"), sort_keys=True),
            "protocol report does not match its observations")
    schedule = report["schedule"]
    require(schedule["os"].startswith("Linux-") and "x86_64" in schedule["os"], "unexpected protocol host")
    engines = {"dashdom", "lightpanda"} if earlier else {"dashdom", "lightpanda", "chromium"}
    require(set(report["results"]) == engines, "unexpected protocol lineup")
    if not earlier:
        require(schedule["engines"]["chromium"]["sha256"]
                == "b1e32173f639e0eee91aae2fef4c370c623e3a26a7c9ba68a20349657ff41933", "unexpected Chromium digest")
    for engine, result in report["results"].items():
        identity = schedule["engines"][engine]
        name = {"dashdom": "DashDOM", "lightpanda": "Lightpanda", "chromium": "Chromium"}[engine]
        counts = Counter(result["counts"])
        version = identity["version"].removeprefix("dashdom ").removeprefix("Chromium ")
        row = record("protocol", "Earlier local pair" if earlier else "Local scripted reads", version,
                     "release" if engine == "dashdom" else "reference", start_day(schedule["started"]), "Linux x64",
                     result["total"], counts["correct"], counts["miss"] + counts["timeout"] + counts["failed"],
                     raw, GITHUB + "tree/main/docs/results/" + folder, unavailable=counts["unavailable"],
                     date_basis="start_utc", engine=name, binary=identity["sha256"], note=identity["protocol"] + " · VM")
        yield dict(row, measurements=result)


def worker_rows():
    from compat import pilot_paced as paced, pilot_worker as worker

    folder = "launch/pilot-control/"
    for name, label in (("workers", "First run"), ("workers-diagnostics", "Typed diagnostics"),
                        ("paced", "2.5 s minimum delay")):
        raw = folder + name + ".jsonl"
        timed = name == "paced"
        report = (paced if timed else worker).replay(DATA / raw)
        workload = "Paced offline checks" if timed else "Offline decision checks"
        section = "#replaying-request-delays" if timed else "#measuring-the-worker-separately"
        require(report["public_corpus_credit"] == 0 and report["timing_withheld"], "Expected offline controls")
        for key, (engine, version, digest) in worker.pilot.PINS.items():
            checks = [item for item in report["checks"] if item["engine"] == key]
            cases = []
            for item in checks:
                expected = paced.EXPECTED if timed else worker.CASES
                case = dict(case=item["case"], expected=expected[item["case"]], actual=item["outcome"])
                if timed:
                    case.update(matched=item["matched"], decision=item["decision"],
                                gaps=item["inputs"]["gaps"], input_sha256=item["input_sha256"])
                cases.append(case)
            matched = sum(c.get("matched", c["actual"] == c["expected"]) for c in cases)
            row = record("worker", workload, version,
                         "release" if key == "dashdom" else "reference", start_day(report["started"]), "Linux x64",
                         len(cases), matched, len(cases) - matched, raw,
                         GITHUB + "tree/main/docs/results/" + folder + section,
                         date_basis="start_utc", engine=engine, binary=digest,
                         note=label + " · 1 positive and 3 negative controls")
            yield dict(row, decisions=cases, public_corpus_credit=0, timing_withheld=True,
                       started=report["started"], host_sha256=report["host_sha256"])


def pilot_entry(path):
    """Validate privately. Never copy or publish a collector directory."""
    from compat import launch_pilot as pilot

    report = pilot.verify(path)
    require(report["status"] == "first_attempts", "Expected registered pilot attempts")
    marker = pilot.r.read(path / "registration.json")
    return dict(registration_sha256=pilot.r.digest(marker),
                raw_sha256=sha256((path / "raw.jsonl").read_bytes()).hexdigest()), report


def pilot_runs():
    from compat import launch_pilot as pilot

    base = "launch/pilot/"
    plan = pilot.verify(DATA / base / "v2")
    require(plan["status"] == "planned" and plan["plan_sha256"] == pilot.PIN,
            "Keep the v2 plan unchanged and register results separately")
    index = read(base + "runs.json")
    require(type(index) is list, "Expected a list of recorded pilot runs")
    if not index:
        yield base + "v2/", None, plan
        return
    seen = set()
    for entry in index:
        pilot.r.fields(entry, ["registration_sha256", "raw_sha256"])
        key = entry["registration_sha256"]
        pilot.r.pin(key)
        pilot.r.pin(entry["raw_sha256"])
        require(key not in seen, "Duplicate pilot registration")
        seen.add(key)
        folder = base + "runs/" + key + "/"
        path = DATA / folder
        require(not path.is_symlink() and not path.parent.is_symlink()
                and {p.name for p in path.iterdir()} == {"registration.json", "host.json", "raw.jsonl", "report.json"}
                and all(p.is_file() and not p.is_symlink() for p in path.iterdir()),
                "Expected only the four reviewed pilot evidence files")
        actual, report = pilot_entry(path)
        require(actual == entry, "Pilot evidence differs from its index")
        yield folder, entry, report


def pilot_rows():
    for folder, entry, report in pilot_runs():
        yield from pilot_builds(folder, entry, report)


def pilot_builds(folder, entry, report):
    from compat.launch_pilot import PINS

    builds = {name: (key, digest) for key, (name, _, digest) in PINS.items()}
    for row in report["rows"]:
        require(row["total"] == 10, "pilot plan size changed")
        engine, digest = builds[row["engine"]]
        measured = report.get("cold", {}).get(engine)
        note = "Plan only · no attempts" if report["status"] == "planned" else "First attempts · timing withheld"
        if measured:
            note = f'Cold median {measured["median_ms"]:.2f} ms · p95 {measured["p95_ms"]:.2f} ms'
        item = record("pilot", row["workload"], row["version"], row["channel"], row["date"],
                      row["platform"], row["total"], raw=folder + "raw.jsonl",
                      reproduce=GITHUB + "tree/main/docs/results/launch/pilot", engine=row["engine"],
                      date_basis="start_utc" if entry else "plan",
                      **{key: row[key] for key in COUNTS}, note=note, binary=digest)
        if entry:
            item.update(entry, misses=[miss for miss in report["misses"] if miss["engine"] == engine],
                        timing_withheld=report["timing_withheld"])
            item["note"] += " · Run " + entry["registration_sha256"][:12]
        if measured:
            item["measurements"] = measured
        yield dict(item, status=report["status"], public_corpus_credit=report["public_corpus_credit"],
                   plan_sha256=report["plan_sha256"])


def comparisons(rows):
    previous = {}
    for row in rows:
        row["change"] = None
        if not row["series"]:
            continue
        key = tuple(row[field] for field in ("series", "engine", "workload", "platform", "total"))
        old = previous.get(key)
        if old:
            require(row["date"] >= old["date"], "unordered comparison")
            row["change"] = dict(since=old["version"], correct=row["correct"] - old["correct"])
        previous[key] = row
    return rows


def collect():
    return comparisons([*protocol_rows(), *protocol_rows(earlier=True), *web_rows(), *mcp_rows(),
                        *playwright_rows(), *compact_rows(), *paired_rows(), *worker_rows(), *pilot_rows()])


INTRO = {
    "compatibility": ("The 100-site study counts clean matches. A partial match returned the answer alongside "
                      "a script issue. Access, redirect and network blocks are unavailable. Timeouts count as "
                      "failures. The smaller MCP study uses its original answers."),
    "history": ("Local reply trials cover 20 tasks across 40 blocks. Reply bytes measure message size only. "
                "Public sites can change between runs. Use the workload filter to keep the studies separate."),
    "playwright": ("The locked matrix counts an operation once when both clients pass. Open shadow roots use "
                   "a separate fixture. A client error counts as a failure. The v2.1.1 worker and its tagged "
                   "bridge passed four of the twenty additional checks."),
}


def styles():
    return '<style id="evidence-style">\n' + (HERE / "evidence_panel.css").read_text(encoding="utf-8") + "</style>"


def timing(row):
    if row["study"] == "worker":
        labels = {"external": "External script", "initial": "Already in HTML",
                  "denied": "Denied request", "throws": "Script threw"}
        items = []
        for case in row["decisions"]:
            status = escape(case["actual"].replace("_", " "))
            if case["actual"] != case["expected"]:
                status += " (expected " + escape(case["expected"].replace("_", " ")) + ")"
            if "gaps" in case:
                if not case["matched"]:
                    status += " · check failed"
                if case["decision"] != case["actual"]:
                    status += " · " + escape(case["decision"].replace("_", " "))
                waits = (f'{gap["kind"]} {gap["waited_ns"] / 1e9:.3f} s' for gap in case["gaps"])
                status += "<br>Waits · " + escape(", ".join(waits))
            items.append(f'<li>{labels[case["case"]]} · {status}</li>')
        return ('<details><summary>Expected decisions</summary><ul>' + "".join(items)
                + '</ul><p>Offline test only. No public score or speed comparison.</p></details>')
    if row["study"] == "paired" and "measurements" in row:
        data = row["measurements"]
        low, high = row["ci95"]
        return ('<details><summary>Paired time and replies</summary>'
                f'<p>{data["success_per_second"]:.2f} tasks/s<br>{data["mcp_calls"]:,} MCP calls'
                f'<br>{data["response_bytes"]:,} reply bytes<br>{data["peak_kib"]:,} KiB worker peak</p>'
                f'<p>DashDOM / Lightpanda<br>Median block ratio {row["median_ratio"]:.4f}'
                f'<br>95% interval {low:.4f}–{high:.4f}</p></details>')
    if row["study"] == "pilot" and row["status"] == "first_attempts":
        if row["timing_withheld"]:
            reasons = {"incomplete_measurements": "missing measurements or unclean shutdown",
                       "incorrect_or_unavailable": "incorrect or unavailable answers",
                       "different_inputs": "response bytes or request policies differed between engines"}
            note = ", ".join(reasons[reason] for reason in row["timing_withheld"])
            details = "".join(f'<li>Case {miss["case"]} · {escape(miss["reason"].replace("_", " "))}</li>'
                              for miss in row["misses"])
            return ('<details><summary>Why timing was withheld</summary>'
                    f'<p>Across all three engines · {note}</p>'
                    + (f'<ul>{details}</ul>' if details else '<p>No misses for this engine.</p>') + '</details>')
        data = row["measurements"]
        calls = (f'{data["mcp_calls"]:,} MCP calls' if data["mcp_calls"] is not None else "CDP only")
        return (f'<details><summary>Cold reads · n={data["n"]}</summary>'
                f'<p>{data["tasks_per_active_s"]:.2f} reads/s<br>{data["response_bytes"]:,} reply bytes'
                f'<br>{calls}<br>{data["peak_tree_rss_bytes"]/2**20:.2f} MiB peak tree RSS</p></details>')
    if row["study"] != "protocol":
        return ""
    result = row["measurements"]
    if "cold" not in result:
        return "<small>Incomplete sample. Timing withheld.</small>"
    detail = '<details><summary>Cold and warm</summary>'
    for group in ("cold", "warm"):
        data = result[group]
        detail += (f'<p>{group.title()} · n={data["n"]}<br>{data["median_ms"]:.2f} ms median'
                   f'<br>{data["p95_ms"]:.2f} ms p95<br>{data["tasks_per_active_s"]:.2f} reads/s'
                   f'<br>{data["response_bytes"]:,} reply bytes')
        if data["mcp_calls"] is not None:
            detail += f'<br>{data["mcp_calls"]} MCP calls'
        detail += '</p>'
    detail += f'<p>{result["peak_tree_rss_bytes"]/2**20:.2f} MiB peak tree RSS</p>'
    return detail + "</details>"


def render_row(row):
    attrs = " ".join(f'data-{field}="{escape(row[field])}"' for field in ("workload", "channel", "platform", "date_basis"))
    change = row["change"]
    delta = '—'
    if change:
        difference = f'{change["correct"]:+d}' if change["correct"] else "0"
        delta = f'{difference}<small>vs {escape(change["since"])}</small>'
    planned = row.get("status") == "planned"
    link = "Plan" if planned else "Raw"
    links = (f'<a href="{row["raw"]}" download>{link}</a>' if not row["raw"].endswith(".md") else "No run")
    counts = "".join(f'<td data-label="{key.title()}">{row[key]}</td>' for key in ("total", *COUNTS))
    return (f'<tr {attrs}><th scope="row"><span class="{row["channel"]}">{row["channel"].title()}</span><br>'
            f'{escape(row["engine"])} {escape(row["version"])}'
            f'<small>{escape(row["platform"])}</small>'
            f'<small>{row["date"]} · {DATE_BASES[row["date_basis"]]}</small></th>'
            f'<td>{escape(row["workload"])}<small>{escape(row["note"])}</small>{timing(row)}</td>'
            f'{counts}<td data-label="Change">{delta}</td>'
            f'<td>{links}<a href="{row["reproduce"]}">{"Review" if planned else "Rerun"}</a></td></tr>')


def panel(page, rows):
    rows = [r for r in rows if page == "history" or r["study"] == page
            or (page == "compatibility" and r["study"] == "pilot")]
    # Show the newest public run first, including reruns on the same UTC day.
    if page == "compatibility":
        rows.reverse()
    rows.sort(key=lambda row: row["date"], reverse=True)
    rows.sort(key=lambda row: row["untested"] == row["total"])
    require(rows, "empty dashboard")
    filters = []
    for name, label in (("workload", "Workload"), ("channel", "Build"), ("platform", "Platform"),
                        ("date_basis", "Date source")):
        options = ""
        for value in sorted({row[name] for row in rows}):
            text = DATE_BASES[value] if name == "date_basis" else value.title() if name == "channel" else value
            options += f'<option value="{escape(value)}">{escape(text)}</option>'
        filters.append(f'<label>{label}<select name="{name}"><option value="">All {label.lower()}s</option>'
                       + options + "</select></label>")
    links = " ".join(f'<a href="{key}.html#evidence">{text}</a>' for key, text in PAGES.items() if key != page)
    intro = INTRO[page]
    if any(r.get("status") == "planned" for r in rows):
        intro += " The public pilot is awaiting review. Its ten tasks per engine are untested."
    fields = dict(links=links, caption=PAGES[page], intro=intro, count=str(len(rows)),
                  filters="\n  ".join(filters), records="\n".join(map(render_row, rows)))
    template = (HERE / "evidence_panel.html").read_text(encoding="utf-8")
    return re.sub(r"@@(\w+)@@", lambda m: fields[m.group(1)], template).rstrip()


def generate(rows):
    from matrix.render import render

    outputs = {OUTPUT: json.dumps(dict(schema=1, rows=rows), indent=2, ensure_ascii=False) + "\n"}
    for name in PAGES:
        path = DOCS / f"{name}.html"
        if name == "playwright":
            outputs[path] = render(evidence_rows=rows)
            continue
        source = path.read_text(encoding="utf-8")
        for part, content in (("style", styles()), ("panel", panel(name, rows))):
            left, right = f"<!-- evidence-{part} -->", f"<!-- /evidence-{part} -->"
            require(source.count(left) == source.count(right) == 1, f"missing {part} insertion point")
            start, rest = source.split(left)
            _, end = rest.split(right)
            source = start + left + "\n" + content + "\n" + right + end
        outputs[path] = source
    return outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true", help="verify three pages and all rows offline")
    mode.add_argument("--write", action="store_true", help="regenerate checked-in pages and JSON")
    mode.add_argument("--pilot-entry", type=Path, help="verify a private pilot run and print only its index digests")
    args = parser.parse_args()
    if args.pilot_entry:
        entry, _ = pilot_entry(args.pilot_entry)
        print(json.dumps(entry, indent=2))
        return
    rows = collect()
    outputs = generate(rows)
    for destination, text in outputs.items():
        if args.write:
            destination.write_text(text, encoding="utf-8", newline="\n")
        elif destination.read_text(encoding="utf-8") != text:
            raise SystemExit(f"Stale {destination.name}. Run scripts/evidence_dashboard.py --write")
    print(f"Verified {len(rows)} dashboard records across {len(PAGES)} pages")


if __name__ == "__main__":
    main()
