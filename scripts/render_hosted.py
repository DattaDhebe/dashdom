"""Recompute a launch chart and its Markdown table from CI's raw measurements."""
import argparse
from html import escape
import json
import math
from pathlib import Path
import re
from statistics import median
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
PLATFORMS = {
    "Linux x64": "linux-x64", "Linux ARM64": "linux-arm64",
    "macOS x64": "darwin-x64", "macOS ARM64": "darwin-arm64",
    "Windows x64": "win32-x64", "Windows ARM64": None,
}
SYSTEMS = {
    "Linux x64": ("Linux", "x86_64"), "Linux ARM64": ("Linux", "aarch64"),
    "macOS x64": ("Darwin", "x86_64"), "macOS ARM64": ("Darwin", "arm64"),
    "Windows x64": ("Windows", "AMD64"), "Windows ARM64": ("Windows", "ARM64"),
}


def rows(data):
    if not re.fullmatch(r"\d+\.\d+\.\d+", data["version"]):
        raise ValueError("invalid version")
    if [row["runner"] for row in data["results"]] != list(PLATFORMS):
        raise ValueError("expected six distinct runners in platform order")
    if not re.fullmatch(r"https://github\.com/DattaDhebe/dashdom/actions/runs/[1-9][0-9]*", data["run"]):
        raise ValueError("expected a DashDOM Actions run")
    if len({row["job"] for row in data["results"]}) != len(PLATFORMS):
        raise ValueError("expected a distinct job for each runner")
    for row in data["results"]:
        m = row["measurement"]
        if (m.get("system"), m.get("architecture")) != SYSTEMS[row["runner"]]:
            raise ValueError(f"system or architecture differs from runner {row['runner']}")
        if m.get("build_label") != "release":
            raise ValueError("expected release builds")
        if (row["release_target"] != PLATFORMS[row["runner"]] or
                not re.fullmatch(re.escape(data["run"]) + r"/job/[1-9][0-9]*", row["job"]) or
                m["version"] != data["version"] or m["pages_loaded"] != 0 or
                m["idle_delay_ms"] != 200 or m["status"] != "measured" or
                not re.fullmatch("[0-9a-f]{64}", m["executable_sha256"])):
            raise ValueError("inconsistent measurement metadata")
        if m["idle_metric"] != ("working set" if row["runner"].startswith("Windows") else "RSS"):
            raise ValueError("unexpected memory metric")
        metrics = m["metrics"]
        if type(metrics.get("executable_bytes")) is not int or metrics["executable_bytes"] <= 0:
            raise ValueError("expected a positive executable size in bytes")
        times = [sample["startup_ns"] / 1e6 for sample in m["samples"]]
        memory = [sample["idle_resident_bytes"] for sample in m["samples"]]
        if (len(times) != 5 or not all(x > 0 and math.isfinite(x) for x in times + memory) or
                median(times) != metrics["startup_median_ms"] or
                median(memory) != metrics["idle_resident_median_bytes"]):
            raise ValueError("launch samples and medians disagree")
        yield (row["runner"], row["job"], times, median(times),
               median(memory) / 1e6, metrics["executable_bytes"] / 1e6)


def render(data):
    entries = list(rows(data))
    step = max(1, math.ceil(max(max(row[2]) for row in entries) / 5))
    svg = [f"""<svg viewBox="0 0 1200 660" width="1200" height="660" xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title desc">
<title id="title">Starting DashDOM v{data['version']} on six GitHub-hosted runners</title>
<desc id="desc">Dots show all five launch times per runner. Diamonds mark the median. The table alongside the chart gives the same medians, idle resident memory and executable sizes.</desc>
<style>
text{{font:22px Arial,sans-serif;fill:#103d44;font-variant-numeric:tabular-nums}}
.title{{font-size:37px;font-weight:bold;fill:#fff8eb}}
.label{{font-size:17px;font-weight:bold;letter-spacing:1px;fill:#466765}}
.value{{font-weight:bold;text-anchor:end}}
.tick{{font-size:17px;text-anchor:middle;fill:#426568}}
@media screen and (prefers-reduced-motion:no-preference){{
.sweep{{animation:scan 8s linear infinite}}
@keyframes scan{{0%{{opacity:0}} 4%,70%{{opacity:1}} 76%,100%{{opacity:0;transform:translateX(460px)}}}}
}}
</style>
<rect width="1200" height="660" rx="24" fill="#fbf7ef"/>
<path fill="#09383f" d="M0 24Q0 0 24 0H1176Q1200 0 1200 24V124H0Z"/>
<text x="40" y="42" class="label" style="fill:#94dfd0">DASHDOM   /   V{data['version']}   ·   GITHUB-HOSTED RUNNERS</text>
<text x="38" y="94" class="title">Starting a browser session</text>
<circle cx="840" cy="48" r="5" fill="#f9af61"/>
<text x="862" y="55" style="font-size:20px;fill:#fff8e8">Five launches per runner</text>
<path d="M831 85l9 -9 9 9 -9 9Z" fill="#63d6c2"/>
<text x="862" y="92" style="font-size:20px;fill:#fff8e8">Median startup</text>
<text x="40" y="164" class="label">RUNNER</text>
<text x="268" y="164" class="label">LAUNCH TO TOOL DISCOVERY (ms)</text>
<g text-anchor="end">
<text x="868" y="164" class="label">MEDIAN</text>
<text x="1015" y="164" class="label">IDLE RAM</text>
<text x="1160" y="164" class="label">BINARY</text>
</g>"""]
    for y in (206, 330, 454):
        svg.append(f'<rect x="20" y="{y}" width="1160" height="62" rx="10" fill="#e9f2ed"/>')
    for i in range(6):
        x = 268 + 92*i
        svg.append(f'<path d="M{x} 206v372" stroke="#b9cec7" stroke-dasharray="4 4"/>'
                   f'<text x="{x}" y="195" class="tick">{step*i}</text>')
    svg.append('<g class="sweep" opacity="0" aria-hidden="true">'
               '<path d="M268 206V578" stroke="#16857c" stroke-width="2"/>'
               '<path d="M262 202h12l-6 8Z" fill="#16857c"/></g>')
    table = ["| Runner | Startup (ms) | Idle (MB) | Binary (MB) |", "| --- | ---: | ---: | ---: |"]
    for index, (runner, job, times, ms, mb, size) in enumerate(entries):
        name = runner + ("*" if PLATFORMS[runner] is None else "")
        svg.append(f'<g transform="translate(0 {237 + 62*index})">'
                   f'<text x="40" y="8">{escape(name)}</text>')
        for i, t in enumerate(times):
            svg.append(f'<circle cx="{268+92*t/step:.2f}" cy="{(i-2)*9}" r="4" fill="#bc5619"/>')
        svg.append(f'<path d="M{268+92*ms/step:.2f} -8l8 8 -8 8 -8 -8Z" fill="#096656" stroke="white"/>')
        for x, value, unit in [(868, ms, "ms"), (1015, mb, "MB"), (1160, size, "MB")]:
            svg.append(f'<text x="{x}" y="8" class="value">{value:.2f} {unit}</text>')
        svg.append("</g>")
        table.append(f"| [{name}]({job}) | {ms:.2f} | {mb:.2f} | {size:.2f} |")
    svg.append('<text x="40" y="620" style="font-size:20px">Idle memory after 200 ms with no page open. '
               'MB uses decimal units.   * Windows ARM64 is tested in CI only.</text></svg>')
    chart = "\n".join(svg) + "\n"
    ElementTree.fromstring(chart)
    return chart, "\n".join(table)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=ROOT / "docs/results/v1.1.0")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    chart, table = render(json.loads((args.folder / "hosted.json").read_bytes()))
    path = args.folder / "hosted.svg"
    if args.check:
        if (path.read_text(encoding="utf8") != chart or
                table not in (args.folder / "README.md").read_text(encoding="utf8")):
            raise SystemExit("stale hosted launch chart or table")
    else:
        path.write_text(chart, encoding="utf8", newline="\n")
        print(table)
