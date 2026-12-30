"""Offline checks of the Cargo source inventory and its byte-for-byte CLI check."""
from contextlib import redirect_stderr
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import tomllib
import unittest
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import source_sbom as sbom


def fixture():
    root = dict(name="dashdom", version="1.9.0")
    project = dict(package=dict(root, description="Test application", license="MIT",
                                repository="https://example.invalid/project"),
                   dependencies={"feature": "1", "common": "2"})
    packages = [
        dict(root, dependencies=["feature", "common 2.0.0"]),
        dict(name="feature", version="1.0.0+local", checksum="1" * 64, source=sbom.REGISTRY,
             dependencies=["common 1.0.0"]),
        dict(name="common", version="1.0.0", checksum="2" * 64, source=sbom.REGISTRY),
        dict(name="common", version="2.0.0", checksum="3" * 64, source=sbom.REGISTRY),
    ]
    return project, dict(version=4, package=packages)


class SourceTests(unittest.TestCase):
    def test_repository_inventory_preserves_every_checksum_and_edge(self):
        raw = sbom.generate()
        self.assertEqual(raw, sbom.generate())
        self.assertNotIn(b"\r", raw)
        self.assertNotIn(str(sbom.ROOT).encode(), raw)
        bom = json.loads(raw)
        self.assertEqual((bom["bomFormat"], bom["specVersion"], bom["version"]), ("CycloneDX", "1.5", 1))
        meta = bom["metadata"]
        root = meta["component"]
        self.assertEqual(root["type"], "application")
        properties = {p["name"]: p["value"] for p in meta["properties"]}
        self.assertIn("Cargo.lock", properties["dashdom:inventory:scope"])
        self.assertIn("binary contents", properties["dashdom:inventory:limitations"])
        for name in ("Cargo.toml", "Cargo.lock"):
            text = (sbom.ROOT / name).read_text(encoding="utf-8")
            self.assertEqual(properties[f"dashdom:source:{name}:lf-sha256"], sha256(text.encode()).hexdigest())
        locked = tomllib.loads((sbom.ROOT / "Cargo.lock").read_text(encoding="utf-8"))["package"]
        rows = [root, *bom["components"]]
        self.assertEqual(len(rows), len(locked))
        by_name = {(c["name"], c["version"]): c for c in rows}
        graph = {d["ref"]: d["dependsOn"] for d in bom["dependencies"]}
        self.assertEqual(len(graph), len(bom["dependencies"]))
        self.assertEqual(set(graph), {c["bom-ref"] for c in rows})
        for crate in locked:
            item = by_name[crate["name"], crate["version"]]
            self.assertEqual(item["purl"], item["bom-ref"])
            self.assertEqual(unquote(item["purl"]), f"pkg:cargo/{crate['name']}@{crate['version']}")
            if "source" in crate:
                self.assertEqual(item["type"], "library")
                self.assertEqual(item["hashes"], [{"alg": "SHA-256", "content": crate["checksum"]}])
            else:
                self.assertEqual(item, root)
            targets = []
            for dep in crate.get("dependencies", []):
                target, = [c["purl"] for (n, v), c in by_name.items() if dep in (n, f"{n} {v}")]
                targets.append(target)
            self.assertEqual(graph[item["purl"]], sorted(targets))

    def test_version_qualification_and_stable_graph_order(self):
        project, lock = fixture()
        bom = sbom.inventory(project, lock)
        graph = {d["ref"]: d["dependsOn"] for d in bom["dependencies"]}
        feature = "pkg:cargo/feature@1.0.0%2Blocal"
        self.assertEqual(graph[feature], ["pkg:cargo/common@1.0.0"])
        self.assertEqual(graph["pkg:cargo/dashdom@1.9.0"], ["pkg:cargo/common@2.0.0", feature])
        self.assertEqual(graph["pkg:cargo/common@2.0.0"], [])
        lock["package"][0]["dependencies"].reverse()
        lock["package"].reverse()
        self.assertEqual(bom, sbom.inventory(project, lock))

    def test_reject_unknown_or_incomplete_sources(self):
        for change in [
            lambda p: p[0].update(version="1.8.0"),
            lambda p: p[1].update(source="git+https://example.invalid"),
            lambda p: p[1].pop("source"),
            lambda p: p[1].pop("checksum"),
            lambda p: p[1].update(checksum="z" * 64),
            lambda p: p[1].update(name="bad/name"),
            lambda p: p[1].update(dependencies=["common"]),
            lambda p: p[1].update(dependencies=["unknown"]),
            lambda p: p[1].update(dependencies=[]),
            lambda p: p[1]["dependencies"].append("common 1.0.0"),
            lambda p: p.append(dict(p[2])),
        ]:
            project, lock = fixture()
            change(lock["package"])
            with self.subTest(change=change), self.assertRaises(ValueError):
                sbom.inventory(project, lock)
        project, lock = fixture()
        with self.assertRaises(ValueError):
            sbom.inventory(project, dict(lock, version=3))
        project["dependencies"]["missing"] = "1"
        with self.assertRaises(ValueError):
            sbom.inventory(project, lock)

    def test_checkout_paths_and_line_endings_do_not_change_bytes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("Cargo.toml", "Cargo.lock"):
                text = (sbom.ROOT / name).read_text(encoding="utf-8")
                (root / name).write_bytes(text.replace("\n", "\r\n").encode())
            self.assertEqual(sbom.generate(root), sbom.generate())

    def test_cli_checks_exact_bytes_without_overwriting(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "source.cdx.json"
            sbom.main(["--output", str(path)])
            sbom.main(["--check", str(path)])
            self.assertEqual(path.read_bytes(), sbom.generate())
            path.write_bytes(path.read_bytes() + b"extra")
            for flag in ("--check", "--output"):
                with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as failure:
                    sbom.main([flag, str(path)])
                self.assertNotEqual(failure.exception.code, 0)
            self.assertTrue(path.read_bytes().endswith(b"extra"))


if __name__ == "__main__":
    unittest.main()
