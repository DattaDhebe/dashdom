"""Replay the four 500-tab runs and draw their seven working set samples."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks/compat"))
import scale
from check_endurance import require, unique

FOLDER = ROOT / "docs/results/on-demand-apis"
HASHES = {"previous": "e30865f703f6acd0bf602c81b7d15d43cb59e2885c5847fcd07e177b2bbbfedd",
          "new": "a7e4951a6c03c7a887c9870bec884de1de37cb9375cc3f3e87088aebf06d54cf"}
STEPS = ("startup", "open", "interact", "revisit", "close", "reopen", "release")


def load_trials():
    starts = []
    samples = {side: [] for side in HASHES}
    for order, sides in (("first", ("previous", "new")), ("second", ("new", "previous"))):
        for side in sides:
            path = FOLDER / f"{side}-{order}.json"
            options = scale.options(["--javascript", "--sessions", "500", "--max-rss-mib", "1024",
                                     "--sha256", HASHES[side], "--check", str(path)])
            trial = json.loads(path.read_bytes(), object_pairs_hook=unique)
            scale.verify(trial, scale.plan(options))
            require(trial["system"] == "Windows" and trial["architecture"] == "AMD64", "Different host")
            starts.append(trial["started_utc"])
            samples[side].append([trial["sampled_worker_rss_bytes"][step] / 2**20 for step in STEPS])
    require(starts == sorted(set(starts)), "Expected both launch orders")
    return samples


def render():
    samples = load_trials()
    # Each mark comes from an actual sample. Connect successive checkpoints
    # from the same process group, preserving the order of the two trials.
    chart = ['''<svg xmlns="http://www.w3.org/2000/svg" width="960" height="500" viewBox="0 0 960 500" role="img" aria-labelledby="title desc">
<title id="title">Working set across 500 scripted tabs on Windows</title>
<desc id="desc">Two runs per build on 20 workers. Each line connects seven samples in one run. The highest readings occur when revisiting each page.</desc>
<style>
svg{--bg:#f8fafb;--text:#172b38;--muted:#455e6f;--grid:#d1dee4;--old:#8c5093;--new:#006d63}
@media(prefers-color-scheme:dark){svg{--bg:#101d28;--text:#edf7fb;--muted:#bed0dc;--grid:#344957;--old:#dfa3eb;--new:#55e3c2}}
text{fill:var(--text);font:22px system-ui,sans-serif;font-variant-numeric:tabular-nums}
.head{font-size:34px;font-weight:650}.label{font-weight:600;fill:currentColor}
.muted{fill:var(--muted);font-size:20px}.previous{color:var(--old)}.new{color:var(--new)}
.trace{fill:none;stroke:currentColor;stroke-width:3;stroke-linejoin:round}
.halo{opacity:0;transform-box:fill-box;transform-origin:center}
@media(prefers-reduced-motion:no-preference){.halo{animation:track 8s infinite} @keyframes track{0%,16%,100%{opacity:0}4%{opacity:.32;transform:scale(.65)}14%{opacity:0;transform:scale(1.25)}}}
</style>
<rect width="960" height="500" rx="18" fill="var(--bg)"/>
<text x="32" y="49" class="head">500 scripted tabs</text>
<text x="928" y="46" text-anchor="end" class="muted">Windows x64 · 20 workers · 2 runs per build</text>''']
    for index, (side, name) in enumerate((("previous", "Earlier"), ("new", "On demand"))):
        x = 33 + index * 436
        low, high = sorted(max(run) for run in samples[side])
        dash = ' stroke-dasharray="7 4"' if not index else ''
        chart.append(f'''<g class="{side}">
<path class="trace" d="M{x} 90h40"{dash}/>
<text x="{x + 52}" y="97" class="label">{name} peaks · {low:.1f}–{high:.1f} MiB</text></g>''')
    for value in (0, 256, 512, 768, 1024):
        y = 418 - value / 4
        dash = ' stroke-dasharray="6 6"' if value == 1024 else ""
        chart.append(f'<path d="M104 {y}H908" stroke="var(--grid)" stroke-width="2"{dash}/>')
        chart.append(f'<text x="86" y="{y+7}" text-anchor="end" class="muted">{value:,}</text>')
    chart.append('<text x="86" y="139" text-anchor="end" class="muted">MiB</text>')
    chart.append('<text x="908" y="147" text-anchor="end" class="muted">1,024 MiB limit</text>')
    for i, label in enumerate(("Start", "Open", "Click", "Revisit", "Close", "Reopen", "Release")):
        chart.append(f'<text x="{104+i*134}" y="454" text-anchor="middle">{label}</text>')
    for side, readings in samples.items():
        chart.append(f'<g class="{side}">')
        for run in readings:
            points = [(104+i*134, 418-v/4) for i,v in enumerate(run)]
            coords = " ".join(f"{x},{y:.2f}" for x,y in points)
            dash = ' stroke-dasharray="7 4"' if side == "previous" else ''
            chart.append(f'<polyline class="trace" points="{coords}"{dash}/>')
            for i, (x, y) in enumerate(points):
                if side == "previous":
                    chart.append(f'<rect x="{x-5}" y="{y-5:.2f}" width="10" height="10" fill="currentColor"/>')
                else:
                    chart.append(f'<circle cx="{x}" cy="{y:.2f}" r="5" fill="currentColor"/>')
                    chart.append(f'<circle class="halo" cx="{x}" cy="{y:.2f}" r="17" fill="currentColor" '
                                 f'style="animation-delay:{i}s"/>')
        chart.append('</g>')
    chart.append('<text x="480" y="487" text-anchor="middle" class="muted">'
                 'Each line joins seven samples. Peaks between samples may be higher.</text></svg>')
    return "\n".join(chart) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = FOLDER / "tabs.svg"
    result = render()
    if args.check:
        if path.read_text(encoding="utf-8") != result:
            parser.error("Regenerate tabs.svg with scripts/render_deferred.py")
    else:
        path.write_text(result, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
