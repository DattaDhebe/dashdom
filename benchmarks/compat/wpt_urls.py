"""Compare the pinned WPT URL constructor corpus in local browser realms."""
import argparse
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import engines, replay

REVISION = "5967c3ce7f835c31e52b70f2e44d758095873353"
DIGEST = "3a3b289969b327a7801c62cc05001a441bb4b8acd64ef33c4b8b761f04640af3"
SOURCE = f"https://raw.githubusercontent.com/web-platform-tests/wpt/{REVISION}/url/resources/urltestdata.json"
CHECK = """
const props = ['href','origin','protocol','username','password','host','hostname',
    'port','pathname','search','hash'];
const result = cases.map(c => {
    if (typeof URL !== 'function') return 'missing_URL';
    let actual;
    try {
        actual = c.base == null ? new URL(c.input) : new URL(c.input, c.base);
    } catch (error) {
        return c.failure && error instanceof TypeError ? 'pass' : 'exception';
    }
    if (c.failure) return 'accepted_invalid';
    return props.find(p => p in c && actual[p] !== c[p]) || 'pass';
});
document.getElementById('result').textContent = result.join(',');
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=f"Download {SOURCE} as the input file.")
    parser.add_argument("--dashdom", required=True, type=Path)
    parser.add_argument("data", type=Path)
    parser.add_argument("--browser", action="append", choices=["chrome", "edge", "firefox"])
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--baseline", type=Path, help="Fail on newly failing case IDs")
    args = parser.parse_args()
    data = args.data.read_bytes()
    if hashlib.sha256(data).hexdigest() != DIGEST:
        parser.error("unexpected WPT file digest")
    cases = [(i, c) for i, c in enumerate(json.loads(data)) if isinstance(c, dict)]
    report = {"revision": REVISION, "source": SOURCE, "sha256": DIGEST, "cases": len(cases),
              "skipped": 0, "engines": {}}
    with ExitStack() as stack:
        server = stack.enter_context(replay())
        adapters = engines(args, stack)
        for name, engine in adapters.items():
            if not engine:
                raise RuntimeError(f"could not launch {name}")
            report["engines"][name] = {"version": engine.version, "failures": {}}
        for i in range(0, len(cases), 40):
            group = cases[i:i+40]
            payload = json.dumps([c for _, c in group], ensure_ascii=True).replace("<", "\\u003c")
            html = f'<!doctype html><output id="result"></output><script>const cases={payload};{CHECK}</script>'
            path = f"/url/{i}"
            server.page = (path, "text/html; charset=utf-8", html.encode("ascii"), True)
            local = f"http://127.0.0.1:{server.server_port}{path}"
            case = {"selector": "#result", "javascript": True, "language": "en"}
            for name, engine in adapters.items():
                answers = engine.read(local, case)[0].split(",")
                if len(answers) != len(group) or not all(answers):
                    raise ValueError(f"Incomplete results for {name} at offset {i}")
                report["engines"][name]["failures"].update(
                    {str(index): why for (index, _), why in zip(group, answers) if why != "pass"})
    for outcome in report["engines"].values():
        outcome["passed"] = len(cases) - len(outcome["failures"])
    if args.baseline:
        old = json.loads(args.baseline.read_text(encoding="utf-8"))
        if old["sha256"] != DIGEST or old["cases"] != len(cases):
            parser.error("incompatible baseline")
        current = report["engines"]["dashdom"]["failures"]
        previous = old["engines"]["dashdom"]["failures"]
        report["regressions"] = sorted(int(i) for i in current.keys() - previous.keys())
        report["fixed"] = sorted(int(i) for i in previous.keys() - current.keys())
    print(json.dumps(report, indent=2))
    return int(bool(report.get("regressions") or
                    (not args.baseline and report["engines"]["dashdom"]["failures"])))


if __name__ == "__main__":
    sys.exit(main())
