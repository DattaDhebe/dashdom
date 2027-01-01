"""Draw the README comparison from the four verified local framework reports."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_angular_http
import check_lit
from render_benchmark import icon

RESULTS = ROOT / "docs/results/framework-clients"
CHART = ROOT / "assets/framework-clients.svg"


def comparison(angular, lit):
    check_angular_http.verify(*angular)
    check_lit.verify(*lit)
    # Each column must represent the same executable across both fixtures.
    for http, template in zip(angular, lit, strict=True):
        for engine in http["checks"].keys() & template["checks"].keys():
            version = template["checks"][engine]["render"]["version"]
            if (http["binary_sha256"][engine] != template["binary_sha256"][engine]
                    or http["versions"][engine].removeprefix("dashdom ") != version):
                raise ValueError(f"The {engine} builds differ between frameworks")

    rows = []
    for reports, name, label in (
        (angular, "plain", "Direct fetch"),
        (angular, "xhr", "HttpClient · XHR"),
        (angular, "fetch", "HttpClient · Fetch"),
        (lit, "render", "Render text"),
        (lit, "click", "Add seat on click"),
    ):
        before, after = reports
        rows.append((label, before["checks"]["dashdom"][name]["passed"],
                     after["checks"]["dashdom"][name]["passed"], before["checks"]["chrome"][name]["passed"]))
    return rows, angular[0]["versions"]["chrome"].split(".")[0]


def render(angular, lit):
    rows, chrome = comparison(angular, lit)
    _, baseline, updated, control = zip(*rows)
    before, after, reference = (f"{sum(column)}/{len(rows)}" for column in (baseline, updated, control))
    gained = ", ".join(label for label, old, new, _ in rows if new and not old)
    parts = [f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 860 412" role="img" aria-labelledby="title desc">
<title id="title">Local framework workflows passed</title>
<desc id="desc">DashDOM passed {before} before and {after} after. Chrome {chrome} passed {reference}.
Checks indicate a pass and crosses indicate a failure. The Angular tests read a timetable.
The Lit tests render text and update a seat count. New passes include {gained}.</desc>
<style>
:root{{--paper:#faf6eb;--ink:#0b343a;--muted:#436265;--rule:#c2d1cb;--accent:#067164;
       --focus:#d9eee3;--mark:#fffdf5;--miss:#a53e15;--route:#799f98;--signal:#db661b}}
@media (prefers-color-scheme:dark){{
  :root{{--paper:#092f35;--ink:#fff6e2;--muted:#c1d9d4;--rule:#355a5d;--accent:#81ead3;
         --focus:#13484a;--mark:#083239;--miss:#ffaf65;--route:#70a59e;--signal:#ffb86b}}
}}
text{{font:30px Arial,"Liberation Sans",sans-serif;fill:var(--ink);font-variant-numeric:tabular-nums}}
.heading{{font-weight:700;font-size:36px}}
.label{{font-weight:700;font-size:28px;fill:var(--muted)}}
.score{{font-size:48px;font-weight:700;text-anchor:middle}}
.accent{{fill:var(--accent)}}
@media screen and (prefers-reduced-motion:no-preference){{
  .signal{{animation:advance 6s ease-in-out infinite}}
  @keyframes advance{{
    0%,35%,100%{{opacity:0}}
    4%,24%{{opacity:1}}
    0%,4%{{transform:translateX(0)}}
    24%,100%{{transform:translateX(87px)}}
  }}
}}
</style>
<defs>
  <g id="pass">
    <circle r="18" fill="var(--accent)"/>
    <path d="M-8 0l5 5 11-11" fill="none" stroke="var(--mark)" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>
  </g>
  <path id="fail" d="M-9-9L9 9M9-9L-9 9" stroke="var(--miss)" stroke-linecap="round" stroke-width="5.5"/>
</defs>
<rect width="860" height="412" rx="24" fill="var(--paper)"/>
<rect x="515" y="12" width="120" height="388" rx="18" fill="var(--focus)"/>
<path d="M26 114H834M26 288H834" stroke="var(--rule)" stroke-width="2"/>
{icon("dashdom", 26, 14, 48)}
<text class="label" x="84" y="49">DashDOM</text>
<text class="heading" x="26" y="94">Local workflows</text>
<text class="label" x="435" y="49" text-anchor="middle">Before</text>
<text class="label accent" x="575" y="49" text-anchor="middle">After</text>
{icon("chrome", 646, 22, 32)}
<text class="label" x="686" y="49" style="font-size:26px">Chrome {chrome}</text>
<text class="score" x="435" y="98">{before}</text>
<text class="score accent" x="575" y="98">{after}</text>
<text class="score" x="742" y="98">{reference}</text>
<text class="label" x="26" y="210">Angular</text>
<text class="label" x="26" y="353">Lit</text>
<path d="M156 146q-10 0-10 10v90q0 10 10 10M156 318q-10 0-10 10v34q0 10 10 10" fill="none" stroke="var(--route)" stroke-width="3"/>"""]
    for index, ((label, old, new, control), y) in enumerate(zip(rows, (146, 201, 256, 318, 372), strict=True)):
        parts.append(f'<g transform="translate(0 {y})">\n  <text x="171" y="10">{label}</text>')
        if new and not old:
            parts.append(f"""  <g transform="translate(462 0)" aria-hidden="true">
    <path d="M0 0H85M78-7L85 0 78 7" stroke="var(--route)" stroke-width="3" stroke-linecap="round" fill="none"/>
    <circle class="signal" style="animation-delay:{index * 475}ms" opacity="0" r="6" fill="var(--signal)"/>
  </g>""")
        for x, passed in ((435, old), (575, new), (742, control)):
            symbol = "pass" if passed else "fail"
            parts.append(f'  <use href="#{symbol}" x="{x}"/>')
        parts.append("</g>")
    return "\n".join(parts) + "\n</svg>\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify the recorded chart without writing it")
    args = parser.parse_args()

    def reports(name):
        return [json.loads((RESULTS / f"{name}-{stage}.json").read_bytes()) for stage in ("before", "after")]

    try:
        chart = render(reports("angular"), reports("lit"))
        if args.check:
            if CHART.read_text(encoding="utf-8") != chart:
                parser.error("Regenerate assets/framework-clients.svg with scripts/render_framework_clients.py")
        else:
            CHART.write_text(chart, encoding="utf-8", newline="\n")
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
