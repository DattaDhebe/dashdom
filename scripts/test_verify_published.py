"""Exercise every release verification route with a mocked GitHub CLI."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_published as published


class PublishedTests(unittest.TestCase):
    def setUp(self):
        self.gh = self.enterContext(patch.object(published.subprocess, "run"))
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()

    def fixture(self, version="1.9.0"):
        self.results = self.root / ("v" + version)
        self.downloads = self.results / "downloads"
        self.downloads.mkdir(parents=True)
        self.provenance = dict(version=version, ci="a"*40, installers="b"*40, container="c"*40)
        manifests = published.inventory(version)
        self.installers = manifests["SHA256SUMS-installers"] | {"SHA256SUMS-installers"}
        assets = {}
        for name in sorted(set(manifests).union(*manifests.values())):
            data = ("fixture " + name).encode()
            (self.downloads / name).write_bytes(data)
            assets[name] = sha256(data).hexdigest()
        self.packages = dict(version=version, commit=self.provenance["ci"], assets=assets,
                             workflow="https://github.com/DattaDhebe/dashdom/actions/runs/123", executables={})
        self.save()

    def save(self):
        for name, record in [("packages", self.packages), ("provenance", self.provenance)]:
            (self.results / f"{name}.json").write_text(json.dumps(record), encoding="utf-8")

    def test_public_signer_per_file(self):
        for version in ("1.9.0", "2.0.0", "2.0.1"):
            self.fixture(version)
            self.gh.reset_mock()
            with redirect_stdout(StringIO()) as output:
                published.main([str(self.results), str(self.downloads)])
            self.assertIn(f"all 30 DashDOM v{version} downloads", output.getvalue())
            seen = []
            counts = dict(ci=0, installers=0, container=0)
            for call in self.gh.call_args_list:
                cmd, = call.args
                name = Path(cmd[3]).name
                seen.append(name)
                job = ("installers" if name in self.installers else
                       "container" if "-docker-linux-" in name else "ci")
                counts[job] += 1
                self.assertEqual(cmd, [
                    "gh", "attestation", "verify", str(self.downloads / name),
                    "--repo", "DattaDhebe/dashdom",
                    "--signer-workflow", f"DattaDhebe/dashdom/.github/workflows/{job}.yml",
                    "--source-ref", f"refs/tags/v{version}" if job == "ci" else "refs/heads/main",
                    "--source-digest", self.provenance[job], "--deny-self-hosted-runners",
                ])
                self.assertEqual(call.kwargs, dict(stdin=subprocess.DEVNULL, check=True, timeout=60))
            self.assertCountEqual(seen, self.packages["assets"].keys())
            self.assertEqual(counts, {"ci": 15, "installers": 11, "container": 4})

    def test_invalid_records_fail_before_gh(self):
        self.fixture()
        good = self.provenance
        for changes in (dict(ci="e"*40), dict(installers="main"), dict(container=None),
                        dict(version="1.9.1"), dict(extra="d"*40)):
            self.provenance = {**good, **changes}
            self.save()
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                published.verify(self.results, self.downloads)
        self.provenance = good.copy()
        self.provenance.pop("container")
        self.save()
        with self.assertRaises(ValueError):
            published.verify(self.results, self.downloads)
        self.provenance = good
        self.save()
        for path in self.results.glob("*.json"):
            original = path.read_bytes()
            path.write_bytes(b'{"version":"1.9.0",' + original[1:])
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "Repeated"):
                published.verify(self.results, self.downloads)
            path.write_bytes(original)
        self.fixture("1.8.0")
        with self.assertRaisesRegex(ValueError, "v1.9.0"):
            published.verify(self.results, self.downloads)
        self.gh.assert_not_called()

    def test_all_names_and_bytes_checked_before_gh(self):
        self.fixture()
        assets = self.packages["assets"]
        missing = assets.pop("dashdom-1.9.0.cdx.json")
        self.save()
        with self.assertRaisesRegex(ValueError, "30 release assets"):
            published.verify(self.results, self.downloads)
        assets["other.json"] = missing
        self.save()
        with self.assertRaisesRegex(ValueError, "30 release assets"):
            published.verify(self.results, self.downloads)
        assets["dashdom-1.9.0.cdx.json"] = assets.pop("other.json")
        self.save()
        last = self.downloads / "server.json"
        last.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            published.verify(self.results, self.downloads)
        last.unlink()
        with self.assertRaisesRegex(ValueError, "Missing"):
            published.verify(self.results, self.downloads)
        self.gh.assert_not_called()

    def test_changed_download_during_check(self):
        self.fixture()

        def change(cmd, **kwargs):
            Path(cmd[3]).write_bytes(b"changed")

        self.gh.side_effect = change
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            published.verify(self.results, self.downloads)
        self.gh.assert_called_once()

    def test_verification_errors_never_report_success(self):
        self.fixture()
        for checks in ([FileNotFoundError("gh")], [subprocess.TimeoutExpired("gh", 60)],
                       [None] * 29 + [subprocess.CalledProcessError(1, "gh")]):
            self.gh.reset_mock()
            self.gh.side_effect = checks
            with redirect_stderr(StringIO()), redirect_stdout(StringIO()) as output, \
                    self.assertRaises(SystemExit) as result:
                published.main([str(self.results), str(self.downloads)])
            self.assertNotEqual(result.exception.code, 0)
            self.assertEqual(self.gh.call_count, len(checks))
            self.assertNotIn("Verified", output.getvalue())


if __name__ == "__main__":
    unittest.main()
