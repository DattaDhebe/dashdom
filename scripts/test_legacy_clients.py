"""Test the v1.0 replay gate without a native binary, history or network."""

from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_legacy_clients as legacy


class LegacyTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_source_stages_only_verified_files_with_normalized_lines(self):
        files = {name: sha256((name + "\n").encode()).hexdigest() for name in legacy.FILES}
        self.assertEqual(len(files), 6)
        source, output = self.root / "source", self.root / "verified"
        for name in files:
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((name + "\r\n").encode())
        (source / "scripts/extra.py").write_text("bad")
        with patch.object(legacy, "FILES", files):
            legacy.stage(output, source)
            self.assertEqual({f.relative_to(output).as_posix() for f in output.rglob("*") if f.is_file()},
                             set(files))
            self.assertEqual((output / legacy.CLIENTS).read_bytes(), (legacy.CLIENTS + "\n").encode())
            (source / legacy.CLIENTS).write_bytes(b"modified")
            with patch.object(legacy, "replay") as replay:
                report = legacy.check(Path(__file__), source)
                self.assertEqual((report["status"], report["phase"]), ("failed", "source"))
                replay.assert_not_called()

    def test_git_fallback_uses_pinned_objects_and_forbids_fetch(self):
        name = "scripts/v1_contract.json"
        data = (legacy.ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        with patch.object(legacy, "FILES", {name: legacy.FILES[name]}), \
                patch.object(subprocess, "check_output", return_value=data) as show:
            legacy.stage(self.root)
        self.assertEqual((self.root / name).read_bytes(), data)
        self.assertEqual(show.call_args.args[0][-1], f"{legacy.COMMIT}:{name}")
        env = show.call_args.kwargs["env"]
        self.assertEqual((env["GIT_NO_LAZY_FETCH"], env["GIT_ALLOW_PROTOCOL"]), ("1", ""))

    def test_isolated_runner_passes_binary_and_rejects_skipped_test(self):
        client = self.root / legacy.CLIENTS
        client.parent.mkdir(parents=True)
        code = """
import socket, sys, unittest
assert socket.getfqdn("127.0.0.1") == "127.0.0.1"
assert sys.argv.pop(1) == "candidate"
class LiveClients(unittest.TestCase):
    def test_loopback(self):
        self.assertTrue(True)
unittest.main()
"""
        client.write_text(code)
        legacy.replay(self.root, Path("candidate"), legacy.CLIENTS)
        client.write_text(code.replace("self.assertTrue(True)", 'self.skipTest("missing binary")'))
        with self.assertRaises(ValueError):
            legacy.replay(self.root, Path("candidate"), legacy.CLIENTS)

    @patch.object(legacy, "stage")
    @patch.object(subprocess, "run")
    def test_rejects_incomplete_checks_and_changed_binary(self, run, stage):
        binary = Path(__file__)
        run.return_value = subprocess.CompletedProcess([], 0, stdout=b"", stderr=b"")
        self.assertEqual(legacy.check(binary)["phase"], "contract")
        run.return_value = subprocess.CompletedProcess([], 0, stdout=b"Verified 22 MCP tools, ...",
                                                       stderr=b"Ran 1 test in 1s\n\nOK\n")
        with patch.object(legacy, "digest", side_effect=["before", "after"]):
            report = legacy.check(binary)
        self.assertEqual((report["phase"], report["status"]), ("binary", "failed"))
        self.assertEqual(legacy.check(binary)["status"], "passed")
        run.side_effect = subprocess.TimeoutExpired("private", 180)
        report = legacy.check(binary)
        self.assertEqual(report["reason"], "TimeoutExpired")
        self.assertNotIn("private", str(report))


if __name__ == "__main__":
    unittest.main()
