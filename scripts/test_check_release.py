"""Offline fixtures for the post-publication release check."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_release as release


class TestRelease(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.version = "1.99.0"
        self.tag = "v" + self.version
        self.metadata = dict(tag_name=self.tag, draft=False, prerelease=False,
                             html_url=f"{release.REPO}/releases/tag/{self.tag}", assets=[])
        self.hashes = {}
        manifests = release.inventory(self.version)
        for name in sorted(set().union(*manifests.values())):
            self.add(name, name.encode())
        for name, entries in manifests.items():
            self.add(name, "".join(f"{self.hashes[n]}  ./{n}\n" for n in sorted(entries)).encode())

    def add(self, name, data):
        (self.folder / name).write_bytes(data)
        self.hashes[name] = sha256(data).hexdigest()
        url = f"{release.REPO}/releases/download/{self.tag}/{name}"
        self.metadata["assets"].append(dict(name=name, state="uploaded", size=len(data),
                                             digest="sha256:" + self.hashes[name], browser_download_url=url))

    def check(self):
        return release.check_assets(self.version, self.metadata, self.folder)

    def test_complete_inventory(self):
        self.assertEqual(len(self.hashes), 30)
        self.assertIn("dashdom-1.99.0.cdx.json", self.hashes)
        self.assertEqual(self.check(), self.hashes)
        for name in ["v1.99.0", "1.99.0-rc1", "../a", "1..0"]:
            with self.assertRaises(ValueError):
                release.inventory(name)

    def test_release_measurements_include_the_ci_only_runner(self):
        source = (release.render_hosted.ROOT / "docs/results/v1.5.0/hosted.json").read_bytes()
        release.check_measurements(json.loads(source))
        for change, reason in (
            (lambda row: row.update(architecture="AMD64"), "architecture"),
            (lambda row: row.update(system="Linux"), "system"),
            (lambda row: row.update(build_label="debug"), "release builds"),
            (lambda row: row["metrics"].update(executable_bytes=0), "positive executable size"),
            (lambda row: row["metrics"].update(executable_bytes=True), "positive executable size"),
            (lambda row: row["met"].update(executable_bytes=int(row["met"]["executable_bytes"])),
             "Incorrect targets"),
        ):
            report = json.loads(source)
            arm = report["results"][-1]
            self.assertIsNone(arm["release_target"])
            change(arm["measurement"])
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, reason):
                release.check_measurements(report)
        report = json.loads(source)
        report["results"][-1]["job"] = report["results"][-2]["job"]
        with self.assertRaisesRegex(ValueError, "distinct job"):
            release.check_measurements(report)

    def test_inventory_is_versioned_and_bound_to_the_tag(self):
        for version in ("1.4.0", "1.8.9"):
            manifests = release.inventory(version)
            self.assertEqual(len(set(manifests).union(*manifests.values())), 29)
            release.check_source_inventory(self.folder, version, "")
        commit = "a" * 40
        version = "1.9.0"
        path = self.folder / "dashdom-1.9.0.cdx.json"
        manifest = ('[package]\nname="dashdom"\nversion="1.9.0"\n'
                    'description="Sample"\nlicense="MIT"\nrepository="https://example.org/"\n[dependencies]\n')
        lock = 'version=4\n[[package]]\nname="dashdom"\nversion="1.9.0"\n'
        expected = release.source_sbom.generate_files(manifest, lock)
        with patch.object(release.subprocess, "check_output", side_effect=[manifest, lock] * 2) as read:
            path.write_bytes(expected)
            release.check_source_inventory(self.folder, version, commit)
            self.assertEqual([call.args[0][-1] for call in read.call_args_list],
                             [commit + ":Cargo.toml", commit + ":Cargo.lock"])
            path.write_bytes(expected + b"extra")
            with self.assertRaisesRegex(ValueError, "Inventory differs"):
                release.check_source_inventory(self.folder, version, commit)

    def test_wrong_release_or_unpublished_files(self):
        for field, bad in [("tag_name", "v1.0.0"), ("draft", True), ("prerelease", True), ("html_url", "")]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                release.check_assets(self.version, dict(self.metadata, **{field: bad}), self.folder)
        first, *others = self.metadata["assets"]
        for field, bad in [("name", "../remote"), ("state", "new"), ("size", -1),
                           ("browser_download_url", "https://example.org"), ("digest", "sha256:" + "0" * 64)]:
            assets = [dict(first, **{field: bad}), *others]
            with self.subTest(field=field), self.assertRaises(ValueError):
                release.check_assets(self.version, dict(self.metadata, assets=assets), self.folder)
        for assets in (others, [first, first, *others]):
            with self.assertRaises(ValueError):
                release.check_assets(self.version, dict(self.metadata, assets=assets), self.folder)

    def test_changed_local_bytes_and_malformed_manifests(self):
        file = self.folder / "SHA256SUMS"
        body = file.read_bytes()
        file.write_bytes(b"X" + body[1:])
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.check()
        expected = release.inventory(self.version)["SHA256SUMS"]
        line = body.decode().splitlines(keepends=True)[0]
        for text in [line, line + body.decode(), body.decode().replace("./", "../")]:
            with self.assertRaises(ValueError):
                release.check_manifest(text, expected, self.hashes)

    def test_bounded_package_member(self):
        with ZipFile(BytesIO(), "w") as z:
            z.writestr("manifest.json", b"{}")
            self.assertEqual(release.read_member(z, "manifest.json", 2), b"{}")
            with self.assertRaises(ValueError):
                release.read_member(z, "manifest.json", 1)

    def test_installed_clients_match_tagged_sources(self):
        sources = {"dashdom.py": b"python", "dashdom.mjs": b"javascript", "dashdom.d.mts": b"types"}
        with ZipFile(BytesIO(), "w") as wheel:
            wheel.writestr("dashdom/__init__.py", sources["dashdom.py"])
            release.check_sdk(wheel, sources)
            with self.assertRaisesRegex(ValueError, "SDK mismatch"):
                release.check_sdk(wheel, {**sources, "dashdom.py": b"change"})
        data = BytesIO()
        info = {"types": "./dashdom.d.mts", "exports": {
            ".": {"types": "./dashdom.d.mts", "import": "./index.mjs"}}}
        with tarfile.open(mode="w", fileobj=data) as node:
            for name, payload in (("package.json", json.dumps(info).encode()),
                                  ("index.mjs", release.SDK_ENTRY), ("dashdom.mjs", sources["dashdom.mjs"]),
                                  ("dashdom.d.mts", sources["dashdom.d.mts"])):
                member = tarfile.TarInfo("package/" + name)
                member.size = len(payload)
                node.addfile(member, BytesIO(payload))
        data.seek(0)
        with tarfile.open(fileobj=data) as node:
            release.check_sdk(node, sources)
            for name in ("dashdom.mjs", "dashdom.d.mts"):
                with self.assertRaisesRegex(ValueError, "SDK mismatch"):
                    release.check_sdk(node, {**sources, name: b"x" * len(sources[name])})


if __name__ == "__main__":
    unittest.main()
