"""Collect a registered first-attempt cohort. Offline unless --live is given."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import roster as r
from roster import live, require


class PreflightError(Exception):
    """Only fixed diagnostics may reach the operator."""


def wire_url(row):
    # Preserve the registered task and its hash. The browser serializes a
    # non-ASCII path such as the Hindi Wikipedia seed as percent-encoded UTF-8.
    seed = urlsplit(row["url"])
    require(seed.scheme == "https" and seed.netloc == row["id"] and not seed.query
            and not seed.fragment and seed.path.startswith("/"), "Invalid read target")
    return "https://" + seed.netloc + quote(seed.path, safe="/%!$&'()*+,;=:@[]|")


def selector(row):
    return row["selector"] if "selector" in row else r.target_selector(row)


def verify_initial(row, initial):
    expected = row["before"]
    require(isinstance(initial, list) and len(initial) == int(expected is not None)
            and all(isinstance(s, str) and len(s) < 1000
                    and " ".join(s.split()) == expected for s in initial),
            "Unexpected initial state")


def observation(row, before, after, status, documents, subrequests, *, initial=None, clicks=0):
    """Only return a digest of a verified answer. Never hash or save unrelated page text."""
    action = "button" in row
    require(r.number(clicks, 1) == int(action), "Unexpected activation count")
    evidence = {}
    if action:
        require(documents == row["documents"] == 1 and subrequests == row["subrequests"],
                "Unexpected interaction request count")
        verify_initial(row, initial)
        evidence = dict(before_matches=len(initial),
                        before_sha256=r.text_digest(initial[0] if initial else None))
    else:
        require(initial is None, "Unexpected action evidence")
    for items in (before, after):
        require(isinstance(items, list) and len(items) <= 100 and
                all(isinstance(item, str) and len(item) <= 4096 for item in items),
                "Invalid extraction")
    if "contains" in row:
        target = live.normalize(row["contains"])
        static = live.matched(before, row)
        for item in after:
            value = live.normalize(item)
            index = value.find(target)
            if index != -1:
                answer = value[index:index + len(target)]
                break
        else:
            return {"result": "miss"}
    else:
        # Native extraction caps each answer at 1,000 characters. A full
        # buffer cannot prove an exact answer or a negative static control.
        if len(before) == 100 or any(len(item) >= 1000 for item in before + after):
            return {"result": "partial"}
        static = any(" ".join(item.split()) == row["after"] for item in before)
        if len(after) != 1 or " ".join(after[0].split()) != row["after"]:
            return {"result": "miss"}
        answer = after[0]
    return dict(result="observed", http=status, documents=documents, subrequests=subrequests,
                clicks=clicks, static_match=static, initialized=True, settled=True, script_issues=0,
                matches=len(after), answer_sha256=r.text_digest(answer), **evidence)


def native_record(row, report):
    pages = report["pages"]
    require(isinstance(pages, list) and len(pages) <= 3 and not report.get("retry_failures"),
            "Unexpected document count or retries")
    require(r.number(report["robots_status"], 599) in (200, 204, 404, 410)
            and r.number(report["delay_ms"], 60000) >= 2000, "Missing crawl policy")
    if r.number(report["blocked"], 65535):
        return {"result": "denied"}
    stats = report["javascript"]
    subrequests = r.number(stats["subrequests"], 8)
    if r.number(stats["blocked_by_robots"], 65535):
        return {"result": "denied"}
    if r.number(stats["over_budget"], 65535) or report["truncated"] is not False:
        return {"result": "partial"}
    if not pages:
        return {"result": "unavailable"}
    origin = urlsplit(row["url"]).netloc
    for page in pages:
        dest = urlsplit(page["url"])
        require(dest.scheme == "https" and dest.netloc == origin and page["depth"] == 0
                and "attempt" not in page and "script_issues" not in page,
                "Unexpected origin, attempt or recovery policy")
        if page.get("error"):
            return {"result": "timeout" if page["error"] == "timeout" else "failed"}
    require(pages[0]["url"] == wire_url(row) and all(
        p["status"] in (301, 302, 303, 307, 308) for p in pages[:-1]), "Unexpected documents")
    page = pages[-1]
    status = r.number(page["status"], 599)
    if not 200 <= status < 300:
        return {"result": "unavailable"}
    control = page["control"]
    if control["initialized"] is not True or (
            "selector" not in row and not r.number(control["script_candidates"], 1_000_000)):
        return {"result": "failed"}
    extra = {}
    if "button" in row:
        proof = report.get("observation")
        r.fields(proof, {"network_sealed", "clicks", "initial"})
        require(proof["network_sealed"] is True, "Missing network seal")
        extra = dict(initial=proof["initial"], clicks=proof["clicks"])
    else:
        require("observation" not in report, "Unexpected action in read cohort")
    return observation(row, control["texts"], page["texts"], status, len(pages), subrequests, **extra)


def native_options(row):
    options = list(live.OPTIONS)
    documents, subrequests = r.request_budget(row)
    options[options.index("--max-pages") + 1] = str(documents)
    options[options.index("--max-subrequests") + 1] = str(subrequests)
    if "button" in row:
        require(documents == 1, "Interaction requires a direct document")
        options.extend(["--observe-button=" + row["button"],
                        "--expect-absent" if row["before"] is None else "--expect-before=" + row["before"]])
    return options


def native(path, version, row):
    if row is None:
        proc = live.command(path, ["--version"])
        require(proc.returncode == 0 and proc.stdout.decode().strip() == "dashdom " + version,
                "Confined binary preflight failed")
        return {"ready": True}
    proc = live.command(path, ["--allow-origin", "https://" + row["id"], "--json-errors",
                               "crawl", row["url"], "--language", row["language"],
                               "--extract", selector(row), *native_options(row)])
    if proc.returncode:
        return {"result": "unavailable"}
    return native_record(row, json.loads(proc.stdout, object_pairs_hook=r.unique))


def invoke(engine, binary, version, row):
    try:
        if row is not None and "button" in row and row["documents"] != 1:
            return {"result": "partial"}
        if engine == "dashdom":
            return native(binary, version, row)
        from roster_reference import run
        return run(engine, binary, version, row)
    except (TimeoutError, subprocess.TimeoutExpired):
        return {"result": "timeout"}
    except Exception:
        # A worker, page or transport exception can contain confidential data.
        return {"result": "failed"}


def report_for(pins, name):
    require(name in r.COHORTS, "Unknown cohort")
    return dict({k: v for k, v in pins.items() if k != "cohorts"}, format=r.RESULT,
                attempt=1, cohort=name, cohort_sha256=pins["cohorts"][name], cases=[])


def jobs(rows):
    # Rotate over every site before another engine contacts that site.
    for engine in r.ENGINES:
        for index, row in enumerate(rows):
            yield engine, index, row


def validate(report, pins, cohorts, name):
    """Require the exact canonical prefix. No skipping, revisiting or reordering."""
    actual, cases = r.cases_for(report, pins, cohorts)
    require(actual == name, "Wrong cohort")
    rows = cohorts[name]
    require(list(cases) == [row["id"] for row in rows[:len(cases)]]
            and all(cases.values()), "Unexpected report order or empty observation")
    missing = False
    for engine, _, row in jobs(rows):
        if engine not in cases.get(row["id"], {}):
            missing = True
        else:
            require(not missing, "Report contains out-of-order attempts")


def persist(path, report):
    data = (json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n").encode()
    require(len(data) <= r.BOUND, "Report too large")
    # One private directory and one writer. Flush the file and its directory
    # before any attempt begins, including on the first write.
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
        os.fsync(directory)
    finally:
        os.close(directory)


def collect(report, pins, cohorts, name, attempt, save, limit):
    validate(report, pins, cohorts, name)
    cases = report["cases"]
    # Native robots directives can raise the delay to 60 seconds. Respect
    # this ceiling across engines and when resuming without timing metadata.
    resumed_at = time.monotonic() if cases else None
    previous = {}
    for engine, index, row in jobs(cohorts[name]):
        if index < len(cases) and engine in cases[index]["observations"]:
            previous[index] = resumed_at
            continue
        if index in previous:
            time.sleep(max(0, 60 - (time.monotonic() - previous[index])))
        if index == len(cases):
            cases.append(dict(id=row["id"], task_sha256=r.digest(row), observations={}))
        entries = cases[index]["observations"]
        # Persist a conservative failure first. A killed collector can never
        # erase a possible request and run that same attempt again on resume.
        entries[engine] = {"result": "failed"}
        save(report)
        record = attempt(engine, row)
        previous[index] = time.monotonic()
        r.outcome(name, row, record)
        entries[engine] = record
        save(report)
        limit -= 1
        if not limit:
            break
    validate(report, pins, cohorts, name)


def identity(path):
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def verify(pins, paths):
    identities = {}
    for engine, path in paths.items():
        identities[engine] = identity(path)
        with path.open("rb") as source:
            checksum = hashlib.file_digest(source, "sha256").hexdigest()
        require(checksum == pins["engines"][engine]["binary_sha256"]
                and identity(path) == identities[engine], "Executable hash mismatch")
    return identities


def run_live(args, pins, cohorts):
    if sys.platform != "linux" or os.geteuid() == 0:
        raise PreflightError("Live collection requires non-root Linux")
    import fcntl
    paths = {e: getattr(args, e).resolve(strict=True) for e in r.ENGINES}
    path = args.output
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(not path.is_symlink() and path.exists() == args.resume,
                "Use a new output, or explicitly resume the original report")
        report = r.read(path) if args.resume else report_for(pins, args.cohort)
        validate(report, pins, cohorts, args.cohort)
        identities = verify(pins, paths)

        def attempt(engine, row):
            binary = paths[engine]
            require(identity(binary) == identities[engine], "Executable changed")
            result = invoke(engine, binary, pins["engines"][engine]["version"], row)
            require(identity(binary) == identities[engine], "Executable changed")
            return result

        for engine in r.ENGINES:
            if attempt(engine, None) != {"ready": True}:
                raise PreflightError(f"{engine} isolation or version check failed before collection")
        collect(report, pins, cohorts, args.cohort, attempt, lambda state: persist(path, state), args.limit)
        return sum(len(case["observations"]) for case in report["cases"])
    finally:
        os.close(directory)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("plan", type=Path)
    parser.add_argument("registration", help="Digest stored before the first attempt")
    parser.add_argument("--cohort", choices=r.COHORTS, default="legacy")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int, default=4, help="New engine attempts, 1 to 400")
    for engine in r.ENGINES:
        parser.add_argument("--" + engine, type=Path)
    args = parser.parse_args(argv)
    try:
        pins, cohorts = r.register(r.read(args.plan))
        require(pins["registration"] == args.registration, "Registration mismatch")
        require(1 <= args.limit <= 400, "Invalid attempt limit")
        if not args.live:
            if args.output:
                validate(r.read(args.output), pins, cohorts, args.cohort)
            print("Offline registration checked", pins["registration"], args.cohort)
            return
        require(args.output and all(getattr(args, e) for e in r.ENGINES),
                "Live runs require --output and all four executables")
        count = run_live(args, pins, cohorts)
        print(args.cohort, count, "of 400 first attempts recorded")
    except PreflightError as error:
        parser.error(str(error))
    except (ValueError, KeyError, TypeError, IndexError, RecursionError, AttributeError, OSError):
        parser.error("Registration, inputs, executable pins, isolation or checkpoint validation failed")


if __name__ == "__main__":
    main()
