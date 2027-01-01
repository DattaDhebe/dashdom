"""Render a searchable, offline API table from complete paired reports."""
import argparse
import csv
from html import escape
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from results import CLIENTS, load_report
from validate import HERE, VERSION

DOCS = HERE.parents[2] / "docs"
sys.path.insert(0, str(DOCS.parent / "scripts"))
from evidence_dashboard import comparisons, panel, playwright_rows, styles

DATA = DOCS / "results" / "playwright"
OUTPUT = DOCS / "playwright.html"
LABELS = {"pass": "Pass", "fail": "Mismatch", "client-error": "Error"}


def render(*, evidence_rows=None):
    reference = load_report(DATA / "chromium.json", "chromium")
    worker = load_report(DATA.parent / "launch/playwright/playwright.json")
    if worker["binary_sha256"] == reference["binary_sha256"]:
        raise ValueError("expected separate binaries")
    with (HERE / "v1.tsv").open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source, delimiter="\t", quoting=csv.QUOTE_NONE))
    groups = {}
    body = []
    for row in rows:
        key = row["id"]
        group = key.split(".")[0]
        counts = groups.setdefault(group, [0, 0])
        python, node = (worker["results"][client][key] for client in CLIENTS)
        state = "both" if python == node == "pass" else ("neither" if "pass" not in (node, python) else "mixed")
        counts[0] += state == "both"
        counts[1] += 1
        body.append(
            f'<tr id="{key}" data-state="{state}" data-group="{group}">'
            f'<th scope="row"><a href="#{key}">{key}</a><span>{escape(row["assertion"])}</span></th>'
            + "".join(f'<td><code>{escape(row[client])}</code>'
                      f'<strong class="{value}">{LABELS[value]}</strong></td>'
                      for client, value in zip(CLIENTS, (python, node))) + "</tr>"
        )
    passed, total = worker["passed_in_both"], len(rows)
    options = [f'<option value="{group}">{group.title()} ({p}/{n})</option>'
               for group, (p, n) in groups.items()]
    if evidence_rows is None:
        evidence_rows = comparisons(list(playwright_rows()))
    values = dict(rows="\n".join(body), groups="\n".join(options), passed=str(passed), total=str(total),
                  version=VERSION, score=f"{100*passed/total:.1f}%", styles=styles(),
                  evidence=panel("playwright", evidence_rows))
    template = (HERE / "page.html").read_text(encoding="utf8")
    return re.sub(r"@@(\w+)@@", lambda m: values[m.group(1)], template)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    html = render()
    if args.check:
        if OUTPUT.read_text(encoding="utf8") != html:
            raise SystemExit("stale Playwright matrix")
    else:
        OUTPUT.write_text(html, encoding="utf8", newline="\n")
