"""Check the four archived Windows static read trials without running browsers."""
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks/compat"))
from parser_cli import SIZES, fixture

HERE = ROOT / "docs/results/cli-5c0e7ed"
TRIALS = [
    ("Optimized", "1638528", "5c0e7ed", "f19b327e289dd3a2ed5cc868994328b7b306c6a11f9436125396dbf22786a562"),
    ("Debug", "6d44aaa", "29742e5", "888eb892ccc0e0e8753445fe8662605def2f133f970b3a81b83d12915e3a7e6c"),
    ("Debug", "29742e5", "5c0e7ed", "76017ede121107d2d1326613f5d6ea162864f324dfab9063a82eeaee48011c4e"),
    ("Debug", "6d44aaa", "5c0e7ed", "f368ac4c7b98482c51d0aa7fffba5aa8c1ad3bbb5dd5e89f27a8bc6ea4219ad9"),
]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def answer(page):
    record = {"url": "<loopback>/" + page, "elements": [
        {"tag": "h1", "text": f"{page} & complete"},
        {"tag": "p", "text": "Middle \u6771\u4eac"},
        {"tag": "footer", "text": "End \U0001f34e"},
    ]}
    normalized = json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    return sha256(normalized.encode()).hexdigest()


def rows():
    seen = {}
    for mode, base, candidate, digest in TRIALS:
        filename = f"{base}-{candidate}.json"
        raw = (HERE / filename).read_bytes()
        require(sha256(raw).hexdigest() == digest, f"Changed evidence in {filename}")
        report = json.loads(raw)
        require(report["counter"] == "peak working set" and report["pairs"] == 8, "Wrong scope")
        for arm, source in [("baseline", base), ("candidate", candidate)]:
            binary = report["binaries"][arm]
            require(seen.setdefault((mode, source), binary) == binary, "Changed executable")
        order = []
        for pair in range(9):
            for index, page in enumerate(SIZES):
                arms = ["baseline", "candidate"]
                if (pair + index) % 2:
                    arms.reverse()
                order.extend((pair, page, arm) for arm in arms)
        require([(s["pair"], s["page"], s["build"]) for s in report["samples"]] == order,
                "Missing or out-of-order measurements")
        for page in SIZES:
            html = fixture(page)
            expected = answer(page)
            require(report["fixtures"][page] == dict(bytes=len(html), sha256=sha256(html).hexdigest(),
                                                       output_sha256=expected), "Changed fixture or answer")
            samples = [s for s in report["samples"] if s["page"] == page]
            require(all(s["output_sha256"] == expected and s["elapsed_ns"] > 0 and s["peak_bytes"] > 0
                        for s in samples), "Wrong answer or invalid counter")
            cells = []
            for key, divisor in [("elapsed_ns", 1e6), ("peak_bytes", 2**20)]:
                values = []
                for arm in ("baseline", "candidate"):
                    measured = [s for s in samples if s["pair"] and s["build"] == arm]
                    value = median(s[key] for s in measured)
                    require(report["medians"][page][arm][key] == value, "Incorrect median")
                    if mode == "Optimized":
                        require(median(s["cpu_ns"] for s in measured) == report["medians"][page][arm]["cpu_ns"],
                                "Incorrect CPU median")
                    values.append(value)
                    cells.append(f"{value / divisor:.2f}")
                cells.append(f"{100 * (values[1] / values[0] - 1):+.1f}%")
            label = f"[{base} to {candidate}]({filename})"
            yield "| " + " | ".join([mode, label, page, *cells]) + " |"


if __name__ == "__main__":
    table = "\n".join(rows())
    require(table in (HERE / "README.md").read_text(encoding="utf-8"), "Refresh the comparison table")
    print("Verified 144 CLI invocations, including 16 warm-ups, across four paired trials.")
