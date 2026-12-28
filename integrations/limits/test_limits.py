"""Exercise the Linux process limiter with local children, without public requests."""

import argparse
import json
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import arguments


WRAPPER = Path(__file__).resolve().with_name("run.py")
BINARY = None
DUMMY = """
import json, mmap, os, resource, signal, sys, time
case = sys.argv[2].split('/')[-1]
if case == "limits":
    print(json.dumps({
        "limits": [resource.getrlimit(kind) for kind in
                   (resource.RLIMIT_CORE, resource.RLIMIT_CPU, resource.RLIMIT_AS)],
        "session": os.getsid(0) == os.getpid(), "args": sys.argv[1:],
    }))
elif case == "cpu":
    while True:
        pass
elif case == "memory":
    try:
        mmap.mmap(-1, 256 * 1024 * 1024)
    except (MemoryError, OSError):
        sys.exit(42)
elif case in ("wall", "finished"):
    # The descendant inherits the output pipes. An orphan would keep the
    # supervisor's caller waiting until the outer test timeout expires.
    if os.fork() == 0:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        time.sleep(12)
        os._exit(0)
    print("spawned", flush=True)
    if case == "finished":
        sys.exit(17)
    time.sleep(12)
"""


class Options(unittest.TestCase):
    def test_only_read_and_crawl_options(self):
        from contextlib import redirect_stderr
        from io import StringIO
        base = ["--binary", "unused"]
        read = ["navigate", "https://example.test/"]
        for bad in (["mcp", "https://example.test/"], ["crawl", "file:///tmp"],
                    ["navigate", "https://user:password@example.test/"],
                    [*read, "--allow-private-network"], [*read, "--profile-dir=foo"],
                    [*read, "--allow-cross-origin-modules"], ["--cpu-seconds", "0", *read],
                    ["--memory-mib", "20", *read], ["--wall-seconds", "-1", *read]):
            with self.subTest(bad=bad), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                arguments([*base, *bad])
        good = ["crawl", "https://example.test/", "--javascript", "--max-pages", "3"]
        self.assertEqual(arguments([*base, *good]).options, good[2:])


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux process limits")
class Processes(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        dummy = Path(temp.name) / "fixture"
        dummy.write_text("#!" + sys.executable + "\n" + DUMMY, encoding="utf-8")
        dummy.chmod(0o700)
        self.base = [sys.executable, "-B", str(WRAPPER), "--binary", str(dummy)]

    def call(self, case, *options):
        return subprocess.run([*self.base, *options, "navigate", "https://example.test/" + case,
                               "--wait-for", "main > a", "--overview"],
                              timeout=8, capture_output=True, text=True)

    def test_limits_session_and_argv(self):
        result = self.call("limits", "--cpu-seconds", "3", "--memory-mib", "128")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "session": True, "limits": [[0, 0], [3, 3], [128 << 20, 128 << 20]],
            "args": ["navigate", "https://example.test/limits", "--wait-for", "main > a", "--overview"],
        })

    def test_address_space_blocks_oversize_mapping(self):
        self.assertEqual(self.call("memory", "--memory-mib", "64").returncode, 42)

    def test_cpu_cap_kills_busy_loop(self):
        self.assertEqual(self.call("cpu", "--cpu-seconds", "1").returncode, 128 + signal.SIGKILL)

    def test_timeout_and_early_exit_stop_descendants(self):
        for case, code in (("wall", 124), ("finished", 17)):
            with self.subTest(case=case):
                result = self.call(case, "--wall-seconds", "1")
                self.assertEqual(result.stdout, "spawned\n")
                self.assertEqual(result.returncode, code, result.stderr)

    def test_interrupt_stops_the_child_group(self):
        import select
        with subprocess.Popen([*self.base, "crawl", "https://example.test/wall"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as job:
            try:
                self.assertTrue(select.select([job.stdout], [], [], 5)[0])
                self.assertEqual(job.stdout.readline(), b"spawned\n")
                job.terminate()
                job.communicate(timeout=5)
                self.assertEqual(job.returncode, 128 + signal.SIGTERM)
            finally:
                if job.poll() is None:
                    job.kill()

    def test_real_binary_rejects_private_destination(self):
        if BINARY is None:
            self.skipTest("Specify --dashdom to check a real executable")
        for command in ("navigate", "crawl"):
            result = subprocess.run([sys.executable, "-B", str(WRAPPER), "--binary", str(BINARY),
                                     command, "http://127.0.0.1:9/", "--json-errors"],
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("code", json.loads(result.stderr)["diagnostic"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    options, extras = parser.parse_known_args()
    BINARY = options.dashdom
    unittest.main(argv=[sys.argv[0], *extras])
