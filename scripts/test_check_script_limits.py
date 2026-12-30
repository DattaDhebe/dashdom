"""Offline release-evidence tests with synthetic packages and mocked observations."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_script_limits as check

limits = check.script_limits


def report(version, digest):
    baseline = version == check.BEFORE

    def observe(reader, _, test, profile):
        return limits.expected(test, profile, baseline) if reader is limits.native else "pass"

    with patch.object(limits, "attempt", side_effect=observe):
        engines = dict(dashdom=limits.evaluate(None, "dashdom " + version, baseline))
        for name in check.REFERENCES:
            engines[name] = limits.reference(SimpleNamespace(version="1.2.3"))
    return dict(format="dashdom-local-script-limits-v1", public_corpus_credit=0,
                baseline=baseline, fixture_sha256=limits.suite_digest(), dashdom_sha256=digest,
                engines=engines, verified_by_all=True)


class ScriptLimitArchiveTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.folder = self.root / "v2.1.0"
        self.folder.mkdir()
        self.zips = []
        for version, filename in (("2.0.2", "script-limits-baseline.json"), ("2.1.0", "script-limits.json")):
            package = self.root / ("v" + version)
            package.mkdir(exist_ok=True)
            binary = version.encode()
            digest = sha256(binary).hexdigest()
            archive = self.root / f"dashdom-{version}-x86_64-pc-windows-msvc.zip"
            with ZipFile(archive, "w") as z:
                z.writestr("dashdom.exe", binary)
            self.zips.append(archive)
            manifest = dict(version=version, commit=digest[:40], executables={"win32-x64": digest},
                            assets={archive.name: sha256(archive.read_bytes()).hexdigest()})
            (package / "packages.json").write_text(json.dumps(manifest), encoding="utf-8")
            (package / "provenance.json").write_text(json.dumps(dict(version=version, ci=digest[:40])),
                                                     encoding="utf-8")
            (self.folder / filename).write_bytes(limits.compact(report(version, digest)).encode() + b"\n")
        self.current = self.folder / "script-limits.json"

    def test_replay_and_optional_zip_digests(self):
        check.verify(self.root)
        self.current.write_bytes(self.current.read_bytes().replace(b"\n", b"\r\n"))
        check.verify(self.root, self.zips)
        with self.assertRaisesRegex(ValueError, "Wrong ZIP"):
            check.verify(self.root, self.zips[::-1])
        package = self.folder / "packages.json"
        record = json.loads(package.read_bytes())
        record["executables"]["win32-x64"] = "a" * 64
        package.write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Wrong executable"):
            check.verify(self.root, self.zips)
        with self.assertRaisesRegex(ValueError, "evidence"):
            check.verify(self.root)

    def test_claims_must_match_the_frozen_contract(self):
        raw = self.current.read_bytes()
        for path, invalid in [
            ("public_corpus_credit", False), ("baseline", 0), ("fixture_sha256", "f" * 64),
            ("verified_by_all", 1), ("engines.dashdom.version", "dashdom 2.0.2"),
            ("engines.dashdom.profiles.recover.max_scripts", 64),
            ("engines.dashdom.successful_reads.recover", 5),
            ("engines.dashdom.cases.ordered_97.recover", "read"),
            ("engines.dashdom.expected.module_after_await.recover", "javascript"),
            ("engines.chrome.version", "1.2.4"), ("engines.firefox.cases.ordered_80.static", "output"),
            ("engines.webkit.cases.ordered_64.scripted", "adapter"), ("extra", "private data"),
        ]:
            data = json.loads(raw)
            cursor = data
            *keys, field = path.split(".")
            for key in keys:
                cursor = cursor[key]
            cursor[field] = invalid
            self.current.write_bytes(limits.compact(data).encode() + b"\n")
            with self.subTest(path=path), self.assertRaises(ValueError):
                check.verify(self.root)
        self.current.write_bytes(b'{"baseline":false,' + raw[1:])
        with self.assertRaises(ValueError):
            check.verify(self.root)

    def test_baseline_and_local_fixtures_are_mandatory(self):
        with patch.object(limits, "suite_digest", return_value="b" * 64):
            with self.assertRaisesRegex(ValueError, "Changed"):
                check.verify(self.root)
        (self.folder / "script-limits-baseline.json").write_bytes(self.current.read_bytes())
        with self.assertRaisesRegex(ValueError, "2.0.2"):
            check.verify(self.root)


if __name__ == "__main__":
    unittest.main()
