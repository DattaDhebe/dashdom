"""Render the GitHub comparison from the replayed Windows observations."""

from html import escape
from pathlib import Path
import argparse
import json
import math
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from browser_bench import replay
from browser_memory import replay_memory
import render_benchmark

RESULTS = ROOT / "docs/results/desktop-windows"
MEMORY = ROOT / "docs/results/memory-windows"
CHART = ROOT / "assets/browser-times.svg"
LABELS = {
    "dashdom": "DashDOM",
    "chrome": "Chrome for Testing",
    "edge": "Microsoft Edge",
    "brave": "Brave",
    "firefox": "Firefox (Playwright)",
    "webkit": "WebKit (Playwright)",
}
INK, PAPER, FADED = "#082f35", "#fffaeb", "#b5d2ca"
ORANGE, MINT = "#ff9a54", "#77dacc"
LEFT, WIDTH = 315, 395
COURSE = 365
SLOWDOWN = 5


def panel(title, subtitle, values, unit, difference):
    """A two-browser, zero-based bar chart for the top of the README."""
    names = ("dashdom", "chrome")
    left, width = 250, 158
    scale = width / max(values.values())
    desc = ". ".join(f"{LABELS[k]} {values[k]:,.1f} {unit}" for k in names)
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 560 230" '
        'role="img" aria-labelledby="title desc">',
        f'<title id="title">{title} · DashDOM {difference}</title>',
        f'<desc id="desc">{subtitle}. {desc}.</desc>',
        """<style>
@media screen and (prefers-reduced-motion:no-preference) {
  .sweep{animation:measure 5.5s ease-in-out infinite}
  @keyframes measure{
    0%,9%{transform:scaleX(0)}
    36%,80%{transform:scaleX(1);opacity:1}
    95%,100%{transform:scaleX(1);opacity:0}
  }
}
</style>""",
        f'<rect width="560" height="230" rx="18" fill="{INK}"/>',
        '<g font-family="Arial, Liberation Sans, sans-serif">',
        f'<text x="24" y="48" fill="{PAPER}" font-size="29" font-weight="700">{title}</text>',
        f'<text x="536" y="48" fill="{ORANGE}" font-size="33" font-weight="700" '
        f'text-anchor="end">{difference}</text>',
        f'<text x="25" y="81" fill="{FADED}" font-size="20">{subtitle}</text>',
        '<path d="M25 99H535" stroke="#3a6062" stroke-width="1.5"/>',
        f'<path d="M{left} 113V211" stroke="#83a6a3" stroke-width="1.5"/>',
    ]
    for i in range(1, 5):
        x = left + width * i / 4
        svg.append(f'<path d="M{x} 113V211" stroke="#527477" stroke-dasharray="3 5"/>')
    for i, key in enumerate(names):
        y = 138 + i * 49
        color = MINT if i else ORANGE
        svg.extend([
            render_benchmark.icon(key, 21, y - 15, 30),
            f'<text x="60" y="{y+7}" fill="{PAPER}" font-size="19" '
            f'font-weight="700">{LABELS[key]}</text>',
            f'<g transform="translate({left} {y-8})" fill="{color}">'
            f'<rect width="{values[key] * scale:.2f}" height="16" opacity=".44"/>'
            f'<rect class="sweep" width="{values[key] * scale:.2f}" height="16"/></g>',
            f'<text x="536" y="{y+7}" fill="{color}" font-size="21" font-weight="700" '
            f'text-anchor="end">{values[key]:,.1f} {unit}</text>',
        ])
    return "\n".join([*svg, "</g></svg>", ""])


def highlights(report, memory):
    times = {k: report["results"][k]["block"]["median_ms"] for k in ("dashdom", "chrome")}
    sizes = {k: v / 2**20 for k, v in memory["peak_private_bytes"].items()}
    speedup = times["chrome"] / times["dashdom"]
    saving = 1 - sizes["dashdom"] / sizes["chrome"]
    return {
        "chrome-time.svg": panel("Execution time", "Median per 20-task round", times, "ms",
                                 f"{speedup:.1f}× faster"),
        "chrome-memory.svg": panel("Private memory", "Highest sample after a task", sizes, "MiB",
                                   f"{saving:.1%} less"),
    }


def race_styles(rows):
    """Keep a common start, fixed clock scale and a short hold after the final arrival."""
    lead_ms = 750
    times = {k: stats["block"]["median_ms"] * SLOWDOWN for k, stats in rows.items()}
    cycle_ms = math.ceil(lead_ms + max(times.values()) + 2300)
    start = 100 * lead_ms / cycle_ms
    css = [
        '<style>@media screen and (prefers-reduced-motion:no-preference) {',
        '.still{display:none}.race{display:inline}',
        f'.lane{{animation:reset {cycle_ms}ms linear infinite}}',
        '@keyframes reset{0%,92%{opacity:1}97%,99%{opacity:0}100%{opacity:1}}',
        '.trail{animation:trail 2.1s linear infinite}',
        '@keyframes trail{to{stroke-dashoffset:-52}}',
        '.plane{animation:glide 4s ease-in-out infinite}',
        '@keyframes glide{50%{transform:translate(-12px,7px)}}',
    ]
    for key in LABELS:
        end = start + 100 * times[key] / cycle_ms
        css += [
            f'.run-{key}{{animation:run-{key} {cycle_ms}ms linear infinite}}',
            f'@keyframes run-{key}{{0%,{start:.5f}%{{transform:translateX(0)}}'
            f'{end:.5f}%,100%{{transform:translateX({COURSE}px)}}}}',
            f'.arrive-{key}{{animation:arrive-{key} {cycle_ms}ms ease-out infinite}}',
            f'@keyframes arrive-{key}{{0%,{end:.5f}%{{opacity:0;transform:scale(.6)}}'
            f'{end+1.4:.5f}%{{opacity:.75}}{end+8:.5f}%,100%{{opacity:0;transform:scale(1.4)}}}}',
        ]
    return "\n".join([*css, "}</style>"])


def render(report, *, source_ref=None):
    rows = report["results"]
    baseline = rows["dashdom"]["block"]["median_ms"]
    order = sorted(LABELS, key=lambda key: rows[key]["block"]["median_ms"])
    rounds = report["measured_blocks"]
    tasks = report["tasks_per_block"]
    peak = max(r["block"]["p95_ms"] for r in rows.values())
    unit = 10 ** math.floor(math.log10(peak / 4))
    tick = math.ceil(peak / 4 / unit * 4) / 4 * unit
    title = f"Six browsers, {tasks} local tasks"
    desc = "Median and 95th percentile in milliseconds per warm round on Windows. " + ". ".join(
        f'{LABELS[key]} {rows[key]["block"]["median_ms"]:.1f} and {rows[key]["block"]["p95_ms"]:.1f}, '
        f'DashDOM speedup {rows[key]["block"]["median_ms"] / baseline:.1f}×'
        for key in order
    ) + f". The replay stretches each median by a factor of {SLOWDOWN}. DashDOM used MCP and the other browsers used Playwright."
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 732" role="img" aria-labelledby="title desc">',
        f'<title id="title">{title}</title>',
        f'<desc id="desc">{escape(desc)}</desc>',
        race_styles(rows),
        f"""<defs>
<linearGradient id="sunrise">
  <stop stop-color="#10444a"/><stop offset="1" stop-color="{INK}"/>
</linearGradient>
<linearGradient id="wake">
  <stop stop-color="{MINT}" stop-opacity=".14"/><stop offset="1" stop-color="{MINT}"/>
</linearGradient>
<linearGradient id="swift">
  <stop stop-color="{ORANGE}" stop-opacity=".33"/><stop offset="1" stop-color="{ORANGE}"/>
</linearGradient>
<clipPath id="track"><rect width="{COURSE}" height="8" y="-4"/></clipPath>
<pattern id="flag" width="14" height="14" patternUnits="userSpaceOnUse">
  <path d="M0 0h7v7H0zM7 7h7v7H7z" fill="{FADED}"/>
</pattern>
</defs>""",
        f'<rect width="1200" height="732" rx="24" fill="{INK}"/>',
        '<path d="M0 24Q0 0 24 0H1176Q1200 0 1200 24V171H0Z" fill="url(#sunrise)"/>',
        '<g font-family="Arial, Liberation Sans, sans-serif">',
    ]
    add = parts.append

    def text(x, y, string, size, color=PAPER, weight=400, anchor="start", spacing=0):
        add(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" font-weight="{weight}" '
            f'text-anchor="{anchor}" letter-spacing="{spacing}">{escape(string)}</text>')

    def line(x1, y1, x2, y2, color, width=1, extra=""):
        add(f'<path d="M{x1:.2f} {y1}L{x2:.2f} {y2}" stroke="{color}" stroke-width="{width}" {extra}/>')

    def dot(x, y, fill, stroke, radius=7):
        add(f'<circle cx="{x:.2f}" cy="{y}" r="{radius}" fill="{fill}" stroke="{stroke}" stroke-width="3"/>')

    # A folded paper swift at the end of a short flight path.
    add('<path class="trail" d="M880 87c63 9 84-65 109-38s-40 53-33 20 70 31 118-7" '
        'fill="none" stroke="#88c8bd" stroke-width="2" stroke-dasharray="6 7"/>')
    add('<g class="plane"><path fill="#ffbb77" d="M1049 24l93 25-53 8z"/>'
        '<path fill="#ff8c45" d="M1090 56l63-24-85 68z"/>'
        '<path fill="#ffedb9" d="M1090 56l-34 12 14-14 72-5z"/>'
        '<path fill="#d86234" d="M1090 56l-22 44 4-38z"/></g>')
    version = source_ref or report["browsers"]["dashdom"]["version"]
    date = report["host"]["recorded_utc"][:10]
    text(44, 45, f"DASHDOM {version}    /    WINDOWS 11    /    {date}",
         18, MINT, 700, spacing=2.5)
    text(42, 101, title, 47, weight=700, spacing=-1.5)
    add('<g class="still">')
    text(44, 143, f"{rounds} warm rounds per browser   ·   Shorter bars mean less time", 24, FADED)
    add('</g><g class="race" display="none">')
    text(44, 143, f"Median finish times at {1 / SLOWDOWN:g}× speed   ·   {rounds} warm rounds per browser", 24, FADED)
    text(LEFT, 209, "Start", 21, FADED, 700, "middle")
    text(LEFT + COURSE, 209, "Finish", 21, FADED, 700, "middle")
    add(f'<rect x="{LEFT + COURSE - 7}" y="227" width="14" height="362" fill="url(#flag)" opacity=".45"/>')
    text(44, 616, "P95 is the time by which 95% of rounds finished.", 21, FADED)
    add('</g>')

    line(44, 171, 1156, 171, "#38565b", 2)
    text(44, 209, "Browser", 21, weight=700)
    add('<g class="still">')
    text(LEFT, 209, "Elapsed time in milliseconds", 21, weight=700)
    line(741, 202, 760, 202, MINT, 11)
    dot(891, 202, INK, MINT, 6)
    add('</g><g class="race" display="none">')
    text(842, 209, "Median (ms)", 18, weight=700, anchor="end")
    text(956, 209, "P95 (ms)", 18, weight=700, anchor="end")
    add('</g><g class="still">')
    text(842, 209, "Median", 21, weight=700, anchor="end")
    text(956, 209, "P95", 21, weight=700, anchor="end")
    add('</g>')
    add('<rect x="975" y="181" width="200" height="410" rx="15" fill="#153f41"/>')
    text(1075, 209, "DashDOM speedup", 20, ORANGE, 700, "middle")

    add('<g class="still">')
    for i in range(5):
        x = LEFT + i * WIDTH / 4
        line(x, 230, x, 589, "#547a7a", 1.5, 'stroke-dasharray="3 5"' if i else "")
        text(x, 616, f"{tick * i:,.0f}", 20, FADED, anchor="middle")
    add('</g>')
    for i, key in enumerate(order):
        y = 257 + i * 61
        stats = rows[key]["block"]
        color = ORANGE if key == "dashdom" else MINT
        label = ORANGE if key == "dashdom" else PAPER
        mid, tail = stats["median_ms"], stats["p95_ms"]
        m = LEFT + WIDTH * mid / (4 * tick)
        p = LEFT + WIDTH * tail / (4 * tick)
        # The same logo anchors a static time plot or travels on a shared course.
        add(f'<defs><g id="logo-{key}">{render_benchmark.icon(key, -20, -20, 40)}</g></defs>')
        add('<g class="still">')
        add(f'<use href="#logo-{key}" x="58" y="{y}"/>')
        text(87, y + 8, LABELS[key], 24, label, 700 if key == "dashdom" else 400, spacing=-.45)
        line(LEFT, y, m, y, color, 13)
        line(m, y, p, y, color, 2.5)
        dot(p, y, INK, color, 5)
        add('</g><g class="race" display="none">')
        text(44, y + 8, LABELS[key], 25, label, 700 if key == "dashdom" else 400, spacing=-.5)
        gradient = "swift" if key == "dashdom" else "wake"
        add(f'<g transform="translate({LEFT} {y})">'
            f'<path d="M0 0h{COURSE}" fill="none" stroke="#507578" stroke-width="3" stroke-dasharray="4 8"/>'
            '<g class="lane"><g clip-path="url(#track)">'
            f'<rect class="run-{key}" x="-{COURSE}" y="-4" width="{COURSE}" height="8" fill="url(#{gradient})"/>'
            f'</g><g class="run-{key}">'
            f'<circle class="arrive-{key}" r="24" fill="none" stroke="{color}" stroke-width="3" opacity="0"/>'
            f'<circle r="23" fill="{INK}"/><use href="#logo-{key}"/>'
            '</g></g></g></g>')
        text(842, y + 9, f"{mid:,.1f}", 26, label, 700, "end")
        text(956, y + 9, f"{tail:,.1f}", 25, label, 400, "end")
        text(1075, y + 10, f"{mid / baseline:.1f}×", 32,
             FADED if key == "dashdom" else ORANGE, 700, "middle")

    text(1075, 616, "Based on medians", 18, FADED, anchor="middle")
    line(44, 636, 1156, 636, "#38565b", 2)
    text(44, 675, f"Every browser completed {rounds * tasks:,} of {rounds * tasks:,} tasks correctly.",
         24, PAPER, 700)
    text(44, 709, "DashDOM used MCP. The other five used Playwright. Startup time is excluded.", 22, FADED)
    parts.append("</g></svg>\n")
    return "\n".join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = replay(RESULTS)
    if json.loads((RESULTS / "report.json").read_bytes()) != report:
        raise SystemExit("Saved report differs from the raw benchmark")
    memory = replay_memory(MEMORY)
    if json.loads((MEMORY / "report.json").read_bytes()) != memory:
        raise SystemExit("Memory report differs from the raw samples")
    charts = highlights(report, memory)
    charts[CHART.name] = render(report)
    charts["flight-data.svg"] = render_benchmark.render(json.loads(render_benchmark.REPORT.read_bytes()))
    for name, svg in charts.items():
        path = CHART.parent / name
        if args.check:
            if path.read_text(encoding="utf-8") != svg:
                raise SystemExit(f"README chart is stale: {name}")
        else:
            path.write_text(svg, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
