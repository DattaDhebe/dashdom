"""Draw the measured changes in the 12 local shadow-tree cases for GitHub."""
import argparse
import json
from pathlib import Path
import sys
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks/compat"))
from web_api import compare

FOLDER = ROOT / "docs/results/declarative-shadow"
CASES = {
    "booking": "Booking button", "scope": "Scoped selectors",
    "slots": "Slot reassignment", "nested": "Nested roots",
    "closed": "Closed root", "reuse": "Reuse on attach",
    "first-valid": "First valid template", "connectivity": "Remove and reinsert",
    "hydration": "Update server data", "upgrade": "Upgrade a child",
    "inner-html": "Inert innerHTML", "invalid-host": "Invalid parent",
}


def draw():
    old, new = (json.loads((FOLDER / f"{stage}.json").read_bytes()) for stage in ("before", "after"))
    delta = compare(old, new, "declarative")
    if delta["outstanding"] or {row["id"] for row in new["cases"]} != {"declarative-" + k for k in CASES}:
        raise ValueError("Review the labels and target outcomes")
    counts = [delta[k] for k in ("before", "after")]
    total = delta["selected"]
    chart = [f"""<svg xmlns="http://www.w3.org/2000/svg" width="920" height="466" viewBox="0 0 920 466" role="img" aria-labelledby="title desc">
<title id="title">Declarative Shadow DOM · DashDOM passed {counts[0]} of {total} before and {counts[1]} after</title>
<desc id="desc">Each row compares two Windows development builds. A cross marks a mismatch and a check marks a pass. Chrome, Edge and Firefox passed all {total} local cases in both runs.</desc>
<style>
svg{{--bg:#f4f8f8;--ink:#102d38;--muted:#405d6a;--track:#b8cdd2;--pass:#00694e;--miss:#a7441b;--flow:#007b89}}
@media(prefers-color-scheme:dark){{svg{{--bg:#102431;--ink:#f2f9fb;--muted:#b8ced7;--track:#416374;--pass:#6be6bb;--miss:#ffaf82;--flow:#5bdded}}}}
text{{font:21px Arial,sans-serif;fill:var(--ink);font-variant-numeric:tabular-nums}}
.head{{font-size:33px;font-weight:bold}}.small{{font-size:18px;fill:var(--muted)}}.score{{font-size:38px;font-weight:bold}}
.track{{stroke:var(--track);stroke-width:2;fill:none}}.flow{{opacity:0;fill:var(--flow)}}
@media(prefers-reduced-motion:no-preference){{.flow{{animation:run 6s ease-in-out infinite;animation-delay:var(--delay)}}}}
@keyframes run{{0%{{opacity:0}}4%{{opacity:1}}20%{{transform:translateX(72px);opacity:1}}25%,100%{{transform:translateX(72px);opacity:0}}}}
</style>
<defs>
<g id="pass"><circle r="13" fill="var(--pass)"/><path d="M-6 0l4 4 8-9" fill="none" stroke="var(--bg)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></g>
<g id="miss" stroke="var(--miss)" stroke-linecap="round" fill="none"><circle r="12" stroke-width="2"/><path d="M-4-4l8 8m0-8l-8 8" stroke-width="2.8"/></g>
</defs>
<rect width="920" height="466" rx="18" fill="var(--bg)"/>
<text x="30" y="50" class="head">Declarative Shadow DOM</text>
<text x="31" y="81" class="small">Local checks on Windows · {len(delta["gained"])} more passed</text>
<text x="638" y="63" class="score" text-anchor="middle">{counts[0]}/{total}</text>
<path d="M699 50h55l-9-9m9 9-9 9" fill="none" stroke="var(--muted)" stroke-width="3"/>
<text x="824" y="63" class="score" text-anchor="middle" style="fill:var(--pass)">{counts[1]}/{total}</text>
<path class="track" d="M30 102H890M460 122V389M30 407H890"/>"""]
    for i, (key, label) in enumerate(CASES.items()):
        x, y = 32 + (i // 6) * 460, 168 + (i % 6) * 41
        if i % 6 == 0:
            chart.append(f'<text x="{x}" y="134" class="small">Test</text>')
            for offset, build in [(254, "95a9638"), (366, "c5110e6")]:
                chart.append(f'<text x="{x+offset}" y="134" class="small" text-anchor="middle">{build}</text>')
        changed = "declarative-" + key in delta["gained"]
        old_mark = "miss" if changed else "pass"
        chart.append(f'<g transform="translate({x} {y})"><text y="7">{label}</text>'
                     f'<path d="M274 0H346" class="track"/><use href="#{old_mark}" x="254"/>'
                     '<use href="#pass" x="366"/>')
        if changed:
            chart.append(f'<circle class="flow" cx="274" r="4" style="--delay:{i*.25:.2f}s"/>')
        chart.append('</g>')
    chart.append(f'<text x="30" y="444" class="small">Chrome, Edge and Firefox passed all {total} cases in both runs.</text>')
    chart.append('<use href="#miss" x="696" y="437"/><text x="718" y="444" class="small">Miss</text>'
                 '<use href="#pass" x="809" y="437"/><text x="831" y="444" class="small">Pass</text></svg>')
    source = "\n".join(chart) + "\n"
    ElementTree.fromstring(source)
    return source


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    path = FOLDER / "cases.svg"
    if parser.parse_args().check:
        if path.read_text(encoding="utf-8") != draw():
            parser.error("Run scripts/render_shadow.py to refresh the chart")
    else:
        path.write_text(draw(), encoding="utf-8", newline="\n")
