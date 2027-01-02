"""Shared implementation for Hermes and LangChain. No model or remote browser."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit


def approved_origin(url):
    if (not isinstance(url, str) or not url.isascii() or len(url) > 4096
            or re.search(r"[\x00-\x20\x7f\\#]", url)):
        raise ValueError
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (parts.scheme != "https" or host != parts.netloc or not parts.path
            or not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*\.)+[a-z][a-z0-9-]*", host)
            or host.endswith((".localhost", ".local", ".internal"))):
        raise ValueError
    return "https://" + host


def extract(binary, url, selector, graphical=False):
    """Only selector and graphical are model inputs. The operator pins the other two."""
    try:
        origin = approved_origin(url)
        if (not Path(binary).is_absolute() or not Path(binary).is_file()
                or (os.name == "nt" and Path(binary).suffix.lower() != ".exe")):
            raise ValueError
    except (ValueError, TypeError, OSError):
        return {"error": "invalid_host_configuration"}
    if (type(graphical) is not bool or not isinstance(selector, str) or not selector.strip()
            or "\0" in selector or len(selector) > 1024):
        return {"error": "invalid_arguments"}
    if graphical:
        # A model must not launch a browser with access to a user's profile.
        return {"status": "graphical_handoff", "action": "Ask the operator to open the approved page locally."}
    command = [str(binary), "--https-only", "--allow-origin", origin]
    return read_value(command, url, selector)


def read_value(command, url, selector):
    args = [
        *command, "--json-errors", "crawl", url, "--max-pages", "1", "--max-depth", "0",
        "--javascript", "--max-subrequests", "8", "--compare-static", "--recover-scripts", "--idle-ms", "300",
        "--wait-for=" + selector, "--extract=" + selector, "--limit", "2",
    ]
    try:
        # run() kills and waits for the child if the outer deadline expires.
        response = subprocess.run(args, check=True, timeout=30, stdin=subprocess.DEVNULL,
                                  capture_output=True)
        report = json.loads(response.stdout)
        if (report["blocked"] or report["truncated"] or len(report["pages"]) != 1
                or report.get("retry_failures")):
            return {"error": "incomplete_crawl"}
        page, stats = report["pages"][0], report["javascript"]
        if (page.get("error") or page["status"] != 200 or page["url"] != url
                or page["control"]["initialized"] is not True
                or stats["blocked_by_robots"] or stats["over_budget"]):
            return {"error": "page_or_wait_failed"}
        issues = page["script_issues"]
        if issues["blocked_sources"] or issues["failed_sources"] or issues["exceptions"]:
            return {"error": "script_failed"}
        values = page["texts"]
        if (not isinstance(values, list) or len(values) != 1 or not isinstance(values[0], str)
                or not values[0].strip() or len(values[0]) > 1000):
            return {"error": "expected_one_complete_value"}
        return {"status": "ok", "untrusted_text": values[0]}
    except subprocess.TimeoutExpired:
        return {"error": "timeout"}
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError, RecursionError):
        return {"error": "browser_or_request_failed"}


def langchain_scripted_tool(*, binary, url):
    """Return a LangChain StructuredTool with local configuration outside its schema."""
    from langchain_core.tools import StructuredTool
    from pydantic import BaseModel, ConfigDict, Field

    class Inputs(BaseModel):
        model_config = ConfigDict(extra="forbid", strict=True)
        selector: str = Field(min_length=1, max_length=1024)
        graphical: bool = False

    def dashdom_extract_value(selector: str, graphical: bool = False) -> dict:
        """Read one CSS match after scripts. Graphical mode requests a manual handoff."""
        return extract(binary, url, selector, graphical)

    return StructuredTool.from_function(dashdom_extract_value, args_schema=Inputs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--selector")
    choice.add_argument("--graphical", action="store_true",
                        help="Open DASHDOM_PAGE in your default browser using its own profile and network policy")
    args = parser.parse_args()
    address = os.getenv("DASHDOM_PAGE", "")
    if args.graphical:
        import webbrowser

        try:
            approved_origin(address)
        except ValueError:
            parser.error("Set DASHDOM_PAGE to an approved public HTTPS page first.")
        raise SystemExit(0 if webbrowser.open_new_tab(address) else 1)
    value = extract(os.getenv("DASHDOM_BINARY", ""), address, args.selector)
    print(json.dumps(value))
    raise SystemExit(int("error" in value))
