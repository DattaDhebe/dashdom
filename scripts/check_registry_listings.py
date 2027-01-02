"""Check fixed public DashDOM listings without credentials. Never authorizes publication."""
import argparse
from datetime import datetime, timezone
from http.client import HTTPException, HTTPSConnection
import json
from pathlib import Path


# A generic 404 from a proxy, a redirect, or an access error cannot establish
# a missing listing. Only retain the expected public error, never other bodies.
LOOKUPS = {
    "npm": ("registry.npmjs.org", "/dashdom", {"error": "Not found"}),
    "pypi": ("pypi.org", "/pypi/dashdom/json", {"message": "Not Found"}),
    "crates.io": ("crates.io", "/api/v1/crates/dashdom",
                  {"errors": [{"detail": "crate `dashdom` does not exist"}]}),
    "winget-manifests": ("api.github.com",
                         "/repos/microsoft/winget-pkgs/contents/manifests/d/DattaDhebe/DashDOM",
                         {"message": "Not Found", "status": "404",
                          "documentation_url": "https://docs.github.com/rest/repos/contents#get-repository-content"}),
}
BOUND = 4096


def unique(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Duplicate field")
    return result


def lookup(host, path, expected):
    # No implicit .netrc, registry login, credential helper or redirect handling.
    conn = HTTPSConnection(host, timeout=10)
    status = error = None
    try:
        conn.request("GET", path, headers={
            "User-Agent": "DashDOM public listings check (+https://github.com/DattaDhebe/dashdom)",
            "Accept": "application/json",
        })
        with conn.getresponse() as response:
            status = response.status
            if status == 404 and response.headers.get_content_type() == "application/json":
                raw = response.read(BOUND + 1)
                if len(raw) <= BOUND and json.loads(raw, object_pairs_hook=unique) == expected:
                    error = expected
    except (OSError, HTTPException, ValueError, RecursionError):
        pass
    finally:
        conn.close()
    return {"url": f"https://{host}{path}", "status": status, "error": error}


def verify(report):
    if set(report) != {"checked_utc", "checks"} or set(report["checks"]) != set(LOOKUPS):
        raise ValueError("Missing or unexpected public check")
    if datetime.fromisoformat(report["checked_utc"]).tzinfo != timezone.utc:
        raise ValueError("Expected UTC")
    results = {}
    for name, (host, path, expected) in LOOKUPS.items():
        row = report["checks"][name]
        if set(row) != {"url", "status", "error"} or row["url"] != f"https://{host}{path}":
            raise ValueError("Unexpected endpoint or evidence")
        status = row["status"]
        if status is not None and (type(status) is not int or not 100 <= status <= 599):
            raise ValueError("Invalid HTTP status")
        if row["error"] is not None:
            if status != 404 or row["error"] != expected:
                raise ValueError("Unexpected missing-listing evidence")
            results[name] = "not_found"
        else:
            results[name] = "review_listing" if status == 200 else "inconclusive"
    return results


def capture(path):
    if path.exists():
        raise FileExistsError("Use a fresh output file")
    report = {"checked_utc": datetime.now(timezone.utc).isoformat(),
              "checks": {name: lookup(*args) for name, args in LOOKUPS.items()}}
    verify(report)
    with path.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--live", type=Path, help="GET four public endpoints and retain a new report")
    group.add_argument("--check", type=Path, help="Replay an existing report offline")
    args = cli.parse_args()
    if args.live:
        capture(args.live)
    with (args.live or args.check).open(encoding="utf8") as stream:
        results = verify(json.load(stream, object_pairs_hook=unique))
    print(json.dumps(results, indent=2))
    print("Public listings only. No ownership, name reservation or publication rights verified.")
    raise SystemExit(0 if all(v == "not_found" for v in results.values()) else 1)
