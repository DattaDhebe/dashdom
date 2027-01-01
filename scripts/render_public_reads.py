"""Generate the README site grid from a checked, fixed-size public read report."""

import argparse
from collections import Counter
from html import escape
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from check_read_dashboard import RUNS, validate

GROUPS = {
    "language": "Languages", "web": "Web tools", "infra": "Infrastructure",
    "community": "Community", "standards": "Standards", "science": "Science",
    "education": "Education", "public": "Public services", "world": "International",
    "multilingual": "Multilingual",
}
REPORTS = {
    name: ROOT / "assets" / ("public-reads.svg" if name == "recovery" else f"public-reads-{name}.svg")
    for name, study in RUNS.items() if study.policy == "recover"
}


def render(report):
    rows = report["cases"]
    if Counter(item["group"] for item in rows) != {name: 10 for name in GROUPS}:
        raise ValueError("Expected ten distinct groups of ten sites")
    summary = report["summary"]
    matched, partial = summary["matched"], summary["partial_matches"]
    study = next(run for run in RUNS.values() if run.commit == report["github_sha"])
    policy = "JavaScript on · Recovery enabled"
    if study.development:
        policy = "Development · Recovery enabled"
    elif study.wider:
        policy = f"v{study.version.split()[1]} · Recovery with wider diagnostics"
    clean = "No recorded script issue" if study.wider else "No recorded startup failure"
    missed = len(rows) - matched - partial
    prior = summary["already_in_html"] + summary["partial_already_in_html"]
    caption = f"{prior} of {matched + partial} matched phrases were in the original HTML."
    parts = [f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 940 494" role="img" aria-labelledby="title desc">
<title id="title">Public text retrieval with script recovery enabled</title>
<desc id="desc">Each row contains ten sites in the published order. {matched} clean matches, {partial} partial matches, {missed} missed or unavailable. {caption}</desc>
<style>
text{{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;fill:#fff6e2}}
.small{{font-size:15px;fill:#c2d7d5}}
.eyebrow{{font:600 14px ui-monospace,monospace;letter-spacing:2px;fill:#89ebd1}}
.value{{font-size:46px;font-weight:700;font-variant-numeric:tabular-nums}}
@keyframes observe{{0%{{opacity:.38}}100%{{opacity:1}}}}
@media (prefers-reduced-motion:no-preference){{.sample{{animation:observe .55s ease-out backwards}}}}
</style>
<defs>
  <g id="ok"><circle r="10" fill="#81ead3"/><path d="M-5 0l3.6 3.6L5-3" stroke="#083239" fill="none" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></g>
  <g id="partial"><rect x="-9" y="-9" width="18" height="18" rx="4" fill="#d8bbff"/><path d="M-6 6L6-6" stroke="#35244d" stroke-width="2.5"/></g>
  <g id="miss"><path d="M-6 0h12" stroke="#ffaf65" stroke-width="4.5" stroke-linecap="round"/></g>
</defs>
<rect width="940" height="494" rx="24" fill="#092f35"/>
<text x="36" y="40" class="eyebrow">DASHDOM  /  PUBLIC READS</text>
<text x="904" y="40" class="small" text-anchor="end">{report["finished"][:10]} · {report["github_sha"][:7]}</text>
<text x="36" y="85" font-size="34" font-weight="700">Finding text on 100 sites</text>
<text x="904" y="83" class="small" text-anchor="end">{policy}</text>
<path d="M36 105H904 M36 434H904" stroke="#34585a"/>
<path d="M514 127V412" stroke="#34585a"/>"""]
    for index, (group, label) in enumerate(GROUPS.items()):
        y = 138 + index * 29
        parts.append(f'<text x="36" y="{y + 5}" font-size="16">{label}</text>')
        for x, row in enumerate(item for item in rows if item["group"] == group):
            symbol = {"matched": "ok", "partial_match": "partial"}.get(row["result"], "miss")
            delay = (index * 10 + x) * 14
            parts.append(f'<g class="sample" style="animation-delay:{delay}ms" transform="translate({199 + x * 31} {y})">'
                         f'<title>{escape(row["id"])} · {escape(row["result"].replace("_", " "))}</title>'
                         f'<use href="#{symbol}"/></g>')
    for index, (number, symbol, label, detail) in enumerate([
            (matched, "ok", "Clean matches", clean),
            (partial, "partial", "Partial matches", "Text found despite a script failure"),
            (missed, "miss", "Missed or unavailable", "Kept in the total")]):
        y = 165 + index * 101
        parts.append(f'<use href="#{symbol}" x="551" y="{y}"/>'
                     f'<text class="value" x="578" y="{y + 15}">{number}</text>'
                     f'<text font-size="19" font-weight="600" x="652" y="{y + 5}">{label}</text>'
                     f'<text class="small" x="578" y="{y + 42}">{detail}</text>')
    parts.append(f'<text x="36" y="470" font-size="16">{caption}</text>')
    parts.append('<text x="904" y="470" text-anchor="end" class="small">One mark per site</text>')
    return "\n".join(parts) + "\n</svg>\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--run", choices=REPORTS, help="limit output to a single recorded study")
    args = parser.parse_args()
    for name, path in REPORTS.items():
        if args.run and args.run != name:
            continue
        report = validate(ROOT / f"docs/results/web-reads/{name}.json", "recover")
        content = render(report)
        if args.check:
            if path.read_text(encoding="utf-8") != content:
                raise SystemExit(f"Regenerate {path.name} from {name}.json")
        else:
            path.write_text(content, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
