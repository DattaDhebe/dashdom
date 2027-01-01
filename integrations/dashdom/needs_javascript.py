"""Read one approved page with DashDOM's same-response static control."""

import argparse
import json
import re
import subprocess
from urllib.parse import urlsplit


EXAMPLES = {
    "train": (
        "https://dattadhebe.github.io/dashdom/routes.html?features=bike&features=step-free",
        "#result", "G24 · 08:15 → 08:45 · Platform 3",
    ),
    "install": (
        "https://dattadhebe.github.io/dashdom/install.html",
        "h1", "Install DashDOM",
    ),
}
RUN = "python integrations/dashdom/needs_javascript.py"


def reproduction(url, selector, expected):
    for name, example in EXAMPLES.items():
        if (url, selector, expected) == example:
            return f"{RUN} --approved-example {name}"
    # Keep URLs, credentials in query strings, page data and shell syntax out of logs.
    return f'{RUN} --approved-url "$APPROVED_URL" --selector="$SELECTOR" --expected="$EXPECTED"'


def approved_page(url):
    # DNS resolution and address restrictions remain in DashDOM on every request.
    if (not url.isascii() or len(url) > 4096 or "\\" in url or "#" in url
            or re.search(r"[\x00-\x20\x7f]", url)):
        raise ValueError
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (parts.scheme != "https" or parts.netloc.lower() not in (host, host + ":443")
            or "." not in host or len(host) > 253
            or host.endswith((".localhost", ".local", ".internal"))
            or not re.fullmatch(r"[a-z][a-z0-9-]*", host.split(".")[-1])
            or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                       for label in host.split("."))):
        raise ValueError
    return parts._replace(netloc=host, path=parts.path or "/").geturl()


def valid_inputs(selector, expected):
    return all(isinstance(value, str) and value.strip() and "\0" not in value
               and len(value) <= limit for value, limit in ((selector, 1024), (expected, 1000)))


def uncertain(reason, source="unverified"):
    return {"outcome": "inconclusive", "simplest_mode": None, "source": source, "reason": reason}


def compare(before, after, expected, source):
    """Use exact visible text after the engine's whitespace normalization."""
    if source not in {"same_response", "identical_fixture"}:
        return uncertain("source_changed" if source == "changed" else "source_unverified")
    for texts in (before, after):
        if not isinstance(texts, list) or not all(isinstance(t, str) for t in texts):
            return uncertain("missing_extraction", source)
        if len(texts) > 1:
            return uncertain("ambiguous_selector", source)
        if texts and len(texts[0]) > 1000:  # DashDOM appends an ellipsis after 1,000 characters.
            return uncertain("truncated_text", source)
    expected = " ".join(expected.split())
    initially, updated = before == [expected], after == [expected]
    if initially:
        outcome, mode = "present_initially", "static"
    elif updated:
        outcome, mode = "observed_only_after_scripts", "javascript"
    else:
        outcome, mode = "absent_in_both", None
    return {
        "outcome": outcome, "simplest_mode": mode, "source": source,
        "initial": {"elements": len(before), "matched": initially},
        "updated": {"elements": len(after), "matched": updated},
    }


def interpret(report, url, expected):
    """A partial crawl or a recovered script exception cannot prove absence."""
    try:
        if (report["blocked"] or report["truncated"] is not False or report.get("retry_failures", []) != []
                or not isinstance(report["pages"], list) or len(report["pages"]) != 1):
            return uncertain("blocked_or_incomplete")
        page = report["pages"][0]
        if page["url"] != url:
            return uncertain("source_changed")
        if page.get("error") is not None or page["status"] != 200:
            return uncertain("page_or_script_failed")
        control, issues, stats = page["control"], page["script_issues"], report["javascript"]
        if control["initialized"] is not True:
            return uncertain("initialization_failed")
        counters = (report["blocked"], stats["blocked_by_robots"], stats["over_budget"],
                    issues["blocked_sources"], issues["failed_sources"], issues["exceptions"])
        if any(type(n) is not int or n < 0 for n in counters):
            return uncertain("incomplete_evidence")
        if any(counters):
            return uncertain("blocked_or_failed_script", "same_response")
        return compare(control["texts"], page["texts"], expected, "same_response")
    except (KeyError, TypeError, AttributeError):
        return uncertain("incomplete_evidence")


def read_crawl(command, url, selector, expected):
    """The crawler enforces robots, anonymous same-origin GETs and one document."""
    args = [
        *command, "--json-errors", "crawl", url, "--max-pages", "1", "--max-depth", "0",
        "--javascript", "--compare-static", "--recover-scripts", "--idle-ms", "300",
        "--max-subrequests", "8", "--extract=" + selector, "--limit", "2",
    ]
    try:
        process = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                                 timeout=30, check=True)
        return interpret(json.loads(process.stdout), url, expected)
    except subprocess.TimeoutExpired:
        return uncertain("timeout")
    except (OSError, subprocess.CalledProcessError, ValueError, RecursionError):
        return uncertain("browser_or_request_failed")


def check(binary, url, selector, expected):
    url = approved_page(url)
    if not valid_inputs(selector, expected):
        raise ValueError
    command = [binary, "--https-only", "--allow-origin", "https://" + urlsplit(url).netloc]
    result = read_crawl(command, url, selector, expected)
    result["reproduce"] = reproduction(url, selector, expected)
    return result


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse can otherwise echo untrusted or private command-line values.
        super().error("Expected an approved public HTTPS page and a selector/value pair. See --help.")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--dashdom", default="dashdom", help="Path to a trusted DashDOM executable")
    page = parser.add_mutually_exclusive_group(required=True)
    page.add_argument("--approved-example", choices=EXAMPLES)
    page.add_argument("--approved-url")
    parser.add_argument("--selector")
    parser.add_argument("--expected")
    args = parser.parse_args()
    if args.approved_example:
        if args.selector is not None or args.expected is not None:
            parser.error("conflicting inputs")
        inputs = EXAMPLES[args.approved_example]
    else:
        inputs = args.approved_url, args.selector, args.expected
    try:
        answer = check(args.dashdom, *inputs)
    except ValueError:
        parser.error("invalid inputs")
    print(json.dumps(answer))
    return int(answer["outcome"] == "inconclusive")


if __name__ == "__main__":
    raise SystemExit(main())
