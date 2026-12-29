"""Check OS enforcement of a one-second CPU limit on a disposable local child."""
from pathlib import Path
import signal
import subprocess
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))


def probe():
    # The parent must attach the Windows job before any measured work starts.
    if sys.stdin.buffer.read(1) != b'x':
        sys.exit(2)
    if sys.platform != "win32":
        import resource
        if sys.platform == "darwin":
            from macos_limits import _limits
            _limits(resource, 1, apply=True)
        else:
            from linux_sandbox import _limit_resources
            from worker_budget import resolve_budget
            _limit_resources(resource, resolve_budget(linux_sandbox=True, cpu_seconds=1))
    print("limited", flush=True)
    # A second, independent cap returns normally if OS enforcement fails.
    until = time.process_time() + 4
    while time.process_time() < until:
        sum(range(10000))
    print("completed", flush=True)


class Expiry(unittest.TestCase):
    @unittest.skipUnless(sys.platform in ("win32", "linux", "darwin"), "No worker limits on this OS")
    def test_cpu_limit_stops_child(self):
        job = None
        if sys.platform == "win32":
            from windows_job import WindowsJob
            job = WindowsJob(cpu_seconds=1)
            self.addCleanup(job.close)
        cmd = [sys.executable, "-I", "-B", "-S", str(Path(__file__).resolve()), "--probe"]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
            try:
                if job:
                    job.attach(child)
                output, errors = child.communicate(b'x', timeout=20)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        self.assertEqual(errors, b"")
        self.assertEqual(output.splitlines(), [b"limited"])
        if sys.platform == "win32":
            self.assertNotEqual(child.returncode, 0)
        else:
            self.assertIn(child.returncode, (-signal.SIGKILL, -signal.SIGXCPU))


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        probe()
    else:
        unittest.main()
