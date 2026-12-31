"""Rebuild the Windows release comparisons offline from recorded browser trials."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_release import check_measurements, require
from render_browsers import LABELS, render
from replay_windows_build import ENGINES, verified

RESULTS = Path(__file__).resolve().parents[1] / "docs/results"
TAGS = ("v1.8.0", "v1.9.0", "v2.0.0", "v2.0.1", "v2.0.2", "v2.1.0", "v2.1.1")
sys.path.insert(0, str(RESULTS.parents[1] / "integrations/cdp/matrix"))
from results import load_report, regressions


def identity(tag, package, hosted, timing, session):
    version = package["version"]
    digest = package["executables"]["win32-x64"]
    require(tag == "v" + version and re.fullmatch("[0-9a-f]{64}", digest),
            "Unexpected package identity")
    check_measurements(hosted)
    require((version, package["commit"], package["workflow"]) ==
            (hosted["version"], hosted["commit"], hosted["run"]), "Hosted release differs")
    require([r["measurement"]["executable_sha256"] for r in hosted["results"]
             if r["release_target"] == "win32-x64"] == [digest], "ZIP and runner differ")
    browser = timing["browsers"]["dashdom"]
    require(browser["sha256"] == digest and browser["version"] == version,
            "Timing run uses a different executable")
    require(timing["host"]["os"].startswith("Windows-11-") and timing["measured_blocks"] == 80
            and timing["tasks_per_block"] == 20 and set(timing["results"]) == set(ENGINES)
            and all(row["correct"] == 1600 for row in timing["results"].values()),
            "Expected all six browsers to complete the fixed workload")
    checks = ("open", "interact", "revisit", "close", "reopen", "release")
    expected = dict(schema="dashdom-sessions-v1", status="passed", phase="complete", system="Windows",
                    architecture="AMD64", version=version, executable_sha256=digest, processes=1,
                    sessions=10, peak_pending_initial_requests=10, requests=30, verified_requests=30,
                    checks=dict.fromkeys(checks, 10))
    require(session["clean_exit"] is True and all(session[k] == val for k, val in expected.items()),
            "Session check incomplete or for another build")


def trial(root, tag):
    folder = root / "release-windows" / tag
    timing, memory = verified(folder)
    package = json.loads((root / tag / "packages.json").read_bytes())
    hosted = json.loads((root / tag / "hosted.json").read_bytes())
    session = json.loads((folder / "sessions-windows.json").read_bytes())
    identity(tag, package, hosted, timing, session)
    matrix = load_report(folder / "playwright.json")
    require(matrix["playwright"] == timing["host"]["playwright"],
            "Playwright version differs between the timing and compatibility runs")
    require(matrix["binary_sha256"] == package["executables"]["win32-x64"]
            and not regressions(load_report(root / "playwright/dashdom.json"), matrix),
            "Different release executable or lost Playwright coverage")
    reference = load_report(root / "playwright/chromium.json", "chromium")
    require(reference["binary_sha256"] == timing["browsers"]["chrome"]["sha256"],
            "Reference Chrome executable differs from the timed browser")
    return timing, memory


def headline(tag, timing, memory):
    stats = {key: row["block"]["median_ms"] for key, row in timing["results"].items()}
    ms = stats["dashdom"]
    ratio = {key: f"{duration / ms:.1f}×" for key, duration in stats.items()}
    private = memory["peak_private_bytes"]
    path = f"docs/results/release-windows/{tag}"
    replay = f"https://dattadhebe.github.io/dashdom/browsers.html?build={tag}"
    return f"""On Windows 11, [DashDOM {tag}](docs/results/{tag}/) from the published ZIP took
**{ms:.1f} ms** for 20 local tasks at the median. Chrome for Testing took
**{ratio['chrome']}** as long, Edge **{ratio['edge']}** and Playwright Firefox **{ratio['firefox']}**.
Each browser returned the expected answers on all 1,600 measured tasks.

[![DashDOM speedup on this workload. Chrome {ratio['chrome']}, Edge {ratio['edge']}, Brave {ratio['brave']}, Playwright Firefox {ratio['firefox']} and Playwright WebKit {ratio['webkit']}.]({path}/browser-times.svg)]({replay})

[**▶ Play the six-browser comparison**]({replay}) ·
[Compare Windows releases](docs/results/release-windows/) ·
[Raw samples]({path}/timing/raw.jsonl.gz)

The test used DashDOM over MCP and Playwright for the other browsers.
The 80 rounds exclude startup. In a separate run, the highest sampled
private memory was **{private['dashdom']/2**20:.1f} MiB** for DashDOM and
**{private['chrome']/2**20:.1f} MiB** for Chrome, including child processes. Brief peaks
may be higher. Background work and system load varied between release runs.
The [development build](docs/results/engine-4275478/) has separate measurements."""


def comparison(root, tags, readme=None):
    files = {}
    headings = ["Release", "Median", "P95", "Private memory", "Chrome", "Edge", "Brave", "Firefox", "WebKit"]
    rows = ["| " + " | ".join(headings) + " |", "| --- |" + " ---: |" * (len(headings) - 1)]
    details = []
    reference = None
    playwright = None
    for tag in reversed(tags):
        timing, memory = trial(root, tag)
        browsers = {k: v for k, v in timing["browsers"].items() if k != "dashdom"}
        require(reference is None or browsers == reference, "Reference browser changed between trials")
        reference = browsers
        version = timing["host"]["playwright"]
        require(playwright is None or version == playwright, "Playwright version changed between trials")
        playwright = version
        if readme is not None and tag == tags[-1]:
            lead = readme.split("## Benchmarks\n", 1)[1].split("<details>", 1)[0]
            require(lead.count(headline(tag, timing, memory)) == 1, "README differs from the latest release")
        stats = {k: v["block"] for k, v in timing["results"].items()}
        baseline = stats["dashdom"]["median_ms"]
        p95 = stats["dashdom"]["p95_ms"]
        private = memory["peak_private_bytes"]["dashdom"] / 2**20
        names = ("chrome", "edge", "brave", "firefox", "webkit")
        ratios = [f"{stats[k]['median_ms']/baseline:.1f}×" for k in names]
        chart = tag + "/browser-times.svg"
        files[chart] = render(timing, source_ref=tag + " ZIP")
        row = [f"[{tag}](#{tag.replace('.', '')})", f"{baseline:.1f} ms", f"{p95:.1f} ms",
               f"{private:.1f} MiB", *ratios]
        rows.append("| " + " | ".join(row) + " |")
        alt = ", ".join(f"{LABELS[key]} {ratio}" for key, ratio in zip(names, ratios))
        matrix = load_report(root / "release-windows" / tag / "playwright.json")
        details.append(f"""## {tag}

![{tag} on Windows. Median time relative to DashDOM. {alt}.]({chart})

[Package hashes](../{tag}/packages.json) · [Independent sessions]({tag}/sessions-windows.json) ·
[Playwright {matrix['passed_in_both']}/{matrix['paired']}]({tag}/playwright.json) ·
[Timing]({tag}/timing/report.json) · [Raw tasks]({tag}/timing/raw.jsonl.gz) ·
[Memory]({tag}/memory/report.json) · [Raw memory samples]({tag}/memory/samples.jsonl.gz)""")
    lines = [
        "# Windows x64 release downloads",
        "Each row uses the executable from the published ZIP. The median and 95th percentile (P95)\n"
        "measure 20 local tasks per warm round. A browser column divides that browser's median\n"
        "by DashDOM's median **within the same run**. For example, 10× means ten times as long.",
        "\n".join(rows),
        "Every browser returned 1,600 correct answers over 80 rounds. DashDOM used MCP.\n"
        "Chrome for Testing, Edge, Brave, Playwright Firefox and Playwright WebKit used\n"
        "Playwright. Startup is excluded. Private memory is the highest sampled private\n"
        "commit in a separate trial. Short peaks can fall between samples.",
        "All seven Windows 11 trials used the same Playwright version.\n"
        "In the v1.8.0 through v2.1.0 trials, the host also ran endurance tests.\n"
        "All five reference browser executables had matching hashes across the runs.\n"
        "System load varied. Differences between rows cannot isolate the effect of a code change.\n"
        "The ratios describe this [local workload](../../../benchmarks/workload.py) only.\n"
        "Read the [method](../../BENCHMARKS.md) before comparing releases.",
        "The separate [Playwright checks](../../../integrations/cdp/matrix/) use a matching\n"
        "bridge and require a pass in both Python and Node. The [Chrome reference](../playwright/chromium.json)\n"
        "passed all 117 operations. This measures the fixed non-rendering API set only.",
        *details,
        "## Replay the evidence",
        "Run `python -B scripts/compare_windows_releases.py` from the repository root.\n"
        "It replays the raw data, checks the executable against both the published package\n"
        "record and the Windows runner, and checks ten overlapping sessions per release.\n"
        "Pass `--render` to regenerate these tables and animations.",
    ]
    files["README.md"] = "\n\n".join(lines) + "\n"
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--readme", type=Path, help="Check the lead comparison in the project README")
    args = parser.parse_args()
    base = RESULTS / "release-windows"
    lead = args.readme.read_text(encoding="utf-8") if args.readme else None
    for name, content in comparison(RESULTS, TAGS, lead).items():
        target = base / name
        if args.render:
            target.write_text(content, encoding="utf-8", newline="\n")
        else:
            require(target.read_text(encoding="utf-8") == content, f"Stale {name}")
        print(name, sha256(content.encode()).hexdigest())


if __name__ == "__main__":
    main()
