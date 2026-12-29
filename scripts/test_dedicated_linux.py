"""Offline preflight and launch tests. Never start a worker or a hardware job."""

from contextlib import contextmanager, redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from subprocess import CompletedProcess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dedicated_linux as bench
import dedicated_build as builds
import dedicated_evidence as evidence
from test_bench import synthetic_run


def cargo_artifact(root):
    return dict(reason="compiler-artifact", manifest_path=f"{root}/Cargo.toml",
                executable=f"{root}/target/release/dashdom", fresh=False,
                target=dict(name="dashdom", src_path=f"{root}/src/main.rs", kind=["bin"]),
                profile=dict(test=False, debug_assertions=False, opt_level="s"))


def build_record(meta, root="/work"):
    return dict(format=1, command=builds.BUILD, artifact=cargo_artifact(root), cargo="cargo test",
                finished_utc="2025-12-31T23:59:59+00:00", sha256=meta["binaries"]["dashdom"]["sha256"],
                **{key: meta[key] for key in ("commit", "rustc", "sources", "cargo_lock")})


class BuildTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / "target/release/dashdom"
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"fixture")
        self.target.chmod(0o755)
        self.output = self.root / "build.json"
        self.inputs = dict(commit="d" * 40, cargo="cargo test", rustc="rustc test",
                           sources={"src/main.rs": "e" * 64}, cargo_lock="a" * 64)
        self.enterContext(patch.object(builds.platform, "system", return_value="Linux"))
        self.enterContext(patch.object(builds.platform, "machine", return_value="x86_64"))
        self.enterContext(patch.object(builds.os, "geteuid", return_value=1000, create=True))
        self.run = self.enterContext(patch.object(builds.subprocess, "run"))
        self.artifact = cargo_artifact(self.root.as_posix())
        self.run.return_value.stdout = json.dumps(self.artifact) + '\n{"reason":"build-finished","success":true}\n'

    def test_records_reported_release_artifact_and_protects_existing_record(self):
        with patch.object(builds, "build_inputs", return_value=self.inputs):
            self.assertEqual(builds.build(self.root, self.output), bench.sha(self.target))
            with self.assertRaisesRegex(ValueError, "fresh"):
                builds.build(self.root, self.output)
        self.run.assert_called_once()
        self.assertEqual(self.run.call_args.args[0], builds.BUILD)
        self.assertTrue(self.run.call_args.kwargs["check"])
        record = json.loads(self.output.read_bytes())
        self.assertEqual(record["artifact"], self.artifact)
        self.assertEqual(record["sha256"], bench.sha(self.target))
        self.assertEqual(record["sources"], self.inputs["sources"])

    def test_dirty_checkout_or_changes_during_build_cannot_be_recorded(self):
        with patch.object(builds.subprocess, "check_output", return_value=" M src/main.rs"):
            with self.assertRaisesRegex(ValueError, "clean build inputs"):
                builds.build(self.root, self.output)
        self.run.assert_not_called()
        with patch.object(builds, "build_inputs", side_effect=[self.inputs, dict(self.inputs, commit="a" * 40)]):
            with self.assertRaisesRegex(ValueError, "changed during"):
                builds.build(self.root, self.output)
        self.assertFalse(self.output.exists())

    def test_incomplete_build_or_wrong_executable_is_rejected(self):
        with patch.object(builds, "build_inputs", return_value=self.inputs):
            for output in ("", json.dumps(self.artifact),
                           self.run.return_value.stdout.replace("release/dashdom", "debug/dashdom")):
                self.run.return_value.stdout = output
                with self.subTest(output=output), self.assertRaises(ValueError):
                    builds.build(self.root, self.output)
                self.assertFalse(self.output.exists())


class PreflightTests(unittest.TestCase):
    def test_requires_unified_finite_current_group(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "cgroup.controllers").touch()
            group = root / "user.slice" / "bench.scope"
            group.mkdir(parents=True)
            membership = "0::/user.slice/bench.scope\n"
            limits = {"cpu.max": "200000 100000", "memory.max": "2147483648"}
            for name, content in limits.items():
                (group / name).write_text(content + "\n")
            self.assertEqual(bench.read_limits(membership, root), limits)
            for bad in ("1:cpu:/", "0::/../outside", "0::/\n0::/user.slice/bench.scope"):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    bench.read_limits(bad, root)
            for name, bad in (("cpu.max", "max 100000"), ("cpu.max", "200000 0"),
                              ("cpu.max", "1"), ("memory.max", "max"), ("memory.max", "0")):
                (group / name).write_text(bad)
                with self.subTest(limit=bad), self.assertRaises(ValueError):
                    bench.read_limits(membership, root)
                (group / name).write_text(limits[name])

    @patch.object(bench.platform, "system", return_value="Linux")
    @patch.object(bench.platform, "machine", return_value="x86_64")
    @patch.object(bench.os, "geteuid", return_value=1000, create=True)
    @patch.object(bench.subprocess, "run")
    def test_host_checks_fail_closed(self, run, uid, machine, system):
        for platform_name, arch, user in (
                ("Windows", "x86_64", 1000), ("Linux", "aarch64", 1000), ("Linux", "x86_64", 0)):
            system.return_value, machine.return_value, uid.return_value = platform_name, arch, user
            with self.subTest(platform=platform_name, arch=arch, uid=user), self.assertRaises(ValueError):
                bench.check_host()
        run.assert_not_called()
        uid.return_value = 1000
        for code, result in ((0, "kvm"), (0, "docker"), (127, ""), (1, "")):
            run.return_value = CompletedProcess([], code, result, "")
            with self.subTest(result=result), self.assertRaises(ValueError):
                bench.check_host()
        run.return_value = CompletedProcess([], 1, "none\n", "")
        with patch.object(Path, "read_text", return_value="flags : hypervisor"):
            with self.assertRaisesRegex(ValueError, "hypervisor"):
                bench.check_host()
        with patch.object(Path, "read_text", side_effect=["model name : test\nflags : sse", "0::/scope"]), \
                patch.object(bench, "read_limits", return_value={}) as limits, \
                patch.object(bench.os, "sched_getaffinity", return_value={1, 0}, create=True), \
                patch.object(bench.platform, "release", return_value="test"):
            host = bench.check_host()
            self.assertEqual(host["affinity"], [0, 1])
            self.assertEqual(host["cpu"], "test")
            limits.assert_called_once_with("0::/scope", Path("/sys/fs/cgroup"))

    def test_rejects_unverified_binary(self):
        with TemporaryDirectory() as tmp:
            exe = Path(tmp) / "lightpanda"
            exe.write_bytes(b"wrong digest")
            with patch.object(bench.os, "access", return_value=True), self.assertRaisesRegex(
                    ValueError, "Lightpanda"):
                bench.check_binaries({"lightpanda": exe})


class LauncherTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Temporary paths can use 8.3 names on Windows or symlinks on
        # macOS. The launcher writes canonical paths into its plan.
        requested = Path(tmp.name) / "results"
        self.out = requested.resolve()
        self.options = ["--out", str(requested)]
        self.launch = ["run", "--exclusive-host", *self.options]
        self.stdout = StringIO()
        self.enterContext(redirect_stdout(self.stdout))
        self.enterContext(redirect_stderr(StringIO()))
        self.run = self.enterContext(patch.object(bench.subprocess, "run"))
        self.host = self.enterContext(patch.object(bench, "check_host", return_value={}))
        self.binaries = self.enterContext(patch.object(bench, "check_binaries", return_value={}))

    def test_plan_is_offline_and_check_only_reads(self):
        self.assertEqual(bench.main(["plan", *self.options]), 0)
        self.assertEqual(json.loads(self.stdout.getvalue())["lightpanda_sha256"], bench.LP_SHA256)
        self.host.assert_not_called()
        self.binaries.assert_not_called()
        self.assertEqual(bench.main(["check", *self.options]), 0)
        self.host.assert_called_once()
        self.binaries.assert_called_once()
        self.run.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_no_launch_without_attestation_or_valid_host(self):
        with self.assertRaises(SystemExit):
            bench.main(["run", *self.options])
        with patch.object(bench, "workload_digest", return_value="changed"):
            with self.assertRaisesRegex(ValueError, "frozen"):
                bench.main(self.launch)
        self.host.assert_not_called()
        self.host.side_effect = ValueError("VM")
        with self.assertRaisesRegex(ValueError, "VM"):
            bench.main(self.launch)
        self.run.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_smoke_gates_comparison_and_preserves_logs(self):
        self.run.return_value = CompletedProcess([], 5)
        self.assertEqual(bench.main(self.launch), 5)
        self.run.assert_called_once()
        self.assertTrue((self.out / "smoke.log").exists())
        self.assertFalse((self.out / "compare.log").exists())
        with self.assertRaisesRegex(ValueError, "unused"):
            bench.main(self.launch)
        self.run.assert_called_once()

    def test_success_requires_both_phases(self):
        self.run.return_value = CompletedProcess([], 0)
        self.assertEqual(bench.main(self.launch), 0)
        self.assertEqual(self.run.call_count, 2)
        self.assertTrue((self.out / "compare.log").exists())

    def test_stale_binary_stops_launch_and_valid_record_is_included(self):
        path = self.out.parent / "build.json"
        inputs = dict(commit="e" * 40, rustc="rustc test", sources={}, cargo_lock="a" * 64)
        record = build_record(dict(inputs, binaries={"dashdom": {"sha256": "c" * 64}}), str(bench.ROOT))
        path.write_text(json.dumps(record))
        options = [*self.launch, "--build-record", str(path)]
        with patch.object(bench, "build_inputs", return_value=inputs):
            self.binaries.return_value = {"dashdom": "d" * 64}
            with self.assertRaisesRegex(ValueError, "executable differs"):
                bench.main(options)
            self.run.assert_not_called()
            self.assertFalse(self.out.exists())
            self.binaries.return_value = {"dashdom": "c" * 64}
            self.run.return_value = CompletedProcess([], 0)
            self.assertEqual(bench.main(options), 0)
            self.assertEqual(json.loads((self.out / "host.json").read_bytes())["build"], record)

    def test_runs_frozen_harness_and_propagates_comparison_failure(self):
        self.run.side_effect = [CompletedProcess([], 0), CompletedProcess([], 1)]
        self.assertEqual(bench.main(self.launch), 1)
        manifest = json.loads((self.out / "host.json").read_text())
        self.assertTrue(manifest["exclusive_host_attested"])
        self.assertEqual(self.run.call_count, 2)
        for call, mode in zip(self.run.call_args_list, ("smoke", "compare")):
            self.assertEqual(call.kwargs["cwd"], bench.ROOT)
            self.assertEqual(call.args[0], manifest["commands"][mode])
            self.assertEqual(call.args[0], [
                sys.executable, "-B", "benchmarks/run.py", mode,
                "--dashdom", str(bench.ROOT / "target/release/dashdom"),
                "--lightpanda", str(bench.ROOT / "target/lightpanda"),
                "--out", str(self.out / mode)])


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Synthetic observations exist only in this temporary test directory.
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.out = Path(tmp.name)
        data = list(synthetic_run())
        meta = data[0]
        root = bench.ROOT
        sources = {p.relative_to(root).as_posix(): bench.sha(p)
                   for p in (root / "Cargo.toml", *(root / "src").rglob("*")) if p.is_file()}
        meta.update(platform="Linux-6.8.0-x86_64-with-glibc2.39", cpu="test", cpu_count=4,
                    commit="c" * 40, python="test", rustc="rustc test", sources=sources,
                    cargo_lock=bench.sha(root / "Cargo.lock"),
                    harness={p.name: bench.sha(p) for p in (root / "benchmarks").glob("*.py")})
        host = dict(kernel="6.8.0", architecture="x86_64", virtualization="none", cpu="test", cpu_count=4,
                    limits=meta["limits"].copy(), affinity=[1, 2])
        meta["limits"]["affinity"] = host["affinity"]
        binaries = {"dashdom": "a" * 64, "lightpanda": bench.LP_SHA256}
        paths = {"dashdom": "/work/target/release/dashdom", "lightpanda": "/work/target/lightpanda"}
        for name, path in paths.items():
            meta["binaries"][name] = dict(file=path, sha256=binaries[name],
                                          version="test" if name == "dashdom" else bench.LIGHTPANDA)
        manifest = dict(host=host, commands={}, exclusive_host_attested=True, binaries=binaries,
                        cwd="/work", started_utc="2026-01-01T00:00:00+00:00", workload=bench.FROZEN_SHA256,
                        lightpanda=bench.LIGHTPANDA, lightpanda_sha256=bench.LP_SHA256)
        for mode in ("smoke", "compare"):
            command = ["/usr/bin/python3", "-B", "benchmarks/run.py", mode, "--dashdom", paths["dashdom"],
                       "--lightpanda", paths["lightpanda"], "--out", "/work/results/" + mode]
            manifest["commands"][mode] = command
            meta.update(argv=command[2:], mode=mode)
            events = data if mode == "compare" else [e for e in data if e["kind"] in ("meta", "complete")
                                                      or (e.get("trial") == 1 and e.get("block", 0) == 0)]
            phase = cls.out / mode
            phase.mkdir()
            for e in events:
                if e["kind"] == "start":
                    (phase / f"{e['trial']}-{e['engine']}-{e['slot']}.stderr").touch()
            raw = "".join(json.dumps(e) + "\n" for e in events)
            (phase / "raw.jsonl").write_text(raw, encoding="utf-8")
            report = json.dumps(evidence.analyze(events))
            (phase / "report.json").write_text(report)
            (cls.out / f"{mode}.log").write_text(report)
        (cls.out / "host.json").write_text(json.dumps(manifest))
        cls.digest = bench.write_index(cls.out)

    @contextmanager
    def modified(self, path, data, refresh=True):
        file = self.out / path
        index = self.out / evidence.INDEX
        old, old_index = file.read_bytes(), index.read_bytes()
        try:
            file.write_bytes(data)
            if refresh:
                index.write_text(json.dumps(evidence.inventory(self.out, complete=True)))
            yield
        finally:
            file.write_bytes(old)
            index.write_bytes(old_index)

    def test_relocated_replay_preserves_evidence_without_dispatch(self):
        stdout = StringIO()
        with redirect_stdout(stdout), patch.object(bench.subprocess, "run") as run:
            self.assertEqual(bench.main(["verify", "--out", str(self.out), "--index-sha256", self.digest]), 0)
            run.assert_not_called()
        result = json.loads(stdout.getvalue())
        self.assertTrue(result["verified"] and result["accepted"] and result["index_pinned"])
        self.assertFalse(result["build_recorded"])
        self.assertEqual(bench.sha(self.out / evidence.INDEX), self.digest)
        self.assertEqual(evidence.inventory(self.out, True), json.loads((self.out / evidence.INDEX).read_bytes()))

    def test_build_record_is_optional_for_legacy_runs_and_strictly_checked_when_present(self):
        with self.assertRaisesRegex(ValueError, "missing build record"):
            evidence.verify(self.out, require_build=True)
        header = json.loads((self.out / "smoke/raw.jsonl").read_bytes().splitlines()[0])
        manifest = json.loads((self.out / "host.json").read_bytes())
        record = build_record(header)
        with self.modified("host.json", json.dumps(dict(manifest, build=record)).encode()):
            with patch.object(bench.subprocess, "run") as run:
                self.assertTrue(evidence.verify(self.out, require_build=True)["build_recorded"])
                run.assert_not_called()
        for key, bad in (("command", ["cargo", "build"]), ("sha256", "b" * 64),
                         ("commit", "e" * 40), ("rustc", "rustc other"), ("sources", {}),
                         ("cargo_lock", "9" * 64), ("finished_utc", "2027-01-01T00:00:00+00:00")):
            changed = dict(manifest, build={**record, key: bad})
            with self.subTest(key=key), self.modified("host.json", json.dumps(changed).encode()):
                with self.assertRaises(ValueError):
                    evidence.verify(self.out)

    def test_digest_and_external_pin_reject_modified_logs(self):
        path = "compare/1-lightpanda-0.stderr"
        for refresh in (False, True):
            with self.subTest(refresh=refresh), self.modified(path, b"changed", refresh):
                with self.assertRaisesRegex(ValueError, "digest"):
                    evidence.verify(self.out, self.digest)

    def test_consistent_timing_failure_still_returns_nonzero(self):
        events = [json.loads(line) for line in (self.out / "compare/raw.jsonl").read_bytes().splitlines()]
        for event in events:
            if event["kind"] == "sample" and event["engine"] == "dashdom":
                event["elapsed_ns"] = 110
        report = json.dumps(evidence.analyze(events)).encode()
        raw = b"".join(json.dumps(e).encode() + b"\n" for e in events)
        stdout = StringIO()
        with self.modified("compare/raw.jsonl", raw), self.modified("compare/report.json", report), \
                self.modified("compare.log", report), redirect_stdout(stdout):
            self.assertEqual(bench.main(["verify", "--out", str(self.out)]), 1)
        result = json.loads(stdout.getvalue())
        self.assertTrue(result["verified"])
        self.assertFalse(result["accepted"])

    def test_rejects_changed_manifest_even_with_new_index(self):
        for key, value in (("virtualization", "kvm"), ("affinity", [0]), ("kernel", "other"),
                           ("limits", {"cpu.max": "max 100000", "memory.max": "1000"})):
            manifest = json.loads((self.out / "host.json").read_bytes())
            manifest["host"][key] = value
            with self.subTest(key=key), self.modified("host.json", json.dumps(manifest).encode()):
                with self.assertRaises(ValueError):
                    evidence.verify(self.out)

    def test_checks_both_binaries_commands_sources_and_paired_environment(self):
        name = "smoke/raw.jsonl"
        header, rest = (self.out / name).read_bytes().split(b"\n", 1)
        for key in ("sha256", "argv", "sources", "cpu", "commit"):
            meta = json.loads(header)
            if key == "sha256":
                meta["binaries"]["dashdom"][key] = "b" * 64
            elif key == "argv":
                meta["argv"][0] = "other.py"
            elif key == "sources":
                del meta[key]["Cargo.toml"]
            else:
                meta[key] = "different host"
            with self.subTest(key=key), self.modified(name, json.dumps(meta).encode() + b"\n" + rest):
                with self.assertRaises(ValueError):
                    evidence.verify(self.out)

    def test_rejects_incomplete_raw_data_or_forged_reports(self):
        for name in ("smoke", "compare"):
            raw = f"{name}/raw.jsonl"
            partial = b"\n".join((self.out / raw).read_bytes().splitlines()[:-1])
            for file, value in ((raw, partial), (f"{name}/report.json", b"{}"), (f"{name}.log", b"{}")):
                with self.subTest(file=file), self.modified(file, value), self.assertRaises(ValueError):
                    evidence.verify(self.out)


if __name__ == "__main__":
    unittest.main()
