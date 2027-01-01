"""Check the two ten-tab development comparisons and render their paired intervals."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_startup import check_saved, require

FOLDER = Path(__file__).resolve().parents[1] / "docs/results/runtime-pools"
BASE = "c2751da1eab8e76f4f51ab90fc8664fc6606c6fa1241e9362224d8e7d81ef939"
POOL = "7f2fa85d2414f0ec56a3ef228ac41f5cf2889547d8b9f74ca8f6a881146a7328"
INDEXED = "8abd7aa09ac1558f3cc4a215d1ec7192b1fede207492b826786a47e67cb79dcf"
TRIALS = (("standard", "Standard"), ("standard-repeat", "Repeat"),
          ("dense", "Large DOM"), ("dense-repeat", "Repeat"))


def comparisons():
    for name, label in TRIALS:
        for path, candidate in [(FOLDER / "pool-only", POOL), (FOLDER, INDEXED)]:
            pins = dict(baseline=BASE, candidate=candidate)
            report = check_saved(path / name, pins, dense=name.startswith("dense"))
            require(report["run"]["architecture"] == "AMD64" and report["run"]["mode"] == "paired"
                    and report["run"]["pairs"] == 30, "Expected 30 pairs on Windows x64")
        yield label, report["metrics"]


def render():
    chart = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="458" viewBox="0 0 960 458" '
        'role="img" aria-labelledby="title desc">',
        '<title id="title">Private memory and time saved when opening ten JavaScript tabs</title>',
        '<desc id="desc">Median paired savings from build 0cdcfcc to 607fbc0 on Windows x64. '
        'Each row shows 30 pairs and a 95% bootstrap interval. All four private memory intervals '
        'are above zero. Every time interval crosses zero.</desc>',
        '<style>',
        'svg{--bg:#f6f8f4;--ink:#132e37;--soft:#49616a;--grid:#cfdeda;--mem:#04745c;--clock:#485e9a}',
        '@media(prefers-color-scheme:dark){svg{--bg:#0c2028;--ink:#eff9f2;--soft:#b1c6cc;'
        '--grid:#34505b;--mem:#55dfaa;--clock:#adc0ff}}',
        'text{font:21px Arial,sans-serif;fill:var(--ink);font-variant-numeric:tabular-nums}',
        '.title{font-size:32px;font-weight:700}.label{font-weight:700}.small{font-size:18px;fill:var(--soft)}',
        '.memory{color:var(--mem)}.clock{color:var(--clock)}.value{fill:currentColor;font-weight:700}',
        '.pulse{opacity:0;transform-box:fill-box;transform-origin:center}',
        '@media(prefers-reduced-motion:no-preference){.pulse{animation:highlight 7s ease-out infinite;'
        'animation-delay:var(--delay)}@keyframes highlight{0%{opacity:.3;transform:scale(.8)}'
        '24%,100%{opacity:0;transform:scale(2.6)}}}',
        '</style>',
        '<rect width="960" height="458" rx="20" fill="var(--bg)"/>',
        '<text x="32" y="49" class="title">Ten tabs opening together</text>',
        '<text x="928" y="47" text-anchor="end" class="small">Windows x64 · 30 pairs per row</text>',
        '<text x="32" y="83" class="small">0cdcfcc minus 607fbc0 · Positive values favor the new build</text>',
        '<text x="32" y="138" class="label">Page</text>',
        '<text x="183" y="138" class="label">Memory saved (MiB)</text>',
        '<text x="577" y="138" class="label">Time saved (ms)</text>',
        '<path d="M32 255H928" stroke="var(--grid)"/>',
    ]
    rows = list(comparisons())
    for i, (label, _) in enumerate(rows):
        chart.append(f'<text x="32" y="{190+i*48}" class="{"small" if i % 2 else "label"}">{label}</text>')
    for key, color, start, ticks, end in [
        ("private_at_open_mib", "memory", 183, [0, .5, 1, 1.5], 513),
        ("open_ms", "clock", 577, [-10, -5, 0, 5, 10], 928),
    ]:
        def x(value):
            require(ticks[0] <= value <= ticks[-1], "Update the plotted range")
            return start + (value - ticks[0]) * 247 / (ticks[-1] - ticks[0])

        for tick in ticks:
            ink = "soft" if tick == 0 else "grid"
            chart.append(f'<path d="M{x(tick):.2f} 158V360" stroke="var(--{ink})" stroke-width="1.5"/>')
            chart.append(f'<text x="{x(tick):.2f}" y="384" class="small" text-anchor="middle">{tick}</text>')
        for i, (_, data) in enumerate(rows):
            metric = data[key]
            value = metric["median_saved"]
            low, high = metric["bootstrap_95_saved"]
            require(low <= value <= high and (low > 0 if color == "memory" else low < 0 < high),
                    "Update the interpretation of these intervals")
            y = 183 + i * 48
            left, center, right = x(low), x(value), x(high)
            chart += [
                f'<g class="{color}">',
                f'<path d="M{left:.2f} {y}H{right:.2f}M{left:.2f} {y-6}v12M{right:.2f} {y-6}v12" '
                'stroke="currentColor" stroke-width="3.5" stroke-linecap="round"/>',
                f'<circle class="pulse" style="--delay:{i * 1.5}s" cx="{center:.2f}" cy="{y}" r="8" fill="currentColor"/>',
                f'<circle cx="{center:.2f}" cy="{y}" r="7.5" fill="currentColor"/>',
                f'<text class="value" x="{end}" y="{y+7}" text-anchor="end">{value:+.2f}</text>',
                '</g>',
            ]
    chart += [
        '<text x="32" y="429" class="small">Dots show median paired savings. Lines show 95% bootstrap intervals.</text>',
        '</svg>',
    ]
    return "\n".join(chart) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    output = FOLDER / "opens.svg"
    svg = render()
    if parser.parse_args().check:
        require(output.read_text(encoding="utf-8") == svg, "Stale ten-tab comparison")
    else:
        output.write_text(svg, encoding="utf-8", newline="\n")
