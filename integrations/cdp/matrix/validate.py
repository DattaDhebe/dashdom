"""Validate the locked operation list and both smoke clients without a browser."""

import csv
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
VERSION = "1.66.1"
DIGEST = "bf6d933cd67e92c9a4e8d6eb281299badd774b3d0636380463ee5ac9aa7aab1d"
GROUPS = {
    "session": 7, "navigation": 8, "locator": 15, "read": 16, "action": 10,
    "keyboard": 7, "wait": 6, "lifecycle": 6, "frame": 10, "popup": 4,
    "network": 10, "assert": 18,
}


def unique(entries):
    result = {}
    for key, value in entries:
        if key in result:
            raise ValueError(f"duplicate key {key}")
        result[key] = value
    return result


SUITES = ("smoke", "elements", "controls", "journey", "windows")


def expectations(suite):
    file = "expected.json" if suite == "smoke" else suite + ".json"
    return json.loads((HERE / file).read_text(encoding="utf-8"), object_pairs_hook=unique)


def validate(suites=SUITES):
    data = (HERE / "v1.tsv").read_text(encoding="utf-8")
    table = csv.DictReader(data.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
    if table.fieldnames != ["id", "python", "node", "assertion"]:
        raise ValueError("unexpected manifest columns")
    rows = list(table)
    for row in rows:
        if None in row or not all(row.values()) or any(v != v.strip() for v in row.values()):
            raise ValueError(f"malformed entry {row}")
        if not re.fullmatch(r"[a-z]+\.[a-z_]+", row["id"]) or len(row["assertion"]) < 32:
            raise ValueError(f"invalid operation or assertion {row['id']}")
        for client in ("python", "node"):
            api = row[client]
            if not re.fullmatch(r"[A-Z]\w+\.[a-z]\w*(?:\([a-z]+\))?", api):
                raise ValueError(f"invalid API {api}")
            if re.search(r"screen_?shot|viewport|bounding_?box|\.pdf|\.video|have_?css|\.mouse|\.hover", api, re.I):
                raise ValueError(f"rendered API {api}")
    for key in table.fieldnames:
        unique((row[key], row["id"]) for row in rows)
    if Counter(row["id"].split(".")[0] for row in rows) != GROUPS:
        raise ValueError("operation group counts changed")
    digest = sha256((data.rstrip("\n") + "\n").encode()).hexdigest()
    if digest != DIGEST:
        raise ValueError("locked v1 operation definitions changed")
    ids = [row["id"] for row in rows]
    expected = {}
    for suite in suites:
        if suite not in SUITES:
            raise ValueError("unknown matrix suite")
        items = expectations(suite)
        if (not items or set(items) - set(ids) or None in items.values()
                or set(items) & expected.keys()):
            raise ValueError(f"missing, repeated or unknown expectation in {suite}")
        for ext in ("py", "mjs"):
            name = f"{suite}.{ext}"
            source = (HERE / name).read_text(encoding="utf-8")
            checks = re.findall(r'out\["([^"]+)"\]\s*=', source)
            if sorted(checks) != sorted(items):
                raise ValueError(f"missing, repeated or unknown observations in {name}")
        expected.update(items)
    if set(suites) == set(SUITES) and set(expected) != set(ids):
        raise ValueError("missing contract tests")
    return ids, expected


if __name__ == "__main__":
    operations, smoke = validate()
    print(f"v1 verified {len(operations)} definitions in {len(GROUPS)} groups and {len(smoke)} shared expectations.")
    print("No browser operations executed.")
