"""Check review staging and disposal offline with small local package stand-ins."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_install_reports as installs
import check_registry_consumer as consumer


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


class HostedConsumers(unittest.TestCase):
    def test_report_matches_all_native_candidates(self):
        """Check the recorded job outputs against the reviewed bytes without fetching assets."""
        report = installs.read(consumer.REVIEW.with_name("hosted-consumers.json"))
        review = installs.read(consumer.REVIEW)
        self.assertEqual(report["commit"], "03061dfeaab05702842272b350851f05c78492b5")
        self.assertEqual(report["run"], "https://github.com/DattaDhebe/dashdom/actions/runs/53247512114")
        self.assertEqual(report["failed_attempts"], [dict(runner="macos-15-intel", stage="download",
                                                        job=report["run"] + "/job/164896908198",
                                                        reason="Could not resolve host: github.com")])
        self.assertCountEqual([job["runner"] for job in report["jobs"]], installs.RUNNERS.keys())
        self.assertEqual(len({job["job"] for job in report["jobs"]}), len(installs.RUNNERS))
        for job in report["jobs"]:
            host = installs.RUNNERS[job["runner"]]
            with self.subTest(platform=host):
                link, number = job["job"].rsplit("/", 1)
                self.assertEqual(link, report["run"] + "/job")
                self.assertTrue(number.isdecimal())
                self.assertNotIn(job["job"], [failed["job"] for failed in report["failed_attempts"]])
                wheel = f"dashdom-{consumer.NEW}-py3-none-{consumer.TAGS[host]}.whl"
                expected = dict(platform=host, previous=consumer.OLD, version=consumer.NEW,
                                native_sha256=review["executables"][host], wheel_sha256=review["assets"][wheel],
                                npm_sha256=review["assets"][f"dashdom-{consumer.NEW}.tgz"],
                                fresh=True, upgrade=True, uninstall=True, clients=["Python", "Node"],
                                profiles=["Reader", "browser"])
                self.assertEqual(json.dumps(job["result"], sort_keys=True), json.dumps(expected, sort_keys=True))


class Consumer(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        self.enterContext(patch.object(consumer, "RESULTS", self.root))
        self.enterContext(patch.object(consumer, "REVIEW", self.root / "candidates.json"))
        for version in (consumer.OLD, consumer.NEW):
            package = self.inputs / f"dashdom-{version}.tgz"
            package.write_bytes(version.encode())
            assets = {package.name: digest(package)}
            workers = {}
            for host, tag in consumer.TAGS.items():
                wheel = self.inputs / f"dashdom-{version}-py3-none-{tag}.whl"
                with ZipFile(wheel, "w") as archive:
                    info = f"dashdom-{version}.dist-info"
                    archive.writestr(info + "/METADATA", "Name: dashdom\n\nUsage\n")
                    archive.writestr(info + "/RECORD", "")
                    archive.writestr("worker", host + version)
                assets[wheel.name] = digest(wheel)
                workers[host] = sha256((host + version).encode()).hexdigest()
            report = dict(version=version, assets=assets, executables=workers)
            path = consumer.record(version)
            path.parent.mkdir()
            path.write_text(json.dumps(report))
        self.review = dict(report, stage="local review only")
        for wheel in self.inputs.glob(f"dashdom-{consumer.NEW}-*.whl"):
            candidate = self.root / wheel.name
            with ZipFile(wheel) as archive:
                consumer.python_candidate(archive, candidate, version=consumer.NEW)
            self.review["assets"][wheel.name] = digest(candidate)
        consumer.REVIEW.write_text(json.dumps(self.review))

    def test_only_the_two_matching_pairs_reach_the_consumer(self):
        for host, tag in consumer.TAGS.items():
            with self.subTest(host=host):
                dest = self.root / host
                dest.mkdir()
                summary = consumer.stage(self.inputs, dest, host)
                self.assertEqual(summary["platform"], host)
                self.assertEqual(len(list(dest.glob("*.whl"))), 2)
                for version in (consumer.OLD, consumer.NEW):
                    wheel = dest / f"dashdom-{version}-py3-none-{tag}.whl"
                    ref = self.root if version == consumer.NEW else self.inputs
                    self.assertEqual(digest(wheel), digest(ref / wheel.name))
                    tarball = dest / f"dashdom-{version}.tgz"
                    self.assertEqual(digest(tarball), digest(self.inputs / tarball.name))
                self.assertNotEqual(summary["wheel_sha256"], digest(self.inputs / wheel.name))

    def test_bad_input_or_candidate_stops_before_install(self):
        host = "win32-x64"
        with patch.object(consumer.sdk, "native_host", return_value=host), patch.object(consumer.sdk, "check") as check:
            for name in (f"dashdom-{consumer.NEW}.tgz",
                         f"dashdom-{consumer.NEW}-py3-none-{consumer.TAGS[host]}.whl"):
                changed = dict(self.review, assets={**self.review["assets"], name: "0" * 64})
                consumer.REVIEW.write_text(json.dumps(changed))
                with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                    consumer.verify(self.inputs)
            consumer.REVIEW.write_text(json.dumps(self.review))
            (self.inputs / f"dashdom-{consumer.OLD}.tgz").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                consumer.verify(self.inputs)
            check.assert_not_called()

    def test_fresh_and_upgrade_both_require_uninstall(self):
        with patch.object(consumer.sdk, "native_host", return_value="linux-arm64"), \
                patch.object(consumer.sdk, "check") as check, patch.object(consumer.subprocess, "run") as run:
            consumer.verify(self.inputs)
            run.assert_not_called()
        self.assertEqual([call.kwargs["previous_record"] for call in check.call_args_list],
                         [None, consumer.record(consumer.OLD)])
        for call in check.call_args_list:
            self.assertTrue(call.kwargs["verify_uninstall"])
            self.assertFalse(call.kwargs["published"].exists())
            self.assertEqual(call.kwargs["record"], consumer.REVIEW)

    def test_download_is_separate_and_uses_only_the_pinned_host_assets(self):
        def copy(command, **kwargs):
            url = command[-1]
            version, name = url.split("/")[-2:]
            self.assertIn(version, ("v2.1.0", "v2.1.1"))
            self.assertEqual(url, f"https://github.com/DattaDhebe/dashdom/releases/download/{version}/{name}")
            Path(command[-2]).write_bytes((self.inputs / name).read_bytes())

        folder = self.root / "download"
        with patch.object(consumer.subprocess, "run", side_effect=copy) as run:
            consumer.download(folder, "darwin-arm64")
            self.assertEqual(run.call_count, 4)
            self.assertEqual(len(list(folder.glob("*arm64.whl"))), 2)
            with self.assertRaises(FileExistsError):
                consumer.download(folder, "darwin-arm64")
            (self.inputs / "dashdom-2.1.0.tgz").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                consumer.download(self.root / "another", "darwin-arm64")

    def test_no_removal_outside_a_disposable_environment_or_with_leftovers(self):
        site = self.root / "python"
        site.mkdir()
        (site / "pyvenv.cfg").touch()
        modules = self.root / "node_modules"
        (modules / "dashdom").mkdir(parents=True)
        (modules / ".bin").mkdir()
        (modules / ".bin" / ("dashdom.cmd" if os.name == "nt" else "dashdom")).touch()
        with patch.object(consumer.subprocess, "run") as run:
            remove = consumer.sdk.remove_packages
            with self.assertRaisesRegex(ValueError, "disposable"):
                remove(self.root, {}, "npm", self.root / "elsewhere/bin/python", None)
            run.assert_not_called()
            (site / "dashdom").touch()
            with self.assertRaisesRegex(ValueError, "Python package left"):
                remove(self.root, {}, "npm", site / "bin/python", None)
            (site / "dashdom").unlink()
            with self.assertRaisesRegex(ValueError, "npm package left"):
                remove(self.root, {}, "npm", "python", "uv")
            self.assertIn(str(site), run.call_args_list[-2].args[0])
            self.assertIn("--target", run.call_args_list[-2].args[0])
            self.assertIn("--prefix", run.call_args.args[0])
            self.assertIn("--offline", run.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
