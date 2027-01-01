"""Record and verify task-specific review notes for the existing public roster, offline."""
import argparse
from collections import Counter
from datetime import date
from hashlib import sha256
from itertools import islice
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roster

NEW = roster.COHORTS[1:]
SIZE = 100
LIMIT = 32 * 1024


def template(name, target="id"):
    roster.require(name in NEW, "Expected scripted or interaction")
    roster.require(target in ("id", "css"), "Expected id or css")
    fields = ["site", "url", "group", "language", "target_" + target, "after", "documents", "subrequests"]
    notes = ["reviewed_on", "reviewer_ref", "purpose", "permission", "control", "request_basis"]
    if name == "interaction":
        fields.extend(["button", "before"])
        notes.append("action_scope")
    return dict(cohort=name, task=dict.fromkeys(fields), review=dict.fromkeys(notes))


def encode(item):
    return (json.dumps(item, ensure_ascii=True, indent=2, sort_keys=True) + "\n").encode()


def definition(item):
    roster.fields(item, ["cohort", "task", "review"])
    name, task, review = item["cohort"], item["task"], item["review"]
    blank = template(name, roster.target_field(task).removeprefix("target_"))
    roster.fields(task, blank["task"])
    roster.fields(review, blank["review"])
    reviewed = date.fromisoformat(roster.string(review["reviewed_on"], r"\d{4}-\d{2}-\d{2}"))
    roster.require(reviewed <= date.today(), "Review date cannot be in the future")
    roster.string(review["reviewer_ref"], r"[A-Za-z0-9][A-Za-z0-9_-]{1,63}")
    notes = [roster.string(review[k]) for k in review if k not in {"reviewed_on", "reviewer_ref"}]
    roster.require(len(set(notes)) == len(notes), "Record each review decision separately")

    # Hash the entire record including cohort, task, request counts and notes.
    raw = encode(item)
    roster.require(len(raw) <= LIMIT, "Review exceeds 32 KiB")
    row = dict(task, review_sha256=sha256(raw).hexdigest())
    roster.task(row, name)
    return name, row


def read_note(path, sealed):
    roster.require(path.is_file() and not path.is_symlink(), "Expected regular review files")
    with path.open("rb") as handle:
        raw = handle.read(LIMIT + 1)
    roster.require(len(raw) <= LIMIT, "Review exceeds 32 KiB")
    item = json.loads(raw.decode("utf-8"), object_pairs_hook=roster.unique)
    if sealed:
        roster.require(path.name == sha256(raw).hexdigest() + ".json" and raw == encode(item),
                       "Review file or digest changed")
    return item


def create(path, contents):
    # A new record cannot overwrite an existing note or operator plan.
    with open(path, "xb", opener=lambda p, flags: os.open(p, flags, 0o600)) as output:
        output.write(contents)


def reviewed(directory, extra=None):
    roster.require(directory.is_dir(), "Create a private review directory first")
    paths = list(islice(directory.iterdir(), SIZE * len(NEW) + 1))
    roster.require(len(paths) <= SIZE * len(NEW), "Too many review files")
    rows = {k: [] for k in NEW}
    sites = {row["id"].removeprefix("www.") for row in roster.legacy()}
    definitions = set()

    # Apply the roster's uniqueness rules during partial review too. Full
    # registration still goes through roster.register with the pinned build.
    def add(item):
        name, row = definition(item)
        site = row["site"]
        roster.require(len(rows[name]) < SIZE, "Cohort already full")
        roster.require(not any(site == other or site.endswith("." + other)
                               or other.endswith("." + site) for other in sites),
                       "Repeated or overlapping site")
        key = roster.definition_key(name, row)
        roster.require(key not in definitions, "Repeated definition")
        definitions.add(key)
        sites.add(site)
        rows[name].append(row)

    for path in paths:
        add(read_note(path, sealed=True))
    if extra is not None:
        add(extra)
    for group in rows.values():
        group.sort(key=lambda row: row["site"])
    return rows


def record(directory, draft):
    item = read_note(draft, sealed=False)
    name, row = definition(item)
    reviewed(directory, extra=item)
    key = row["review_sha256"]
    create(directory / (key + ".json"), encode(item))
    return {"cohort": name, "review_sha256": key}


def inspect(directory):
    counts = {}
    for name, rows in reviewed(directory).items():
        counts[name] = {
            "recorded": len(rows), "missing": SIZE - len(rows),
            "groups": dict(Counter(row["group"] for row in rows)),
            "languages": dict(Counter(row["language"] for row in rows)),
        }
    return dict(legacy_plan_sha256=roster.LEGACY, cohorts=counts,
                definitions_complete=all(info["missing"] == 0 for info in counts.values()))


def assemble(directory, identity, destination):
    roster.fields(identity, roster.starter())
    roster.require(all(identity[name] == [] for name in NEW), "Supply an empty starter with build pins")
    plan = dict(identity, **reviewed(directory))
    pins, _ = roster.register(plan)
    raw = encode(plan)
    roster.require(len(raw) <= roster.BOUND, "Plan exceeds registration size limit")
    create(destination, raw)
    return {"registration": pins["registration"]}


def verify_reviews(plan, directory):
    pins, cohorts = roster.register(plan)
    expected = reviewed(directory)
    for name in NEW:
        roster.require(sorted(plan[name], key=lambda row: row["site"]) == expected[name],
                       "Plan differs from the reviewed definitions")
    return pins, cohorts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    draft = actions.add_parser("template")
    draft.add_argument("cohort", choices=NEW)
    draft.add_argument("--target", choices=("id", "css"), default="id")
    for name, files in [("record", ["draft"]), ("inspect", []),
                        ("assemble", ["identity", "output"]), ("verify", ["plan"])]:
        cmd = actions.add_parser(name)
        cmd.add_argument("directory", type=Path)
        for key in files:
            cmd.add_argument(key, type=Path)
    args = parser.parse_args()
    try:
        if args.action == "template":
            result = template(args.cohort, args.target)
        elif args.action == "record":
            result = record(args.directory, args.draft)
        elif args.action == "inspect":
            result = inspect(args.directory)
        elif args.action == "assemble":
            result = assemble(args.directory, roster.read(args.identity), args.output)
        else:
            pins, _ = verify_reviews(roster.read(args.plan), args.directory)
            result = {"registration": pins["registration"]}
    except (ValueError, OSError, RecursionError) as error:
        parser.error(str(error) if not isinstance(error, OSError) else "Cannot read or create study file")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
