"""Check predeclared interactions on authorized, local HTML copies. No collection."""

import argparse
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import quote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from collect import HTML_LIMIT, MANIFEST, Unavailable, sites
from js_snapshots import ROOT, digest, load_html, unique_keys
from run import engines, replay
from score import score

sys.path.insert(0, str(ROOT / "integrations/clients"))
from dashdom import DashDOM


FORMAT = "dashdom-site-workflows-v1"
PROJECT = [
    dict(id="booking.html", path="/booking.html?lang=es", language="es",
         field={"name": "Apodo del pasajero", "value": "Mira"}, button="Confirmar asiento",
         target_id="receipt", before="Aún no hay envíos.", after="G24 · Mira · Pasillo · Envíos: 1"),
    dict(id="challenges.html", path="/challenges.html", language="en", button="Forms",
         target_id="heading", before="Find the first two open routes", after="Fill the replacement field"),
    dict(id="template-list.html", path="/template-list.html", language="en", button="Reserve 10:45",
         target_id="log", before="Choose a train", after="Reserved 10:45"),
]


def text(value):
    return (isinstance(value, str) and 0 < len(value.encode()) <= 1000
            and value == " ".join(value.split()) and "\0" not in value)


def register(plan, manifest, first=None):
    """Bind the actions, answers and source hashes before opening a browser."""
    with plan.open("rb") as f:
        raw = f.read(HTML_LIMIT + 1)
    if len(raw) > HTML_LIMIT:
        raise ValueError("Plan too large")
    spec = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
    if (not isinstance(spec, dict) or set(spec) != {"format", "tasks"} or spec["format"] != FORMAT
            or not isinstance(spec["tasks"], list) or not 1 <= len(spec["tasks"]) <= len(manifest)):
        raise ValueError("Expected a versioned plan with at least one workflow")
    sources = {row["id"]: row["url"] for row in manifest}
    audit = None
    if first:
        raw_audit = first.read_bytes()
        audit = json.loads(raw_audit, object_pairs_hook=unique_keys)
        if audit.get("collection") != "fresh-v1":
            raise ValueError("Expected a fresh first-attempt report")
        score(audit)
        copies = {row["id"]: row.get("sha256") for row in audit["cases"]}

    tasks, seen = {}, set()
    for task in spec["tasks"]:
        fields = {"url", "sha256", "button", "target_id", "before", "after"}
        if (not isinstance(task, dict) or set(task) not in (fields, fields | {"field"})
                or not all(text(task[k]) for k in fields - {"before"})
                or (task["before"] is not None and not text(task["before"]))
                or task["before"] == task["after"]
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,127}", task["target_id"])
                or not re.fullmatch(r"[a-f0-9]{64}", task["sha256"])):
            raise ValueError("Invalid workflow or unchanged expected state")
        if "field" in task:
            field = task["field"]
            if (not isinstance(field, dict) or set(field) != {"name", "value"}
                    or not all(map(text, field.values()))):
                raise ValueError("Expected one named field with a test value")
        host = urlsplit(task["url"]).hostname
        if sources.get(host) != task["url"] or host in tasks or task["sha256"] in seen:
            raise ValueError("Expected distinct corpus URLs and source files")
        if audit and copies[host] != task["sha256"]:
            raise ValueError("Source missing from first attempts or digest differs")
        tasks[host] = task
        seen.add(task["sha256"])

    binding = dict(format=FORMAT, manifest_sha256=digest(MANIFEST.read_bytes()),
                   plan_sha256=digest(raw), audit_sha256=digest(raw_audit) if audit else None)
    return dict(**binding, planned=len(tasks), selected=len(manifest),
                registration=digest(json.dumps(binding, sort_keys=True).encode())), tasks


def copies(plan, manifest, tasks):
    if not plan:
        for task in PROJECT:
            directory = "tests/fixtures" if task["id"] == "template-list.html" else "docs"
            html, reason = load_html(ROOT / directory, task["id"], None)
            yield task, html, reason
        return
    for row in manifest:
        host = row["id"]
        if host not in tasks:
            yield {"id": host}, None, "not_planned"
            continue
        html, reason = load_html(plan.parent, host + ".html", tasks[host]["sha256"])
        yield dict(tasks[host], id=host, language=row["language"],
                   path=quote(urlsplit(row["url"]).path, safe="/%")), html, reason


def normalized(texts):
    return [" ".join(item.split()) for item in texts]


def check_before(task, texts):
    expected = [] if task["before"] is None else [task["before"]]
    if normalized(texts) != expected:
        raise Unavailable("wrong_initial_state")


def same_page(result, url):
    if result["url"] != url:
        raise Unavailable("unexpected_navigation")
    return result


def dashdom_action(adapter, url, task, selector):
    with DashDOM(adapter.executable, allow_private_network=True) as client:
        tab = client.tab()

        def read():
            result = tab.call("dashdom_extract", selector=selector, limit=2, text_only=True)
            return same_page(result, url)["texts"]

        same_page(tab.read(url, language=task["language"], javascript=True, view="summary"), url)
        check_before(task, read())
        wait = {"wait_ms": task["wait_ms"]} if "wait_ms" in task else {}
        if "field" in task:
            field = task["field"]
            result = tab.call("dashdom_fill", target=dict(role="textbox", name=field["name"]),
                              value=field["value"], view="summary", **wait)
            same_page(result, url)
        same_page(tab.click("button", task["button"], view="summary", **wait), url)
        settle = dict(exact=True, idle_ms=task["settle_ms"]) if "settle_ms" in task else {}
        tab.wait(selector, text=task["after"], timeout_ms=4000, view="summary", **settle)
        return read()


def settled_text(adapter, page, matches, task):
    """Require a complete answer before and after an uninterrupted quiet interval."""
    deadline = time.monotonic() + 4
    while (remaining := (deadline - time.monotonic()) * 1000) >= task["settle_ms"]:
        if normalized(adapter.texts(matches)) != [task["after"]]:
            page.wait_for_timeout(min(10, remaining))
            continue
        stable = page.evaluate("""ms => new Promise(resolve => {
            const observer = new MutationObserver(() => finish(false));
            const timer = setTimeout(() => finish(true), ms);
            function finish(ok) {
              observer.disconnect();
              clearTimeout(timer);
              resolve(ok);
            }
            observer.observe(document, {childList:true, subtree:true, attributes:true, characterData:true});
        })""", task["settle_ms"])
        if stable:
            result = adapter.texts(matches)
            if time.monotonic() <= deadline and normalized(result) == [task["after"]]:
                return result
    raise Unavailable("readiness_timeout")


def reference_action(adapter, url, task, selector):
    with adapter.session(url, dict(language=task["language"], javascript=True)) as page:
        matches = page.locator("css=" + selector)
        check_before(task, adapter.texts(matches))
        if "field" in task:
            field = task["field"]
            page.get_by_role("textbox", name=field["name"], exact=True).fill(field["value"])
            if page.url != url:
                raise Unavailable("unexpected_navigation")
        page.get_by_role("button", name=task["button"], exact=True).click()
        if "settle_ms" in task:
            result = settled_text(adapter, page, matches, task)
        else:
            matches.filter(has_text=task["after"]).first.wait_for(state="attached")
            result = adapter.texts(matches)
        if page.url != url:
            raise Unavailable("unexpected_navigation")
        return result


def attempt(server, adapter, name, task, html):
    if adapter is None:
        return "launch_failed"
    url = f"http://127.0.0.1:{server.server_port}{task['path']}"
    selector = "body #" + task["target_id"] + ":not(title)"
    phase = "control"
    try:
        server.page = (task["path"], "text/html; charset=utf-8", html, False)
        start = server.requests
        control = adapter.read(url, dict(language=task["language"], javascript=False, selector=selector))
        if server.requests - start != 1:
            return "control_request_count"
        if task["after"] in normalized(control):
            return "already_static"
        phase = "action"
        server.page = (*server.page[:3], True)
        start = server.requests
        action = dashdom_action if name == "dashdom" else reference_action
        result = action(adapter, url, task, selector)
        if server.requests - start != 1:
            return "action_request_count"
        return "pass" if normalized(result) == [task["after"]] else "wrong_final_state"
    except Unavailable as exc:
        if str(exc) in ("unexpected_navigation", "wrong_initial_state"):
            return str(exc)
        return phase + "_failed"
    except Exception:
        # Browser diagnostics may contain the private answer or the action value.
        return phase + "_failed"


def summarize(rows, versions, project):
    if not project and [row["id"] for row in rows] != [site["id"] for site in sites()]:
        raise ValueError("Expected all 100 corpus hosts in manifest order")
    paired = ("dashdom" in versions and bool({"chrome", "edge", "firefox"} & versions.keys())
              and all(versions.values()))
    tested = [row for row in rows if "engines" in row]
    agreed = sum(paired and set(row["engines"]) == set(versions)
                 and all(code == "pass" for code in row["engines"].values()) for row in tested)
    return dict(selected=len(rows), available=len(tested),
                unavailable=dict(Counter(row["unavailable"] for row in rows if "unavailable" in row)),
                results={k: dict(Counter(r["engines"][k] for r in tested)) for k in versions},
                verified_by_all=agreed if paired else None,
                verified_site_copies=0 if project else agreed,
                remaining_to_90=None if project else max(0, 90 - agreed),
                at_least_90_verified_copies=not project and len(rows) == 100 and agreed >= 90)


def run(args):
    manifest = sites()
    plan = args.trusted_plan
    if plan:
        binding, tasks = register(plan, manifest, args.first)
        if args.register:
            return binding
        if binding["registration"] != args.registration:
            raise ValueError("Register the plan before running or check for changed inputs")
    else:
        binding, tasks = {"format": FORMAT}, {}
    report = dict(**binding, mode="site_copies" if plan else "project_demo",
                  started_utc=datetime.now(timezone.utc).isoformat(),
                  dashdom_sha256=digest(args.dashdom.read_bytes()),
                  broader_website_compatibility="not_measured", public_corpus_credit=0, cases=[])
    with ExitStack() as stack:
        adapters = engines(args, stack)
        report["versions"] = {name: obj.version if obj else None for name, obj in adapters.items()}
        server = stack.enter_context(replay())
        for task, html, reason in copies(plan, manifest, tasks):
            row = dict(id=task["id"])
            if reason:
                row.update(unavailable=reason)
            else:
                row.update(sha256=digest(html), engines={
                    key: attempt(server, obj, key, task, html) for key, obj in adapters.items()})
            report["cases"].append(row)
    report["summary"] = summarize(report["cases"], report["versions"], not plan)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--project", action="store_true")
    mode.add_argument("--trusted-plan", type=Path, help="Only reviewed self-contained HTML copies")
    parser.add_argument("--first", type=Path, help="Additionally require first-attempt audit digests")
    registration = parser.add_mutually_exclusive_group()
    registration.add_argument("--register", action="store_true", help="Print a plan fingerprint and exit")
    registration.add_argument("--registration", help="Fingerprint recorded before testing")
    parser.add_argument("--dashdom", type=Path)
    parser.add_argument("--browser", choices=("chrome", "edge", "firefox"), action="append")
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--require-90", action="store_true", help="Require 90 paired site copies")
    args = parser.parse_args()
    if args.project and (args.register or args.registration or args.first or args.require_90):
        parser.error("Site evidence options require a trusted plan")
    if args.require_90 and (args.register or not args.browser):
        parser.error("--require-90 needs a run with reference browsers")
    if not args.register and not args.dashdom:
        parser.error("Specify --dashdom for replay")
    report = run(args)
    print(json.dumps(report, indent=2))
    if args.register:
        return 0
    summary = report["summary"]
    if args.require_90:
        return int(not summary["at_least_90_verified_copies"])
    return int(not summary["available"] or any(k != "not_planned" for k in summary["unavailable"])
               or any(v.get("pass", 0) != summary["available"] for v in summary["results"].values()))


if __name__ == "__main__":
    sys.exit(main())
