"""Validate a source build's Windows timings and memory against matching executable identities."""

import argparse
import json
import re
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import browser_memory
from browser_bench import ENGINES, replay
from render_browsers import render


def verified(folder):
    timings = folder / "timing"
    samples = folder / "memory"
    timing = replay(timings)
    if timing != json.loads((timings / "report.json").read_bytes()):
        raise ValueError("Timing summary differs from raw samples")
    # Keep the original harness and its recorded source hashes intact. Its
    # default timing file is for the release shown on the README.
    previous = browser_memory.TIMING
    try:
        browser_memory.TIMING = timings / "report.json"
        memory = browser_memory.replay_memory(samples)
    finally:
        browser_memory.TIMING = previous
    if memory != json.loads((samples / "report.json").read_bytes()):
        raise ValueError("Private memory summary differs from raw samples")
    sessions = json.loads((folder / "sessions-windows.json").read_bytes())
    if sessions["executable_sha256"] != timing["browsers"]["dashdom"]["sha256"]:
        raise ValueError("Session results belong to another build")
    return timing, memory


def check_readme(source, timing, memory, text):
    """Check the lead comparison without treating historical runs as current."""
    lead = text.split("## Benchmarks\n", 1)[-1].split("<details>", 1)[0]
    measurements = timing["results"]
    baseline = measurements["dashdom"]["block"]["median_ms"]
    memory_bytes = memory["peak_private_bytes"]
    for token in (f"engine-{source}/browser-times.svg", f"browsers.html?build={source}",
                  f"**{baseline:.1f} ms**", f"**{memory_bytes['dashdom'] / 2**20:.1f} MiB**",
                  f"**{memory_bytes['chrome'] / 2**20:.1f} MiB**"):
        if token not in lead:
            raise ValueError(f"Missing measured README value or link {token}")
    for name, key in (("Chrome", "chrome"), ("Edge", "edge"), ("Brave", "brave"),
                      ("Playwright Firefox", "firefox"), ("Playwright WebKit", "webkit")):
        ratio = measurements[key]["block"]["median_ms"] / baseline
        if f"{name} {ratio:.1f}×" not in lead:
            raise ValueError(f"README chart description differs from the {name} measurement")
        if name in ("Edge", "Playwright Firefox") and f"{name} **{ratio:.1f}×**" not in lead:
            raise ValueError(f"README headline differs from the {name} measurement")
        if name == "Chrome" and f"**{ratio:.1f}×** as long" not in lead:
            raise ValueError("README headline differs from the Chrome measurement")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--readme", type=Path, help="check the lead comparison against this build")
    parser.add_argument("--render", action="store_true", help="write the measured animation")
    args = parser.parse_args()
    timing, memory = verified(args.folder)
    source = args.folder.resolve().name.removeprefix("engine-")
    if not re.fullmatch("[0-9a-f]{7,12}", source):
        parser.error("A source measurement folder must identify its commit")
    if args.readme:
        check_readme(source, timing, memory, args.readme.read_text(encoding="utf-8"))
    animation = render(timing, source_ref="SOURCE " + source)
    chart = args.folder / "browser-times.svg"
    if args.render:
        chart.write_text(animation, encoding="utf-8", newline="\n")
    elif chart.read_text(encoding="utf-8") != animation:
        parser.error("Chart differs from the measured timings")
    results = timing["results"]
    median = results["dashdom"]["block"]["median_ms"]
    for engine in ENGINES:
        row = results[engine]
        duration = row["block"]["median_ms"]
        print(engine, row["correct"], "tasks,", round(duration, 3), "ms per round,",
              round(duration / median, 3), "times the DashDOM median")
    for key, size in memory["peak_private_bytes"].items():
        print(key, round(size / 2**20, 3), "MiB highest sampled private memory")


if __name__ == "__main__":
    main()
