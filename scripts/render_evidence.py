"""Rebuild the GitHub README figures from checked-in browser results."""

import argparse
from html import escape
import json
from math import hypot
from pathlib import Path
import sys
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "docs/results"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "benchmarks/compat"))
from render_benchmark import icon
from score import digest, score
from workflows import FORMAT, summarize

INK, SECONDARY, PAPER = "#0b343a", "#436265", "#faf6eb"
GREEN, LIGHT, GOLD = "#067164", "#ddede4", "#faac60"


def read(path):
    return json.loads((RESULTS / path).read_bytes())


class Figure:
    def __init__(self, height, label, title, description):
        self.parts = [
            f'<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title desc" viewBox="0 0 1080 {height}">',
            f'<title id="title">{escape(title)}</title><desc id="desc">{escape(description)}</desc>',
            '<g font-family="Arial, Liberation Sans, sans-serif" style="font-variant-numeric:tabular-nums">',
        ]
        self.rect(0, 0, 1080, height, PAPER, 24)
        self.rect(36, 31, 12, 12, GREEN, 3)
        self.text(60, 44, label.upper(), 19, GREEN, bold=True)
        self.text(34, 96, title, 39, bold=True)

    def rect(self, x, y, width, height, color, radius=0):
        self.parts.append(f'<rect x="{x:g}" y="{y:g}" width="{width:g}" height="{height:g}" '
                          f'rx="{radius:g}" fill="{color}"/>')

    def text(self, x, y, label, size=23, color=INK, anchor="start", bold=False):
        self.parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
                          f'text-anchor="{anchor}" font-weight="{700 if bold else 400}">{escape(str(label))}</text>')

    def motion(self, css):
        # Only accent marks animate. The base drawing also serves as the print
        # and reduced-motion view, including when a host strips embedded CSS.
        self.parts.insert(2, '<style>\n@media screen and (prefers-reduced-motion:no-preference) {\n'
                          + css.strip() + '\n}\n</style>')

    def svg(self):
        svg = "\n".join(self.parts + ["</g></svg>", ""])
        ElementTree.fromstring(svg)
        return svg


def efficiency():
    data = read("v1.0.0/workflow.json")
    before, after = data["compact"], data["workflow"]
    benchmark = read("desktop-windows/report.json")
    if (before["tasks"] != after["tasks"]
            or data["workload_sha256"] != benchmark["host"]["workload"]
            or data["binary_sha256"] != benchmark["browsers"]["dashdom"]["sha256"]):
        raise ValueError("Expected matched extraction tasks on the benchmarked build")
    chart = Figure(362, "DashDOM 1.0.0    /    Windows    /    MCP",
                   f'{after["tasks"]:,} extractions with fewer round trips',
                   "Compact navigation plus extraction compared with one-call workflows. "
                   "Both modes returned the same answers. Bars start at zero within each measure.")
    chart.motion("""
    .measure { animation: measure 7.6s ease-in-out var(--delay) infinite }
    .saving { animation: saving 7.6s ease-in-out var(--delay) infinite }
    @keyframes measure {
        0%, 6% { opacity:0; transform:translate(0,-15px) }
        13% { opacity:1; transform:translate(0,0) }
        32% { transform:translate(var(--distance),0) }
        39%, 49% { opacity:1; transform:translate(var(--distance),15px) }
        56%, 100% { opacity:0; transform:translate(var(--distance),15px) }
    }
    @keyframes saving {
        0%, 13% { opacity:0; transform:scaleX(0) }
        32%, 49% { opacity:1; transform:scaleX(1) }
        60%, 100% { opacity:0; transform:scaleX(1) }
    }
    """)
    for i, (key, name) in enumerate([("calls", "Tool calls"), ("reply_bytes", "Reply bytes")]):
        x = 36 + i * 526
        base, result = before[key], after[key]
        chart.text(x, 153, name, 26, bold=True)
        chart.text(x + 480, 153, f"{1 - result / base:.1%} fewer".replace(".0%", "%"),
                   26, GREEN, "end", True)
        for j, (method, count) in enumerate([("Compact", base), ("Workflow", result)]):
            y = 200 + 50 * j
            chart.text(x, y, method, 23)
            chart.rect(x + 121, y - 18, 240 * count / base, 20, SECONDARY if not j else GREEN, 4)
            chart.text(x + 480, y, f"{count:,}", 25, INK, "end", True)
        # Trace only the saved distance, using the actual two bar endpoints.
        end, saved = x + 361, 240 * (base - result) / base
        chart.parts.append(f'''<g aria-hidden="true" transform="translate({end} 217)"
   style="--distance:{-saved:g}px;--delay:{i * 1.2:g}s">
  <path d="M0 -11V0H{-saved:g}V11" fill="none" stroke="#7b9894" stroke-width="2"/>
  <g class="saving" opacity="0">
    <path d="M0 0H{-saved:g}" stroke="{GOLD}" stroke-width="13" opacity=".35"/>
    <path d="M0 0H{-saved:g}" stroke="#c16629" stroke-width="3"/>
  </g>
  <g class="measure" opacity="0">
    <circle r="10" fill="{GOLD}" opacity=".32"/>
    <circle r="5" fill="{GOLD}" stroke="{INK}" stroke-width="2.5"/>
  </g>
</g>''')
    chart.rect(36, 287, 1008, 2, "#cdded7")
    chart.text(36, 330, "The workflow loads the page and extracts the same answers in one call.", 24, SECONDARY)
    return chart.svg()


def interactions():
    release, source = [read(f"interactions/{name}.json") for name in ("release", "source")]
    tasks = {"booking.html": "Confirm a seat", "challenges.html": "Switch tasks",
             "template-list.html": "Book from a template"}
    for report in (release, source):
        cases, versions = report["cases"], report["versions"]
        if (report["format"] != FORMAT or report["mode"] != "project_demo"
                or report["public_corpus_credit"] != 0 or not digest(report["dashdom_sha256"])
                or set(versions) != {"dashdom", "chrome", "edge", "firefox"}
                or not all(versions.values()) or [r["id"] for r in cases] != list(tasks)
                or any(not digest(r["sha256"]) or set(r["engines"]) != set(versions) for r in cases)
                or summarize(cases, versions, project=True) != report["summary"]):
            raise ValueError("Unexpected local task suite")
    if ([r["sha256"] for r in release["cases"]] != [r["sha256"] for r in source["cases"]]
            or release["versions"] != source["versions"]
            or release["dashdom_sha256"] == source["dashdom_sha256"]
            or release["dashdom_sha256"] != read("v1.0.0/workflow.json")["binary_sha256"]):
        raise ValueError("Inconsistent workflow inputs")
    chart = Figure(478, "Local pages    /    JavaScript enabled    /    " + source["started_utc"][:10],
                   "Three browser interactions",
                   "DashDOM release and source build on the same three local pages. "
                   "The reference columns show the paired source run. No public sites are scored.")
    chart.motion("""
    .row { animation: compare 9s ease-in-out infinite }
    .arrow { animation: advance 9s ease-in-out infinite }
    .improved { animation: confirm 9s ease-out infinite }
    @keyframes compare {
        0% { opacity:0; transform:translateY(0) }
        5%, 17% { opacity:1; transform:translateY(0) }
        24%, 36% { transform:translateY(59px) }
        43%, 72% { opacity:1; transform:translateY(118px) }
        80%, 100% { opacity:0; transform:translateY(118px) }
    }
    @keyframes advance {
        0%, 44% { opacity:0; transform:translateX(-6px) }
        48% { opacity:1 }
        56% { opacity:1; transform:translateX(29px) }
        60%, 100% { opacity:0; transform:translateX(29px) }
    }
    @keyframes confirm {
        0%, 55% { opacity:0; stroke-dashoffset:100 }
        56% { opacity:1 }
        67%, 75% { opacity:1; stroke-dashoffset:0 }
        84%, 100% { opacity:0; stroke-dashoffset:0 }
    }
    """)
    chart.rect(445, 117, 148, 293, LIGHT, 16)
    chart.parts.append(f'''<g class="row" aria-hidden="true" opacity="0">
  <rect x="13" y="208" width="1047" height="53" rx="14" fill="{GREEN}" opacity=".09"/>
  <rect x="15" y="216" width="6" height="37" rx="3" fill="{GREEN}"/>
  <rect x="1049" y="216" width="6" height="37" rx="3" fill="{GREEN}"/>
</g>''')
    for i, task in enumerate(tasks.values()):
        chart.text(36, 244 + 59 * i, task, 24, bold=True)
        if (release["cases"][i]["engines"]["dashdom"] != "pass"
                and source["cases"][i]["engines"]["dashdom"] == "pass"):
            # A fixed arrow identifies an improvement even in still images.
            chart.parts.append(f'''<g aria-hidden="true" transform="translate(429 {234.5 + 59 * i:g})">
  <path d="M0 0H29M22 -7L29 0 22 7" stroke="{GREEN}" fill="none" stroke-width="3"
        stroke-linejoin="round" stroke-linecap="round"/>
  <circle class="arrow" opacity="0" cx="0" cy="0" r="6" fill="{GOLD}" stroke="{INK}" stroke-width="2"/>
  <path class="improved" opacity="0" d="M32 0a25 25 0 0 1 25 -25h66a25 25 0 0 1 0 50H57A25 25 0 0 1 32 0"
        pathLength="100" stroke-dasharray="100 100" stroke="{GREEN}" stroke-width="3.5"
        stroke-linecap="round" fill="none"/>
</g>''')
    for i, (key, name) in enumerate([("dashdom", "v1.0.0"), ("dashdom", "Source"),
                                     ("chrome", "Chrome"), ("edge", "Edge"), ("firefox", "Firefox")]):
        report = source if i else release
        x = 369 + 150 * i
        chart.parts.append(icon(key, x - 19, 129, 38))
        chart.text(x, 195, name, 23, GREEN if i == 1 else INK, "middle", True)
        for j, row in enumerate(report["cases"]):
            passed = row["engines"][key] == "pass"
            y = 244 + 59 * j
            chart.rect(x - 52, y - 29, 104, 39, GREEN if passed else "#9c411d", 19)
            chart.text(x, y - 2, "Pass" if passed else "Fail", 22, "#ffffff", "middle", True)
    chart.text(36, 446, "Both builds used the same three pages and expected answers.", 23, SECONDARY)
    return chart.svg()


def public_pages():
    rows = []
    audits = {version: read(f"v{version}/first.json") for version in ("0.9.0", "1.0.0")}
    latest = audits["1.0.0"]
    if latest["dashdom_sha256"] != read("v1.0.0/workflow.json")["binary_sha256"]:
        raise ValueError("Unexpected DashDOM build for the latest audit")
    for version, raw in audits.items():
        result = score(raw)
        if (result["selected"] != 100 or result["attempted"] != 100 or result["carried_forward"]
                or raw["versions"]["dashdom"] != "dashdom " + version):
            raise ValueError("A full first-attempt public corpus is required")
        for label, field in (("Original", "frozen"), ("Reviewed", "reviewed")):
            passed = result[field]["engines"]["dashdom"]["passed"]
            rows.append((version, label, passed, result["available"] - passed, 100 - result["available"]))
    chart = Figure(486, "Public HTML    /    Scripts disabled    /    " + latest["started_utc"][:10],
                   "Static extraction across 100 sites",
                   "Results for two versions, scored against original and reviewed expectations. "
                   "Unavailable sources stay in the denominator. Page bytes can change between runs.")
    chart.motion("""
    .trace, .head { animation: follow 8.4s ease-in-out var(--delay) infinite }
    @keyframes follow {
        0% { opacity:0; stroke-dashoffset:0 }
        5% { opacity:1 }
        22%, 26% { stroke-dashoffset:var(--boundary) }
        40%, 46% { opacity:1; stroke-dashoffset:-100 }
        51%, 100% { opacity:0; stroke-dashoffset:-100 }
    }
    """)
    for x, label in [(36, "Build"), (175, "Checks"), (765, "Pass"), (878, "Miss"), (1040, "Unavailable")]:
        chart.text(x, 155, label, 21, SECONDARY, "start" if x < 300 else "end", True)
    left, unit = 301, 3.85
    for count in (0, 25, 50, 75, 100):
        x = left + count * unit
        chart.text(x, 155, count, 18, SECONDARY, "middle")
        chart.rect(x - 0.8, 161, 1.6, 10, "#91aca5")
    for i, (version, label, passed, missed, unavailable) in enumerate(rows):
        y = 205 + 53 * i + (14 if i > 1 else 0)
        if i % 2 == 0:
            chart.text(36, y, "v" + version, 26, INK, bold=True)
        chart.text(175, y, label, 23)
        x = left
        for count, color, column in ((passed, GREEN, 765), (missed, GOLD, 878), (unavailable, "#b8c9c6", 1040)):
            chart.rect(x, y - 21, count * unit, 24, color)
            x += count * unit
            chart.text(column, y, count, 27, GREEN if column == 765 else INK, "end", True)
        if i % 2 == 1:
            # Follow the original pass span, then track just its boundary to
            # the reviewed count for that same run. No segment changes size.
            original = left + rows[i - 1][2] * unit
            reviewed = left + passed * unit
            trace = f"M{left + 5} 0H{original:g}V16L{reviewed:g} 33"
            length = original - left - 5 + 16 + hypot(reviewed - original, 17)
            boundary = -100 * (original - left - 5) / length
            chart.parts.append(f'''<g aria-hidden="true" transform="translate(0 {y - 62})"
   style="--boundary:{boundary:g};--delay:{(i - 1) * 1.65:g}s" fill="none" stroke-linecap="round">
  <path d="M{original:g} 14V16L{reviewed:g} 33V39" stroke="{GREEN}" stroke-width="2.5"/>
  <path d="{trace}" class="trace" opacity="0" pathLength="100" stroke="#a1f6cc"
        stroke-width="5" stroke-linecap="butt" stroke-dasharray="0 110 10 0"/>
  <path d="{trace}" class="head" opacity="0" pathLength="100" stroke="{INK}"
        stroke-width="15" stroke-dasharray=".01 120"/>
  <path d="{trace}" class="head" opacity="0" pathLength="100" stroke="#fff1b3"
        stroke-width="9" stroke-dasharray=".01 120"/>
</g>''')
    for x, label, color in [(36, "Pass", GREEN), (165, "Miss", GOLD), (288, "Unavailable", "#b8c9c6")]:
        chart.rect(x, 413, 21, 21, color, 4)
        chart.text(x + 32, 432, label, 22)
    chart.text(1040, 432, "Each bar includes all 100 sites.", 23, SECONDARY, "end")
    return chart.svg()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for name, render in (("workflow-cost", efficiency), ("interactions", interactions), ("public-pages", public_pages)):
        path = ROOT / "assets" / (name + ".svg")
        svg = render()
        if args.check:
            if path.read_text(encoding="utf-8") != svg:
                raise SystemExit(f"Stale chart: {path.name}")
        else:
            path.write_text(svg, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
