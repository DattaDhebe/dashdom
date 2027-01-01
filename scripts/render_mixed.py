"""Replay all twelve Windows 500-tab trials before rendering the comparison."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_active import ORDER, ROOT, check_revisit_stop
import scale
from check_endurance import require, unique

FOLDER = ROOT / "docs/results/mixed-tabs"
HASHES = {"previous": "4898e471e72ff2e1dccebb4a001680e1c4604522e6a13380fe45ec815eb4c448",
          "new": "b5a7aed7d394b1870bae9d2a94f2529af33d7a137e322796d0b56a1916ba906b"}
MODES = {"basic": [], "active": ["--active-apis"], "mixed": ["--active-apis", "--mixed-apis"]}


def load_trials(prefix="mixed", sessions=500):
    require(sessions == 500 or (sessions == 450 and prefix == "mixed"), "Unknown comparison")
    tag = prefix if sessions == 500 else "mixed450"
    rows = []
    for name in ORDER:
        path = FOLDER / f"{tag}-{name}.json"
        side = name.split("-")[0]
        args = scale.options(["--javascript", *MODES[prefix], "--sessions", str(sessions), "--max-rss-mib", "1024",
                              "--sha256", HASHES[side], "--check", str(path)])
        trial = json.loads(path.read_bytes(), object_pairs_hook=unique)
        require((trial["system"], trial["architecture"]) == ("Windows", "AMD64"), "Different platform")
        if tag == "mixed" and name != "new-first":
            check_revisit_stop(trial, scale.plan(args))
        else:
            scale.verify(trial, scale.plan(args))
        rows.append(trial)
    starts = [row["started_utc"] for row in rows]
    require(starts == sorted(set(starts)), "Expected opposite launch orders")
    return rows


def render():
    rows = {key: load_trials(key) for key in MODES}
    cap = rows["basic"][0]["rss_limit_mib"]

    def position(value):
        require(650 <= value <= 1200, "Adjust plot limits")
        return 232 + (value - 650) * 432 / 550

    limit = position(cap)
    chart = [f'''<svg xmlns="http://www.w3.org/2000/svg" width="960" height="502" viewBox="0 0 960 502" role="img" aria-labelledby="title desc">
<title id="title">Peak sampled memory with 500 JavaScript tabs</title>
<desc id="desc">Each row shows both peak samples in MiB. Crosses mark trials stopped at revisit above the {cap:,} MiB limit. Circles mark completed trials. Windows x64, 20 workers.</desc>
<style>
svg{{--bg:#f7fafb;--text:#142835;--muted:#455e70;--grid:#d6e1e5;--new:#007164;--stop:#b54432}}
@media(prefers-color-scheme:dark){{svg{{--bg:#101c25;--text:#f4f8fc;--muted:#bdced9;--grid:#344c59;--new:#63e5bd;--stop:#ff9f8f}}}}
text{{fill:var(--text);font:21px system-ui,sans-serif;font-variant-numeric:tabular-nums}}
.title{{font-size:32px;font-weight:650}}.hint{{font-size:19px;fill:var(--muted)}}
.new{{color:var(--new)}}.previous{{color:var(--muted)}}.stop{{color:var(--stop)}}
.num{{fill:currentColor;font-weight:600}}.pulse{{opacity:0;transform-origin:0 0}}
@media(prefers-reduced-motion:no-preference){{
.pulse{{animation:highlight 8s ease-out infinite}}
@keyframes highlight{{0%,16%,100%{{opacity:0}}2%{{opacity:.3;transform:scale(.4)}}15%{{opacity:0;transform:scale(1.4)}}}}
}}
</style>
<rect width="960" height="502" rx="18" fill="var(--bg)"/>
<text x="28" y="46" class="title">Peak sampled memory with 500 JavaScript tabs</text>
<text x="28" y="80" class="hint">Windows x64 · 20 workers · Each row shows two trials in MiB</text>
<text x="28" y="127" class="hint">Workload</text>
<text x="232" y="127" text-anchor="middle" class="hint">650</text>
<text x="{limit:.2f}" y="127" text-anchor="middle" class="hint">{cap:,} limit</text>
<text x="664" y="127" text-anchor="middle" class="hint">1,200</text>
<text x="808" y="127" text-anchor="end" class="hint">Run 1</text>
<text x="932" y="127" text-anchor="end" class="hint">Run 2</text>
<path d="M28 144H932M28 246H932M28 348H932M28 450H932" stroke="var(--grid)" fill="none"/>
<path d="M{limit:.2f} 144V450" stroke="var(--muted)" stroke-width="2" stroke-dasharray="5 6"/>''']
    for i, (prefix, label) in enumerate([("basic", "Basic"), ("active", "Active"), ("mixed", "Mixed")]):
        y = 195 + i * 102
        chart.append(f'<text x="28" y="{y + 7}">{label}</text>')
        for j, (side, ids) in enumerate([("previous", (0, 3)), ("new", (1, 2))]):
            line = y + j * 40 - 20
            build = "Earlier" if j == 0 else "New"
            chart.append(f'''<g class="{side}" transform="translate(0 {line})">
<text x="127" y="7" class="num">{build}</text>
<path d="M232 0H664" stroke="var(--grid)" fill="none"/>''')
            for k, index in enumerate(ids):
                row = rows[prefix][index]
                peak = row["sampled_worker_rss_bytes"]["peak"] / 2**20
                passed = row["status"] == "passed"
                mark = ('<circle r="6.5" fill="currentColor"/>' if passed else
                        '<path d="M-5 -5L5 5M-5 5L5 -5" stroke="currentColor" stroke-width="3.5"/>')
                delay = (i * 2 + j) * 1.3
                chart.append(f'''<g class="{side if passed else 'stop'}">
<g transform="translate({position(peak):.2f} {k * 14 - 7})">{mark}
<circle class="pulse" r="12" fill="currentColor" style="animation-delay:{delay:.1f}s"/></g>
<text x="{808 + k*124}" y="7" text-anchor="end" class="num">{peak:,.2f}</text></g>''')
            chart.append('</g>')
    chart.append('''<circle cx="35" cy="476" r="6" fill="var(--new)"/>
<text x="54" y="483" class="hint">All phases completed</text>
<path d="M311 471L321 481M311 481L321 471" stroke="var(--stop)" stroke-width="3.5"/>
<text x="334" y="483" class="hint">Stopped at 2,500 calls</text>
<text x="932" y="483" text-anchor="end" class="hint">Smaller is better</text></svg>''')
    return "\n".join(chart) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    path = FOLDER / "peaks.svg"
    args = parser.parse_args()
    load_trials("mixed", 450)
    result = render()
    if args.check:
        require(path.read_text(encoding="utf-8") == result, "Regenerate with scripts/render_mixed.py")
    else:
        path.write_text(result, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
