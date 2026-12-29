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
            f'<path d="M{left} {y}h{values[key] * scale:.2f}" stroke="{color}" stroke-width="16"/>',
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


def render(report):
    rows = report["results"]
    baseline = rows["dashdom"]["block"]["median_ms"]
    order = sorted(LABELS, key=lambda key: rows[key]["block"]["median_ms"])
    rounds = report["measured_blocks"]
    tasks = report["tasks_per_block"]
    peak = max(r["block"]["p95_ms"] for r in rows.values())
    unit = 10 ** math.floor(math.log10(peak / 4))
    tick = math.ceil(peak / 4 / unit * 4) / 4 * unit
    title = f"Time for {tasks} local browser tasks"
    desc = "Median and 95th percentile in milliseconds per warm round on Windows. " + ". ".join(
        f'{LABELS[key]} {rows[key]["block"]["median_ms"]:.1f} and {rows[key]["block"]["p95_ms"]:.1f}, '
        f'DashDOM speedup {rows[key]["block"]["median_ms"] / baseline:.1f}×'
        for key in order
    ) + ". DashDOM used MCP and the other browsers used Playwright. Lower is faster."
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 732" role="img" aria-labelledby="title desc">',
        f'<title id="title">{title}</title>',
        f'<desc id="desc">{escape(desc)}</desc>',
        f'<rect width="1200" height="732" rx="24" fill="{INK}"/>',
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
    add('<path d="M880 87c63 9 84-65 109-38s-40 53-33 20 70 31 118-7" '
        'fill="none" stroke="#88c8bd" stroke-width="2" stroke-dasharray="6 7"/>')
    add('<path fill="#ffbb77" d="M1049 24l93 25-53 8z"/>'
        '<path fill="#ff8c45" d="M1090 56l63-24-85 68z"/>'
        '<path fill="#ffedb9" d="M1090 56l-34 12 14-14 72-5z"/>'
        '<path fill="#d86234" d="M1090 56l-22 44 4-38z"/>')
    version = report["browsers"]["dashdom"]["version"]
    date = report["host"]["recorded_utc"][:10]
    text(44, 45, f"DASHDOM {version}    /    WINDOWS 11    /    {date}",
         18, MINT, 700, spacing=2.5)
    text(42, 101, title, 47, weight=700, spacing=-1.5)
    text(44, 143, f"{rounds} warm rounds per browser   ·   Local pages   ·   Shorter bars mean less time", 24, FADED)

    line(44, 171, 1156, 171, "#38565b", 2)
    text(44, 209, "Browser", 21, weight=700)
    text(LEFT, 209, "Elapsed time in milliseconds", 21, weight=700)
    line(741, 202, 760, 202, MINT, 11)
    text(842, 209, "Median", 21, weight=700, anchor="end")
    dot(891, 202, INK, MINT, 6)
    text(956, 209, "P95", 21, weight=700, anchor="end")
    add('<rect x="975" y="181" width="200" height="410" rx="15" fill="#153f41"/>')
    text(1075, 209, "DashDOM speedup", 20, ORANGE, 700, "middle")

    for i in range(5):
        x = LEFT + i * WIDTH / 4
        line(x, 230, x, 589, "#547a7a", 1.5, 'stroke-dasharray="3 5"' if i else "")
        text(x, 616, f"{tick * i:,.0f}", 20, FADED, anchor="middle")
    for i, key in enumerate(order):
        y = 257 + i * 61
        stats = rows[key]["block"]
        color = ORANGE if key == "dashdom" else MINT
        label = ORANGE if key == "dashdom" else PAPER
        mid, tail = stats["median_ms"], stats["p95_ms"]
        m = LEFT + WIDTH * mid / (4 * tick)
        p = LEFT + WIDTH * tail / (4 * tick)
        add(render_benchmark.icon(key, 38, y - 19, 38))
        text(87, y + 8, LABELS[key], 24, label, 700 if key == "dashdom" else 400, spacing=-.45)
        line(LEFT, y, m, y, color, 13)
        line(m, y, p, y, color, 2.5)
        dot(p, y, INK, color, 5)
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
