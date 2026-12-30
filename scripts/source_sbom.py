"""Emit a deterministic CycloneDX 1.5 inventory of this project's Cargo.lock.

Uses the single local application and checksummed crates.io sources in a v4
lockfile. No Cargo invocation, registry access or target selection is involved.
The graph includes all locked dependencies across targets and features.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import tomllib
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = "registry+https://github.com/rust-lang/crates.io-index"


def component(package, kind):
    name, version = package["name"], package["version"]
    if not (re.fullmatch(r"[A-Za-z0-9_-]+", name)
            and re.fullmatch(r"\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?(?:\+[A-Za-z0-9.-]+)?", version, re.ASCII)):
        raise ValueError("Invalid Cargo package identity")
    ref = f"pkg:cargo/{name}@{quote(version, safe='')}"
    return {"type": kind, "bom-ref": ref, "purl": ref, "name": name, "version": version}


def inventory(project, lock):
    """Resolve Cargo's short and version-qualified dependency names without guessing."""
    if type(lock.get("version")) is not int or lock["version"] != 4 or set(lock) != {"version", "package"}:
        raise ValueError("Expected a version 4 Cargo.lock")
    package = project["package"]
    app = component(package, "application")
    app.update(description=package["description"], licenses=[{"expression": package["license"]}],
               externalReferences=[{"type": "vcs", "url": package["repository"]}])
    libraries, pending, aliases = {}, {}, {}
    for crate in lock["package"]:
        if set(crate) - {"name", "version", "source", "checksum", "dependencies"}:
            raise ValueError("Unsupported lockfile package fields")
        item = component(crate, "library")
        ref = item["bom-ref"]
        if ref in pending:
            raise ValueError("Duplicate Cargo package")
        if ref == app["bom-ref"]:
            if "source" in crate or "checksum" in crate:
                raise ValueError("Expected the local application")
        else:
            if crate.get("source") != REGISTRY:
                raise ValueError("Only checksummed crates.io dependencies are supported")
            checksum = crate.get("checksum", "")
            if not re.fullmatch("[a-f0-9]{64}", checksum):
                raise ValueError("Missing or invalid crate checksum")
            item["hashes"] = [{"alg": "SHA-256", "content": checksum}]
            libraries[ref] = item
        name = crate["name"]
        aliases[name] = None if name in aliases else ref
        aliases[f"{name} {crate['version']}"] = ref
        pending[ref] = crate.get("dependencies", [])

    root = app["bom-ref"]
    if root not in pending:
        raise ValueError("Cargo.toml and Cargo.lock disagree on the application")
    graph = {}
    for ref, deps in pending.items():
        if not isinstance(deps, list) or any(not aliases.get(dep) for dep in deps):
            raise ValueError("Missing or ambiguous dependency")
        targets = [aliases[dep] for dep in deps]
        if ref in targets or len(set(targets)) != len(targets):
            raise ValueError("Invalid dependency edge")
        graph[ref] = sorted(targets)
    # This repository has one package and a single [dependencies] table.
    if {libraries[ref]["name"] for ref in graph[root]} != set(project["dependencies"]):
        raise ValueError("Direct dependencies differ from Cargo.toml")
    seen, todo = set(), [root]
    while todo:
        ref = todo.pop()
        if ref not in seen:
            seen.add(ref)
            todo.extend(graph[ref])
    if seen != graph.keys():
        raise ValueError("Unreachable lockfile package")

    return {
        "bomFormat": "CycloneDX", "specVersion": "1.5", "version": 1,
        "metadata": {"component": app, "properties": [
            {"name": "dashdom:inventory:scope",
             "value": "Cargo.lock source packages across targets and features. SHA-256 values come from "
                      "the lockfile and identify registry archives."},
            {"name": "dashdom:inventory:limitations",
             "value": "Excludes toolchains, system libraries, embedded code inventories and other ecosystems. "
                      "Does not establish binary contents, build provenance or signatures."},
        ]},
        "components": [libraries[k] for k in sorted(libraries)],
        "dependencies": [{"ref": k, "dependsOn": graph[k]} for k in sorted(graph)],
    }


def generate(root=ROOT):
    # Normalize checkout line endings. Omit paths, timestamps and random serial numbers.
    manifest, lock = ((root / name).read_text(encoding="utf-8") for name in ("Cargo.toml", "Cargo.lock"))
    return generate_files(manifest, lock)


def generate_files(manifest, lock):
    """Accept LF-normalized source files from a checkout or verified Git commit."""
    bom = inventory(tomllib.loads(manifest), tomllib.loads(lock))
    for name, text in (("Cargo.toml", manifest), ("Cargo.lock", lock)):
        bom["metadata"]["properties"].append({"name": f"dashdom:source:{name}:lf-sha256",
                                               "value": sha256(text.encode("utf-8")).hexdigest()})
    return (json.dumps(bom, sort_keys=True, indent=2) + "\n").encode("utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--output", type=Path, help="Write a new JSON file instead of stdout")
    mode.add_argument("--check", type=Path, help="Require an exact match to an existing file")
    args = parser.parse_args(argv)
    try:
        data = generate()
        if args.check:
            with args.check.open("rb") as source:
                if source.read(len(data) + 1) != data:
                    raise ValueError("Source inventory differs from this checkout")
        elif args.output:
            with args.output.open("xb") as output:
                output.write(data)
        else:
            sys.stdout.buffer.write(data)
    except (KeyError, TypeError, OSError, ValueError) as exc:
        parser.error(f"Could not process source inventory ({exc})")


if __name__ == "__main__":
    main()
