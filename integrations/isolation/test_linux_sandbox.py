"""Check Linux runtime selection and Landlock policy construction using fake file descriptors."""
from pathlib import Path
import stat
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import linux_sandbox as sandbox


WORKER = "/build/target/release/dashdom"
RUNTIMES = {
    "x86_64": ("/lib64/ld-linux-x86-64.so.2", "/lib/x86_64-linux-gnu/"),
    "aarch64": ("/lib/ld-linux-aarch64.so.1", "/lib/aarch64-linux-gnu/"),
}


class RuntimeFixture:
    """Record the descriptors, access masks and architecture the launcher selects."""

    O_PATH, O_CLOEXEC = 1, 2

    def __init__(self, machine, abi=4):
        self.machine = machine
        self.abi = abi
        self.metadata = {WORKER: (1000, stat.S_IFREG | 0o755),
                         "/etc/resolv.conf": (993, stat.S_IFREG | 0o644)}
        self.missing = set()
        self.handles = {}
        self.files = {}
        self.ports = []
        self.installed = False

    def uname(self):
        return SimpleNamespace(machine=self.machine)

    def open(self, path, flags):
        if path in self.missing:
            raise FileNotFoundError
        if flags != self.O_PATH | self.O_CLOEXEC:
            raise AssertionError("Expected a path-only descriptor closed at exec")
        fd = max(self.handles) + 1
        self.handles[fd] = path
        return fd

    def fstat(self, fd):
        uid, mode = self.metadata.get(self.handles[fd], (0, stat.S_IFREG | 0o755))
        return SimpleNamespace(st_mode=mode, st_uid=uid)

    def close(self, fd):
        del self.handles[fd]

    def syscall(self, number, *args):
        if number == sandbox.CREATE_RULESET:
            pointer, _, version = args
            if version:
                return self.abi
            self.handles[100] = "policy"
            self.rights = tuple(pointer._obj)
            return 100
        if number == sandbox.ADD_RULE:
            _, kind, pointer, _ = args
            rule = pointer._obj
            if kind == sandbox.RULE_PATH_BENEATH:
                self.files[self.handles[rule.parent_fd]] = rule.allowed_access
            elif kind == sandbox.RULE_NET_PORT:
                self.ports.append((rule.port, rule.allowed_access))
            else:
                raise AssertionError("Unexpected rule type")
            return 0
        if number == sandbox.RESTRICT_SELF:
            self.installed = True
            return 0
        raise AssertionError("Unexpected policy call")

    def apply(self, isolated_reads=False):
        with patch.object(sandbox, "os", self):
            sandbox.filesystem(self, WORKER, isolated_reads=isolated_reads)


class LinuxRuntimeTests(unittest.TestCase):
    def test_native_loader_and_file_rights_on_each_architecture(self):
        for arch, (loader, libraries) in RUNTIMES.items():
            with self.subTest(arch=arch):
                fixture = RuntimeFixture(arch)
                fixture.apply()
                expected = {WORKER: 5, loader: 5}  # Read and execute.
                expected.update({libraries + name: 4 for name in sandbox.LIBRARIES})
                expected.update({path: 4 for path in sandbox.CONFIG})
                self.assertEqual(fixture.files, expected)
                self.assertEqual(fixture.rights, ((1 << 15) - 1, 1))
                self.assertEqual(fixture.ports, [])
                self.assertTrue(fixture.installed)
                self.assertFalse(fixture.handles)

    def test_isolated_reads_retain_port_and_filesystem_limits_on_newer_abis(self):
        for arch in RUNTIMES:
            for abi in (5, 6):
                with self.subTest(arch=arch, abi=abi):
                    fixture = RuntimeFixture(arch, abi)
                    fixture.apply(isolated_reads=True)
                    expected = ((1 << 16) - 1, 3)
                    self.assertEqual(fixture.rights, expected + ((3,) if abi >= 6 else ()))
                    self.assertEqual(fixture.ports, [(443, 2)])
                    self.assertFalse(fixture.handles)

    def test_loader_and_libraries_require_trusted_regular_files(self):
        for arch, (loader, libraries) in RUNTIMES.items():
            for path in (loader, libraries + "libc.so.6"):
                for uid, mode in ((1000, 0o755), (0, 0o775), (0, 0o757), (0, 0o4755)):
                    with self.subTest(path=path, uid=uid, mode=mode):
                        fixture = RuntimeFixture(arch)
                        fixture.metadata[path] = (uid, stat.S_IFREG | mode)
                        with self.assertRaises(ValueError):
                            fixture.apply()
                        self.assertNotIn(path, fixture.files)
                        self.assertFalse(fixture.installed)
                        self.assertFalse(fixture.handles)

    def test_optional_library_may_be_absent_but_never_a_directory(self):
        for arch, (_, libraries) in RUNTIMES.items():
            with self.subTest(arch=arch):
                path = libraries + "libnss_dns.so.2"
                fixture = RuntimeFixture(arch)
                fixture.missing.add(path)
                fixture.apply()
                self.assertNotIn(path, fixture.files)
                self.assertTrue(fixture.installed)
                self.assertFalse(fixture.handles)
                fixture = RuntimeFixture(arch)
                fixture.metadata[path] = (0, stat.S_IFDIR | 0o755)
                with self.assertRaises(ValueError):
                    fixture.apply()
                self.assertFalse(fixture.installed)
                self.assertFalse(fixture.handles)


if __name__ == "__main__":
    unittest.main()
