"""Replay both 500-tab workloads and show the distance from the memory limit."""
import argparse
import json
from math import ceil
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks/compat"))
import scale
from check_endurance import counts, number, require, unique

FOLDER = ROOT / "docs/results/active-tabs"
HASHES = {"previous": "a7e4951a6c03c7a887c9870bec884de1de37cb9375cc3f3e87088aebf06d54cf",
          "new": "4898e471e72ff2e1dccebb4a001680e1c4604522e6a13380fe45ec815eb4c448"}
ORDER = ("previous-first", "new-first", "new-second", "previous-second")


def check_revisit_stop(trial, expected):
    # A partial run is never accepted by scale.verify. Preserve the exact
    # failure point and all work completed before it for this comparison.
    for key, value in expected.items():
        require(type(trial[key]) is type(value) and trial[key] == value, "Different plan")
    require(trial["status"] == "failed" and trial["phase"] == "revisit" and
            trial["reason"] == "MemoryError" and "failure" not in trial, "Unexpected stop")
    n = expected["sessions"]
    counts(trial["checks"], dict(open=n, interact=n, revisit=n, close=0, reopen=0, release=0), "Lifecycle")
    counts(trial["ready_waits"], dict(open=n, revisit=n, reopen=0), "Readiness")
    for key, value in dict(tool_calls=5*n, requests=2*n, verified_requests=2*n, fixture_errors=0,
                           peak_pending_initial_requests=n, verified_live_sessions=n,
                           workers_started=expected["processes"], workers_reaped=expected["processes"]).items():
        number(trial[key], value, value)
    require(trial["clean_exit"] is True, "Worker shutdown")
    number(trial["trial_ms"], 1, expected["timeout_seconds"] * 1000)
    limit = expected["rss_limit_mib"] * 2**20
    memory = trial["sampled_worker_rss_bytes"]
    require(set(memory) == {"startup", "open", "interact", "revisit", "peak", "samples", "unavailable"},
            "Unexpected sample set")
    number(memory["samples"], 4, 4)
    number(memory["unavailable"], 0, 0)
    for step in ("startup", "open", "interact"):
        number(memory[step], 1, limit)
    require(type(memory["peak"]) is int and memory["peak"] > limit, "Budget did not fail")
    number(memory["revisit"], memory["peak"], memory["peak"])


def load_trials(active=True):
    prefix = "active-" if active else ""
    rows = []
    for name in ORDER:
        path = FOLDER / f"{prefix}{name}.json"
        side = name.split("-")[0]
        flags = ["--active-apis"] if active else []
        args = scale.options(["--javascript", *flags, "--sessions", "500", "--max-rss-mib", "1024",
                              "--sha256", HASHES[side], "--check", str(path)])
        trial = json.loads(path.read_bytes(), object_pairs_hook=unique)
        require((trial["system"], trial["architecture"]) == ("Windows", "AMD64"), "Different platform")
        if active and side == "previous":
            check_revisit_stop(trial, scale.plan(args))
        else:
            scale.verify(trial, scale.plan(args))
        memory = trial["sampled_worker_rss_bytes"]
        require(memory["peak"] == memory["revisit"], "Peak moved from revisit")
        rows.append(trial)
    starts = [row["started_utc"] for row in rows]
    require(starts == sorted(set(starts)), "Expected opposite launch orders")
    return rows


def render():
    rows = load_trials()
    cap = rows[0]["rss_limit_mib"]
    deltas = [r["sampled_worker_rss_bytes"]["peak"] / 2**20 - cap for r in rows]
    span = 10 * ceil(max(map(abs, deltas)) / 10)
    chart = [f'''<svg xmlns="http://www.w3.org/2000/svg" width="960" height="464" viewBox="0 0 960 464" role="img" aria-labelledby="title desc">
<title id="title">Peak working set with 500 active tabs</title>
<desc id="desc">The two earlier runs exceeded the {cap:,} MiB limit at revisit. Both new runs completed all 4,500 calls. Each tab uses IndexedDB, date formatting and WebSocket cancellation.</desc>
<style>
svg{{--bg:#f7fafb;--text:#162733;--quiet:#455e70;--grid:#d3dee3;--under:#007164;--over:#af4031}}
@media(prefers-color-scheme:dark){{svg{{--bg:#101c25;--text:#f4f8fc;--quiet:#bdced9;--grid:#354a5b;--under:#63e5bd;--over:#ff9f8f}}}}
text{{fill:var(--text);font:22px system-ui,sans-serif;font-variant-numeric:tabular-nums}}
.title{{font-size:33px;font-weight:630}}.hint{{font-size:20px;fill:var(--quiet)}}
.pass{{color:var(--under)}}.stop{{color:var(--over)}}.delta{{fill:currentColor;font-weight:600}}
.glow{{opacity:0;transform-box:fill-box;transform-origin:center}}
@media(prefers-reduced-motion:no-preference){{
.glow{{animation:pulse 8s ease-out infinite}}
@keyframes pulse{{0%,26%,100%{{opacity:0}}4%{{opacity:.32;transform:scale(.4)}}24%{{opacity:0;transform:scale(1.5)}}}}
}}
</style>
<rect width="960" height="464" rx="18" fill="var(--bg)"/>
<text x="30" y="48" class="title">Peak working set with 500 active tabs</text>
<text x="30" y="83" class="hint">Windows x64 · 20 processes · IndexedDB, date formatting and socket cancellation</text>
<g class="head">
<text x="30" y="133" class="hint">Run</text>
<text x="272" y="133" text-anchor="end" class="hint">Peak (MiB)</text>
<text x="497" y="133" text-anchor="middle" class="hint">{cap:,} MiB limit</text>
<text x="731" y="133" class="hint">Result</text>
<text x="930" y="133" text-anchor="end" class="hint">Calls</text>
</g>
<path d="M30 149H930M30 213H930M30 277H930M30 341H930M30 405H930" stroke="var(--grid)" fill="none"/>
<path d="M497 145V406" stroke="var(--quiet)" stroke-width="2" stroke-dasharray="4 5"/>''']
    for index, (row, delta) in enumerate(zip(rows, deltas)):
        y = 181 + index * 64
        passed = row["status"] == "passed"
        build = "New" if row["executable_sha256"] == HASHES["new"] else "Earlier"
        result = "Complete" if passed else "Stopped"
        x = 497 + delta * 162 / span
        # Values sit on the empty side of the budget line. Distinguish the
        # two outcomes by direction and text as well as by color.
        label_x, anchor = (512, "start") if delta < 0 else (482, "end")
        label = f"{abs(delta):.2f} " + ("under" if delta < 0 else "over")
        chart.append(f'''<g class="{'pass' if passed else 'stop'}" transform="translate(0 {y})">
<text x="30" y="8">{index + 1} · {build}</text>
<text x="272" y="8" text-anchor="end">{cap + delta:,.2f}</text>
<rect x="{min(x, 497):.2f}" y="-6" width="{abs(x - 497):.2f}" height="12" fill="currentColor"/>
<circle cx="{x:.2f}" r="9" fill="currentColor"/>
<circle class="glow" cx="{x:.2f}" r="16" fill="currentColor" style="animation-delay:{index*2}s"/>
<text class="delta" x="{label_x}" y="8" text-anchor="{anchor}">{label}</text>
<text x="731" y="8">{result}</text>
<text x="930" y="8" text-anchor="end">{row["tool_calls"]:,}</text></g>''')
    chart.append('<text x="30" y="441" class="hint">All four runs peaked at revisit. Sampling can miss brief spikes.</text></svg>')
    return "\n".join(chart) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = FOLDER / "budget.svg"
    load_trials(active=False)
    result = render()
    if args.check:
        require(path.read_text(encoding="utf-8") == result, "Regenerate with scripts/render_active.py")
    else:
        path.write_text(result, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
