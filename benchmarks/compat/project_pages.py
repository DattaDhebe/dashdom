"""Replay the project's two deployed setup pages offline, outside the public corpus."""

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import engines, measure, replay, summarize


# Match the LF bytes observed on the public Pages deployment before running the checks.
ROOT = Path(__file__).resolve().parents[2]
PAGES = {
    "install.html": "50528dd4fab43ccb098b5246eda183d15e5250b2ed0b7deaf19dc2a7c7f62ed4",
    "agents.html": "03230993c505dac1bc2408419eb8d715bfc254fb7270e0583eeaa28400e9b332",
}

TASKS = (
    ("checkout", "en", "install.html?method=source", "#shell:not([hidden]) #command",
     "git clone --depth 1 --branch v0.7.0 https://github.com/DattaDhebe/dashdom.git dashdom-0.7.0 "
     "cd dashdom-0.7.0 cargo build --locked --release"),
    ("pip-help", "es", "install.html?method=pip&lang=es", "#shell:not([hidden]) #tip",
     "Usa un entorno virtual. pip elige un paquete nativo de GitHub Releases."),
    ("bundle", "en", "agents.html?agent=desktop", "#picker:not([hidden]) #command",
     "https://github.com/DattaDhebe/dashdom/releases/download/v0.7.0/dashdom-0.7.0.mcpb"),
    ("reader", "es", "agents.html?agent=reader&client=mcp&lang=es", "#reader-panel:not([hidden]) #reader-command",
     "node /absolute/path/to/dashdom/integrations/dashdom-reader/server.mjs"),
)


def pages(directory, *, frozen=True):
    checked = {}
    for path, expected in PAGES.items():
        html = (directory / path).read_bytes().replace(b"\r\n", b"\n")
        if frozen and hashlib.sha256(html).hexdigest() != expected:
            raise ValueError(f"{path} differs from the v0.7.0 deployment")
        checked[path] = html
    return checked


def current_tasks(root):
    version = json.loads((root / "server.json").read_bytes())["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise ValueError("Expected a release version in server.json")
    return [(name, lang, path, selector, text.replace("0.7.0", version))
            for name, lang, path, selector, text in TASKS]


def run(args):
    documents = pages(ROOT / "docs" if args.current else args.pages, frozen=not args.current)
    tasks = current_tasks(ROOT) if args.current else TASKS
    mode = "project_pages_current" if args.current else "project_pages_v070"
    report = dict(mode=mode, started_utc=datetime.now(timezone.utc).isoformat(),
                  dashdom_sha256=hashlib.sha256(args.dashdom.read_bytes()).hexdigest(),
                  source_pages={path: hashlib.sha256(html).hexdigest() for path, html in documents.items()},
                  public_corpus_credit=0, cases=[])
    with ExitStack() as stack:
        adapters = engines(args, stack)
        report["versions"] = {k: v.version if v else None for k, v in adapters.items()}
        server = stack.enter_context(replay())
        for name, language, path, selector, text in tasks:
            body = documents[path.split("?")[0]]
            server.page = ("/" + path, "text/html; charset=utf-8", body, True)
            case = dict(language=language, selector=selector, contains=text, exact=True, javascript=True)
            url = f"http://127.0.0.1:{server.server_port}/{path}"
            results = {key: measure(adapter, url, case) for key, adapter in adapters.items()}
            report["cases"].append(dict(id=name, path=path, engines=results))
        report["summary"] = summarize(report["cases"], adapters)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--browser", action="append", choices=("chrome", "edge", "firefox"))
    parser.add_argument("--chrome", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pages", type=Path, default=ROOT / "docs", help="Directory with frozen v0.7.0 pages")
    mode.add_argument("--current", action="store_true", help="Test checked-in pages against server.json's version")
    report = run(parser.parse_args())
    print(json.dumps(report, indent=2))
    sys.exit(any(stat["results"].get("pass", 0) != len(TASKS) for stat in report["summary"].values()))
