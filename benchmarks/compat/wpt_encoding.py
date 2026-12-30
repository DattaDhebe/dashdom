"""Replay 17 pinned synchronous WPT Encoding tests in local window documents."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from interactions import REFERENCES, summarize
from run import engines, replay
from web_api_cases import case
from wpt_urls import REVISION

SOURCE = f"https://raw.githubusercontent.com/web-platform-tests/wpt/{REVISION}/encoding/"
FILES = {
    "api-surrogates-utf8.any.js": (
        "66c441e9f6718f6e38c8bffeb52e25de785e8c4e1bc76d57b3cf1da98730b873",
        ["Invalid surrogates encoded into UTF-8: " + name for name in (
            "Sanity check", "Surrogate half (low)", "Surrogate half (high)",
            "Surrogate half (low), in a string", "Surrogate half (high), in a string", "Wrong order")]),
    "textencoder-utf16-surrogates.any.js": (
        "9f62d3946b7734822ce9a1be906f9204718315df50c034f779afae894ae0753f",
        ["USVString handling: " + name for name in (
            "lone surrogate lead", "lone surrogate trail", "unmatched surrogate lead",
            "unmatched surrogate trail", "swapped surrogate pair",
            "properly encoded MUSICAL SYMBOL G CLEF (U+1D11E)")] + ["USVString default"]),
    "textdecoder-arguments.any.js": (
        "ac82bce4b2364615737cb2e1348c6a7cc6155b107afc79ecae22057694808d78",
        ["TextDecoder decode() with " + name for name in (
            "explicit undefined", "undefined and undefined", "undefined and options",
            "array buffer detached during arg conversion")]),
}

# These files only use synchronous tests, scalar equality and dense byte arrays.
ADAPTER = """
    const results = [], failure = {};
    function assert_equals(actual, expected) {
        if (!Object.is(actual, expected)) throw failure;
    }
    function assert_array_equals(actual, expected) {
        assert_equals(actual.length, expected.length);
        for (let i = 0; i < expected.length; i++) {
            assert_equals(i in actual, i in expected);
            assert_equals(actual[i], expected[i]);
        }
    }
    function test(body, name) {
        let status = "pass";
        try { body({}); }
        catch (e) { status = e === failure ? "assertion_failed" : "exception"; }
        results.push([name, status]);
    }
"""


def load(directory):
    """Read only the three named inputs and validate them all before any launch."""
    fixtures = []
    for filename, (digest, names) in FILES.items():
        source = (directory / filename).read_bytes()
        if hashlib.sha256(source).hexdigest() != digest:
            raise ValueError(f"Unexpected WPT SHA-256 for {filename}")
        program = ADAPTER + source.decode("utf-8") + "\nreturn results;"
        task, html = case(filename.removesuffix(".any.js"), [[n, "pass"] for n in names], program)
        fixtures.append((filename, names, task, html))
    return fixtures


def outcomes(texts, names):
    if not texts:
        return ["missing"] * len(names)
    if len(texts) != 1:
        return ["duplicate_output"] * len(names)
    try:
        rows = json.loads(texts[0])
    except (ValueError, TypeError):
        rows = None
    if not isinstance(rows, list) or len(rows) != len(names):
        return ["wrong_count"] * len(names)
    for name, row in zip(names, rows):
        if (not isinstance(row, list) or len(row) != 2 or row[0] != name
                or row[1] not in ("pass", "assertion_failed", "exception")):
            return ["invalid_result"] * len(names)
    return [row[1] for row in rows]


def attempt(server, adapter, names, task, html):
    if adapter is None:
        return ["launch_failed"] * len(names)
    path = f"/{task['id']}.html"
    url = f"http://127.0.0.1:{server.server_port}{path}"
    for enabled in (False, True):
        server.page = (path, "text/html; charset=utf-8", html, enabled)
        with server.count_lock:
            start = server.requests
        try:
            texts = adapter.read(url, dict(task, javascript=enabled))
        except Exception:
            return ["read_failed" if enabled else "control_failed"] * len(names)
        with server.count_lock:
            if server.requests - start != 1:
                return ["request_count"] * len(names)
        if not enabled and texts != []:
            return ["already_present"] * len(names)
    return outcomes(texts, names)


def run(args):
    fixtures = load(args.data)
    with args.dashdom.open("rb") as binary:
        executable = hashlib.file_digest(binary, "sha256").hexdigest()
    started = datetime.now(timezone.utc).isoformat()
    rows = []
    with ExitStack() as stack:
        adapters = engines(args, stack)
        versions = {name: obj.version if obj else None for name, obj in adapters.items()}
        server = stack.enter_context(replay())
        for filename, names, task, html in fixtures:
            results = {key: attempt(server, obj, names, task, html) for key, obj in adapters.items()}
            for i, name in enumerate(names):
                rows.append(dict(id=f"{filename}#{i+1}", name=name,
                                 engines={key: statuses[i] for key, statuses in results.items()}))
    return dict(format="dashdom-wpt-encoding-v1", started_utc=started, revision=REVISION,
                source=SOURCE, sha256={key: item[0] for key, item in FILES.items()},
                realm="window", dashdom_sha256=executable, versions=versions, public_corpus_credit=0,
                summary=summarize(rows, versions), cases=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="Directory containing the three pinned .any.js files")
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--browser", choices=REFERENCES, action="append")
    parser.add_argument("--chrome", type=Path, help="Optional local Chrome for Testing executable")
    args = parser.parse_args()
    try:
        report = run(args)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return int(not report["summary"]["all_passed"])


if __name__ == "__main__":
    sys.exit(main())
