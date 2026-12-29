"""Read-only paired replay. Only use local filenames, never commands from evidence."""

from datetime import datetime, timedelta
import json
from pathlib import Path, PurePosixPath
import re

from dedicated_build import validate_build
from mcp_client import LIGHTPANDA, LP_SHA256
from report import analyze
from run import sha
from verify_results import check_digest, comparable
from workload import ENGINES, FROZEN_SHA256

ROOT = Path(__file__).resolve().parents[1]
INDEX = "evidence.json"


def evidence_paths(out):
    yield out / "host.json"
    for mode in ("smoke", "compare"):
        yield out / f"{mode}.log"
        phase = out / mode
        if phase.is_symlink():
            raise ValueError(f"unexpected symlink for {mode}")
        yield phase / "raw.jsonl"
        yield phase / "report.json"
        for engine in ENGINES:
            yield phase / f"1-{engine}-0.stderr"
            if mode == "compare":
                yield phase / f"2-{engine}-0.stderr"
                for slot in (0, 1):
                    yield phase / f"parallel-{engine}-{slot}.stderr"


def inventory(out, complete):
    digests = {}
    for path in evidence_paths(out):
        if path.is_symlink():
            raise ValueError(f"unexpected symlink for {path.name}")
        if path.is_file():
            digests[path.relative_to(out).as_posix()] = sha(path)
        elif complete:
            raise ValueError(f"missing evidence file {path.name}")
    return digests


def write_index(out):
    # Preserve whatever was written if a comparison failed halfway through.
    digests = inventory(out, complete=False)
    with (out / INDEX).open("x", encoding="utf-8") as stream:
        json.dump(digests, stream, indent=2, sort_keys=True)
        stream.write("\n")
    return sha(out / INDEX)


def require(condition, detail):
    if not condition:
        raise ValueError(f"inconsistent dedicated benchmark evidence ({detail})")


def validate_manifest(manifest):
    host = manifest["host"]
    require(manifest["exclusive_host_attested"] is True and host["virtualization"] == "none"
            and host["architecture"] == "x86_64" and host["kernel"], "host declaration")
    require(datetime.fromisoformat(manifest["started_utc"]).utcoffset() == timedelta(0), "UTC start")
    require(manifest["workload"] == FROZEN_SHA256 and manifest["lightpanda"] == LIGHTPANDA
            and manifest["lightpanda_sha256"] == LP_SHA256, "workload or Lightpanda pin")
    require(set(manifest["binaries"]) == set(ENGINES) and manifest["binaries"]["lightpanda"] == LP_SHA256
            and re.fullmatch("[a-f0-9]{64}", manifest["binaries"]["dashdom"]), "binary hashes")
    affinity = host["affinity"]
    require(affinity and all(type(n) is int and n >= 0 for n in affinity)
            and sorted(set(affinity)) == affinity, "affinity")
    for key, count in (("cpu.max", 2), ("memory.max", 1)):
        values = host["limits"][key].split()
        require(len(values) == count and all(v.isdecimal() and int(v) > 0 for v in values), key)
    require(set(host["limits"]) == {"cpu.max", "memory.max"}, "limit keys")

    # Recorded paths refer to the originating Linux host. The bundle may
    # have been moved to a different directory or OS for verification.
    commands = manifest["commands"]
    cwd = PurePosixPath(manifest["cwd"])
    python = commands["smoke"][0]
    dest = PurePosixPath(commands["smoke"][-1]).parent
    require(set(commands) == {"smoke", "compare"} and cwd.is_absolute() and dest.is_absolute()
            and PurePosixPath(python).is_absolute(), "command paths")
    for mode in ("smoke", "compare"):
        expected = [python, "-B", "benchmarks/run.py", mode,
                    "--dashdom", str(cwd / "target/release/dashdom"),
                    "--lightpanda", str(cwd / "target/lightpanda"), "--out", str(dest / mode)]
        require(commands[mode] == expected, f"{mode} command")


def check_sources(meta):
    for key, files in (
        ("harness", {p.name: p for p in (ROOT / "benchmarks").glob("*.py")}),
        ("sources", {p.relative_to(ROOT).as_posix(): p
                     for p in (ROOT / "Cargo.toml", *(ROOT / "src").rglob("*")) if p.is_file()}),
    ):
        require(set(meta[key]) == set(files), f"{key} file list")
        for name, path in files.items():
            check_digest(path, meta[key][name])
    check_digest(ROOT / "Cargo.lock", meta["cargo_lock"])


def replay(out, mode, manifest):
    phase = out / mode
    with (phase / "raw.jsonl").open(encoding="utf-8") as src:
        events = [json.loads(line) for line in src]
    require(events and events[0]["kind"] == "meta", f"{mode} header")
    meta = events[0]
    host = manifest["host"]
    argv = manifest["commands"][mode][2:]
    require(meta["mode"] == mode and meta["argv"] == argv, f"{mode} argv")
    require(meta["system"] == "Linux" and meta["arch"] == host["architecture"]
            and meta["platform"].startswith(f"Linux-{host['kernel']}-x86_64")
            and meta["cpu"] and meta["cpu"] == host["cpu"]
            and type(meta["cpu_count"]) is int and meta["cpu_count"] == host["cpu_count"]
            and meta["cpu_count"] > 0, "platform")
    require(meta["limits"] == dict(host["limits"], affinity=host["affinity"]), "resource limits")
    require(tuple(meta["binaries"]) == ENGINES, "paired engines")
    for name in ENGINES:
        binary = meta["binaries"][name]
        require(binary["sha256"] == manifest["binaries"][name] and binary["version"]
                and binary["file"] == argv[argv.index("--" + name) + 1], f"{name} binary")
    require(meta["binaries"]["lightpanda"]["version"] == LIGHTPANDA, "Lightpanda version")
    if "build" in manifest:
        validate_build(manifest["build"], manifest["cwd"], meta, manifest["binaries"]["dashdom"],
                       datetime.fromisoformat(manifest["started_utc"]))
    if mode == "smoke":
        check_sources(meta)
    report = analyze(events)
    require(report["correct"] and report["clean"] and not report.get("missing_usage"), f"{mode} correctness")
    expected = comparable(json.dumps(report, allow_nan=False))
    for saved in (phase / "report.json", out / f"{mode}.log"):
        require(comparable(saved.read_bytes()) == expected, f"{mode} {saved.name}")
    return {k: v for k, v in meta.items() if k not in ("mode", "argv")}, report


def verify(out, pinned=None, *, require_build=False):
    try:
        index = out / INDEX
        require(index.is_file() and not index.is_symlink(), "missing or invalid evidence index")
        digest = sha(index)
        require(pinned is None or digest == pinned, "independently pinned index digest")
        require(inventory(out, complete=True) == json.loads(index.read_bytes()), "file digests")
        manifest = json.loads((out / "host.json").read_bytes())
        validate_manifest(manifest)
        require(not require_build or "build" in manifest, "missing build record")
        smoke_meta, _ = replay(out, "smoke", manifest)
        compare_meta, report = replay(out, "compare", manifest)
        require(smoke_meta == compare_meta, "different smoke and comparison environments")
        return dict(verified=True, accepted=report["accepted"], index_sha256=digest,
                    build_recorded="build" in manifest, commit=smoke_meta.get("commit"),
                    index_pinned=pinned is not None, exclusive_host="operator declaration only",
                    dashdom_sha256=manifest["binaries"]["dashdom"])
    except (KeyError, IndexError, TypeError, AttributeError, ArithmeticError, RecursionError) as exc:
        raise ValueError("malformed dedicated benchmark evidence") from exc
