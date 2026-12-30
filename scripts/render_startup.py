"""Draw the ten-tab verification times from a replayed pair of Windows releases."""
import argparse
import json
from hashlib import sha256
from math import ceil
from pathlib import Path
from statistics import median
import sys
from xml.etree.ElementTree import fromstring

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_startup import N, RAW, SIDES, check_saved, decode, require


def load(folder, baseline=None):
    summary = check_saved(folder)
    require(summary["run"]["mode"] == "paired", "Smoke tests do not measure release performance")
    require(summary["run"]["architecture"] == "AMD64", "Expected Windows x64")
    require(baseline is None or summary["versions"]["baseline"] == baseline, "Unexpected baseline")
    for side, version in summary["versions"].items():
        package = json.loads((folder.parents[1] / ("v" + version) / "packages.json").read_bytes())
        require(version == package["version"] and
                summary["run"]["hashes"][side] == package["executables"]["win32-x64"],
                "Expected the corresponding Windows release executable")
    require(folder.parent.name == "v" + summary["versions"]["candidate"], "Unexpected release directory")
    raw = (folder / RAW).read_bytes()
    require(sha256(raw).hexdigest() == summary["raw_sha256"], "Startup observations changed during replay")
    rows = [decode(line) for line in raw.splitlines()[1:-1]]
    curves = {}
    for side in SIDES:
        series = [row["verified_open_ns"] for row in rows if row["side"] == side]
        require(len(series) == summary["run"]["pairs"], "Missing observation")
        curve = [median(column) / 1e6 for column in zip(*series, strict=True)]
        target = summary["metrics"]["open_ms"][side + "_median"]
        require(len(curve) == N and abs(curve[-1] - target) < 1e-6, "Final reply time differs from report")
        curves[side] = curve
    return summary, curves


def render(summary, curves):
    meta = summary["metrics"]["open_ms"]
    lo, hi = meta["bootstrap_95_speedup"]
    pair_count = summary["run"]["pairs"]
    versions = ["v" + summary["versions"][s] for s in SIDES]
    ratio = meta["median_speedup"]
    step = max(1, ceil(max(times[-1] for times in curves.values()) / 5))
    labels = [f"{version} · {curves[side][-1]:.1f} ms" for side, version in zip(SIDES, versions)]
    chart = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="512" viewBox="0 0 960 512" '
        'role="img" aria-labelledby="title desc">',
        '<title id="title">Ten concurrent JavaScript tabs on Windows</title>',
        f'<desc id="desc">Median time from releasing ten local pages to each verified reply. '
        f'Tenth reply for {labels[0]} and {labels[1]}. The median of the paired time ratios '
        f'was {ratio:.3f} with a 95% bootstrap interval of {lo:.3f} to {hi:.3f}. '
        f'Each step summarizes {pair_count} fresh workers '
        f'per version. Smaller times are better.</desc>',
        '<style>',
        'text{font:22px Arial,sans-serif;fill:var(--ink);font-variant-numeric:tabular-nums}',
        'svg{--bg:#f9faf5;--ink:#16383e;--quiet:#476165;--rule:#cad8d6;--old:#9a482d;--new:#03705e}',
        '@media(prefers-color-scheme:dark){svg{--bg:#102c30;--ink:#f1f6f0;--quiet:#c8d9da;'
        '--rule:#426168;--old:#f5ae88;--new:#76e0c7}}',
        '.small{font-size:19px;fill:var(--quiet)}.bold{font-size:25px;font-weight:700}',
        '.head{font-size:35px;font-weight:700}.before{color:var(--old)}.after{color:var(--new)}',
        '.sweep{opacity:0}.trail{fill:none;stroke:currentColor;stroke-width:4}',
        '@media screen and (prefers-reduced-motion:no-preference){',
        '.sweep{animation:clock 8s linear infinite}.mask{animation:cover 8s linear infinite}',
        '@keyframes clock{0%{transform:translateX(0px);opacity:0}5%{opacity:.8}'
        '70%{transform:translateX(810px);opacity:.8}73%,100%{transform:translateX(810px);opacity:0}}',
        '@keyframes cover{0%{transform:translateX(0px);opacity:.85}'
        '70%,98%{transform:translateX(810px);opacity:.85}99%,100%{opacity:0}}}',
        '</style>',
        '<rect width="960" height="512" rx="20" fill="var(--bg)"/>',
        '<text class="head" x="36" y="51">Ten sessions opening together</text>',
        f'<text class="small" x="920" text-anchor="end" y="48">Windows x64 · {pair_count} pairs</text>',
        '<text x="36" y="91">Median time from HTTP release to each verified reply</text>',
        '<text class="small" x="920" y="91" text-anchor="end">Earlier is better</text>',
        '<path class="before" stroke="currentColor" stroke-width="4" stroke-dasharray="8 5" d="M43 132h49"/>',
        '<path class="after" stroke="currentColor" stroke-width="4" d="M485 132h49"/>',
        f'<text x="108" y="140" class="bold">{labels[0]}</text>',
        f'<text x="550" y="140" class="bold">{labels[1]}</text>',
        '<text x="88" y="180" class="small">Replies</text>',
    ]
    for i in range(6):
        x = 88 + 162 * i
        y = 386 - 38 * i
        chart += [
            f'<path d="M{x} 196V386M88 {y}H898" fill="none" stroke="var(--rule)"/>',
            f'<text x="{x}" y="418" class="small" text-anchor="middle">{i * step} ms</text>',
            f'<text x="66" y="{y + 7}" class="small" text-anchor="end">{i * 2}</text>',
        ]
    chart.append('<svg x="88" y="186" width="820" height="210" overflow="hidden">')
    for side, style in zip(SIDES, ("before", "after")):
        points = [(t / step * 162, 200 - 19 * k) for k, t in enumerate(curves[side], 1)]
        line = "M0 200" + "".join(f"H{x:.2f}V{y}" for x, y in points)
        dash = ' stroke-dasharray="8 5"' if side == "baseline" else ""
        chart.append(f'<g class="{style}"><path d="{line}" class="trail"{dash}/>')
        for x, y in points:
            if side == "baseline":
                chart.append(f'<circle cx="{x:.2f}" cy="{y}" r="5" fill="currentColor"/>')
            else:
                chart.append(f'<path d="M{x:.2f} {y-6}l6 6-6 6-6-6Z" fill="currentColor"/>')
        chart.append('</g>')
    chart += [
        '<rect class="mask" width="820" height="210" fill="var(--bg)" opacity="0"/>',
        '<path class="sweep" d="M1 1V209" stroke="var(--quiet)" stroke-width="2"/></svg>',
        '<path d="M36 442H924" stroke="var(--rule)"/>',
        f'<text class="bold" x="36" y="485">10th reply · Median paired ratio {ratio:.3f}×</text>',
        f'<text class="small" x="922" y="484" text-anchor="end">95% bootstrap interval {lo:.3f}× to {hi:.3f}×</text>',
        '</svg>',
    ]
    source = "\n".join(chart) + "\n"
    fromstring(source)
    return source


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--baseline", help="Expected earlier release, for example 2.0.1")
    args = parser.parse_args()
    svg = render(*load(args.folder, args.baseline))
    output = args.folder / "tabs.svg"
    if args.check:
        require(output.read_text(encoding="utf-8") == svg, "Stale concurrent startup chart")
    else:
        output.write_text(svg, encoding="utf-8", newline="\n")
