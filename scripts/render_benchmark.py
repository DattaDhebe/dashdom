"""Draw the README chart with Python's standard library and the packaged VM report."""

import base64
import json
import math
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs/results/linux-whpx/packaged/report.json"
SKY, CREAM = "#072c36", "#fff2d2"
COLORS = ("#ff9650", "#67e4cf")
START, SPAN = 290, 825


def icon(engine, x, y, size):
    """Embed each local logo so charts also work as standalone README images."""
    folder = ROOT / "docs/icons"
    if engine == "dashdom":
        data = (folder / "dashdom.svg").read_text(encoding="utf-8").encode("utf-8")
        mime = "image/svg+xml"
    else:
        data = (folder / f"{engine}.png").read_bytes()
        mime = "image/png"
    payload = base64.b64encode(data).decode("ascii")
    return (f'<image x="{x}" y="{y}" width="{size}" height="{size}" '
            f'href="data:{mime};base64,{payload}"/>')


def swarm(ratios, gap=15):
    """Keep each measured x and pack vertically at the nearest free tangent."""
    points = []
    for x in sorted(START + SPAN * ratio for ratio in ratios):
        nearby = [(a, b) for a, b in points if x - a < gap]
        offsets = [0]
        for a, b in nearby:
            dy = math.sqrt(gap**2 - (x - a)**2)
            offsets.extend([b + dy, b - dy])
        free = (y for y in offsets if all(
            math.hypot(x - a, y - b) >= gap - 1e-6 for a, b in nearby
        ))
        points.append((x, min(free, key=abs)))
    return points


def render(report):
    trials = report["trials"]
    if not report["accepted"] or len(trials) != 2:
        raise ValueError("Expected two accepted trials")
    blocks = len(trials[0]["paired_block_ratios"])
    tasks = trials[0]["totals"]["dashdom"]["samples"] // blocks
    version = next(row["server"]["version"] for row in report["cold"]
                   if row["engine"] == "lightpanda")
    title = "DashDOM time relative to Lightpanda"
    subtitle = f"{tasks} local MCP tasks in a Linux VM  ·  Each dot is one of {blocks} paired blocks per trial"
    medians = " and ".join(f"{t['median_ratio']:.1%}" for t in trials)
    speedups = " and ".join(f"{1 / t['median_ratio']:.1f}×" for t in trials)
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="600" '
        'viewBox="0 0 1200 600" role="img" aria-labelledby="title desc">',
        f'<title id="title">{title}</title>',
        f'<desc id="desc">{subtitle}. Stars mark median elapsed times of {medians} '
        f'of Lightpanda {escape(version)} on a common scale from 0% to 100%. '
        f'The corresponding DashDOM speedups were {speedups}.</desc>',
        """<style>
@media screen and (prefers-reduced-motion:no-preference) {
  .trace{animation:trace 7s ease-in-out infinite}
  .second{animation-delay:2.25s}
  @keyframes trace{
    0%{stroke-dashoffset:1;opacity:0}
    6%{opacity:.85}
    24%,36%{stroke-dashoffset:0;opacity:.85}
    50%,100%{stroke-dashoffset:0;opacity:0}
  }
}
</style>""",
        f'<rect width="1200" height="600" fill="{SKY}"/>',
        '<path fill="#10424b" d="M0 485l44 49 17-16 36 30 32-16 52 42 46-6 89 24 '
        '72-21 58 12 68-24 145 39 88-29 78 14 80-34 23 13 34-17 25 16 54-43 '
        '48 32 34-14 31 12 46-57v109H0Z"/>',
        '<path fill="#051f2a" d="M0 532l70 40 65-17 43 20 55-6 100 31H0Z'
        'M820 600l137-40 48 13 46-17 67 19 82-46v71Z"/>',
        f'<g font-family="Arial, Liberation Sans, sans-serif" fill="{CREAM}">',
    ]
    add = svg.append

    def text(x, y, label, size, weight=400, anchor="start", color=CREAM, spacing=0):
        add(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" '
            f'text-anchor="{anchor}" letter-spacing="{spacing}">{escape(label)}</text>')

    def star(x, y, size):
        add(f'<path transform="translate({x:.2f} {y}) scale({size})" '
            'd="M0-10Q1-1 9 0Q1 1 0 10Q-1 1-9 0Q-1-1 0-10Z"/>')

    add(icon("dashdom", 53, 25, 54))
    text(121, 67, title, 44, 700, spacing=-1.3)
    text(56, 113, subtitle, 23)
    for x, y, size in [(914, 54, .6), (971, 83, .42), (1041, 46, 1.2), (1137, 79, .8)]:
        star(x, y, size)

    text(950, 158, "Target", 21, 700, "middle")
    add(icon("lightpanda", 1019, 130, 35))
    text(1118, 158, "Lightpanda", 21, 700, "middle")
    for tick in range(0, 101, 20):
        x = START + SPAN * tick // 100
        opacity = ".65" if tick >= 80 else ".16"
        dash = ' stroke-dasharray="3 7"' if tick == 80 else ""
        add(f'<path d="M{x} 174V524" stroke="{CREAM}" stroke-opacity="{opacity}" '
            f'stroke-width="2"{dash}/>')
        text(x, 554, f"{tick}%", 22, 700, "middle")
    add(f'<path d="M{START} 516h{SPAN}" stroke="{CREAM}" stroke-opacity=".55" stroke-width="2"/>')
    text(56, 554, "← Less time", 22, 700)

    for i, trial in enumerate(trials):
        y = 235 + i * 185
        color = COLORS[i]
        ratio = trial["median_ratio"]
        median = START + SPAN * ratio
        text(56, y - 38, f"TRIAL {i+1} MEDIAN", 19, 700, spacing=1.8)
        text(53, y + 26, f"{ratio:.1%}", 66, 700, color=color, spacing=-2)
        text(56, y + 65, f"{1 / ratio:.1f}× speedup", 27, 700, color=color)
        add(f'<path d="M{START} {y}h{SPAN}" stroke="{CREAM}" stroke-opacity=".28" '
            'stroke-dasharray="3 6" stroke-width="2"/>')
        # Trace the measured median from the reference time, then hold it.
        add(f'<path class="trace{" second" if i else ""}" d="M{START+SPAN} {y}H{median:.2f}" '
            f'pathLength="1" opacity="0" stroke="{color}" stroke-width="4" stroke-dasharray="1 1"/>')
        add(f'<path d="M{median:.2f} {y-70}v144" stroke="{CREAM}" stroke-width="2"/>')
        star(median, y - 78, 1.45)
        add(f'<g fill="{color}" stroke="{SKY}" stroke-width="2">')
        for x, offset in swarm(trial["paired_block_ratios"]):
            add(f'<circle cx="{x:.2f}" cy="{y+offset:.2f}" r="7.5"/>')
        add("</g>")
    return "\n".join([*svg, "</g>", "</svg>", ""])


if __name__ == "__main__":
    output = ROOT / "assets/flight-data.svg"
    output.write_text(render(json.loads(REPORT.read_bytes())), encoding="utf-8", newline="\n")
