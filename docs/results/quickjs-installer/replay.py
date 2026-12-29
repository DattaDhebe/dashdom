"""Recompute saved QuickJS measurements offline. Optionally reconstruct their source trees."""
import argparse
from decimal import Decimal
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
from statistics import median
import subprocess
import tarfile

HERE = Path(__file__).resolve().parent
BASE = "5f3cf6e55b3a84b44bdd2fa95107be630234d088"
PINS = {
    "first.json": "b32d408be85a936799a3f7080f64ccf9d5164abeeb6f0ee3fed7a9f8fdcc714a",
    "second.json": "030e78b24dee3e559e780c057ce6a2b223d09cffcd538998591d37dd1c9738d8",
    "installer.patch": "4f38491dc1fcdef54ea30e2cada7379c53c6c39879f8f1af0866f9cee1e68c9a",
    "instrumentation.patch": "d38de415c7078594083942abba303c60f90751c65426da43d1a024f1dce8e217",
}
TEST_SOURCE = {
    "base": "d373f32a4354509349708700f412aeb8ee62d87f05e9adb2cbdfb7a4c49a2e8a",
    "work": "316d836834253021619413f3187c314f25285f03d9aa21d2e3b2e53f40f7cd9a",
}


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def pinned(path, digest):
    raw = path.read_bytes()
    check(sha256(raw).hexdigest() == digest, f"Changed input {path.name}")
    return raw


def table(name, report, count, samples, reverse):
    pairs = report["pairs"]
    check(report["source"] == BASE and report["samples"] == samples
          and len(pairs) == count, "Wrong source or sample count")
    for index, pair in enumerate(pairs):
        order = ["base", "work"]
        if (index % 2 == 1) != reverse:
            order.reverse()
        check(list(pair) == order, "Unexpected pair order")
        for row in pair.values():
            check(len(row["warm"]) == samples, "Missing warm samples")
            for bind, total in [row["cold"], *row["warm"]]:
                check(type(bind) is type(total) is int and 0 < bind <= total, "Invalid intervals")

    for phase in ("cold", "warm"):
        for col, label in enumerate(("bindings", "VM through bindings")):
            def timing(row):
                if phase == "cold":
                    return row["cold"][col]
                return median(sample[col] for sample in row["warm"])

            base = [timing(pair["base"]) for pair in pairs]
            work = [timing(pair["work"]) for pair in pairs]
            ratios = [b / a for a, b in zip(base, work, strict=True)]
            change = round(100 * (median(ratios) - 1), 3)
            wins = sum(ratio < 1 for ratio in ratios)
            expected = dict(base_median_ns=median(base), candidate_median_ns=median(work),
                            median_paired_change_percent=change, candidate_faster_in_pairs=wins,
                            pairs=count)
            check(expected == report["summary"][phase + "_" + report["fields"][col]],
                  "Saved summary disagrees with samples")
            yield (f"| {name} | {phase.title()} {label} | {Decimal(median(base)) / 1_000_000:.3f} | "
                   f"{Decimal(median(work)) / 1_000_000:.3f} | {change:+.3f}% | {wins}/{count} |")


def prepare(directory, report, files, driver):
    directory = directory.resolve()
    directory.mkdir()
    git = ["git", "-c", "core.autocrlf=false", "-c", "protocol.allow=never"]
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1")
    root = subprocess.check_output([*git, "rev-parse", "--show-toplevel"],
                                   cwd=HERE, env=env, text=True).strip()
    source = subprocess.check_output(
        [*git, "archive", "--format=tar", BASE, "--", "src", "Cargo.lock", "Cargo.toml",
         "LICENSE", "README.md"], cwd=root, env=env)
    base = directory / "base"
    with tarfile.open(fileobj=io.BytesIO(source), mode="r:") as archive:
        archive.extractall(base, filter="data")
    pinned(base / "src/web.js", report["installer_sha256"])
    pinned(base / "Cargo.lock", report["lock_sha256"])
    work = directory / "work"
    shutil.copytree(base, work)
    # Apply only inside the two newly extracted trees, even under a checkout.
    env["GIT_CEILING_DIRECTORIES"] = str(directory.parent)
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(key, None)
    for patch, cwd in (("installer.patch", work), ("instrumentation.patch", directory)):
        subprocess.run([*git, "apply", "-"], input=files[patch], cwd=cwd, env=env, check=True)
        if patch == "installer.patch":
            for variant, value in report["script_sha256"].items():
                pinned(directory / variant / "src/script.rs", value)
    for variant, value in TEST_SOURCE.items():
        pinned(directory / variant / "src/script.rs", value)
        (directory / variant / "src/script/quick150.rs").write_bytes(driver)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", type=Path, metavar="NEW_DIR",
                        help="Reconstruct the two library test inputs using local Git objects")
    args = parser.parse_args()
    files = {name: pinned(HERE / name, value) for name, value in PINS.items()}
    first, second = (json.loads(files[key]) for key in ("first.json", "second.json"))
    for key in ("installer_sha256", "driver_sha256", "lock_sha256", "programs", "bytecode",
                "script_sha256", "rustc", "fields", "platform", "architecture"):
        check(first[key] == second[key], f"Different build inputs for {key}")
    driver = pinned(HERE / "quick150.rs", first["driver_sha256"])
    rows = [*table("First", first, 12, 120, False), *table("Reversed", second, 20, 80, True)]
    check("\n".join(rows) in (HERE / "README.md").read_text("utf-8"), "Refresh the results table")
    print("\n".join(rows))
    print("Serialized bytes", first["bytecode"])
    if args.prepare:
        prepare(args.prepare, first, files, driver)
        print("Both clean and instrumented source pins match")


if __name__ == "__main__":
    main()
