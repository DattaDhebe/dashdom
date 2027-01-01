"""Verify the published loopback trials without launching browsers or a server."""

from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_scheduled_callbacks as scheduled
import check_vue_transition as vue


RESULTS = Path(__file__).resolve().parents[1] / "docs/results/scheduled-callbacks"
REFERENCES = {
    "chrome": ("159.0.8154.112", "4b1329067f1aff5e187ddee67383f26281951f6435569cd5129659b7b429d521"),
    "edge": ("159.0.4402.78", "1a7fa2bbad9290770f9dd025122066455ebb41bc960ae8951168d0db9082de33"),
    "firefox": ("162.0.1", "f89b4b0107ccfaa83d9b43ba1c5a5f2611a92b2f698d7f10bcd3a5fae9299c56"),
    "webkit": ("27.2", "3d7dfaaf2dfbfd6279246acc44471155a6511df81adfa29ec2560897a161f5f9"),
}


def report(name):
    return json.loads((RESULTS / f"{name}.json").read_bytes())


def reference(throwing=False, requests=1):
    return dict(static=dict(exceptions=0, result="absent", requests=1, passed=True),
                scripted=dict(exceptions=int(throwing), result="exact", requests=requests, passed=True))


def native(requests, failure=None, throwing=False):
    common = dict(requests=requests, control=True, passed=failure is None)
    strict = failure or ("javascript" if throwing else "exact")
    return dict(strict=dict(**common, result=strict),
                recover=dict(**common, result=failure or "exact", exceptions=int(throwing and not failure)))


class CallbackReportTests(unittest.TestCase):
    def test_dashdom_builds_match_across_trials(self):
        before = report("before")["binary_sha256"]["dashdom"]
        after = report("after")["binary_sha256"]["dashdom"]
        self.assertEqual(before, "5e72ec36480f7dd50a4de9a7c7139688f00f7616ec6c539d641226c13fd80be6")
        self.assertRegex(after, r"^[a-f0-9]{64}$")
        self.assertNotEqual(before, after)
        self.assertEqual(report("vue-before")["binary_sha256"]["dashdom"], before)
        self.assertEqual(report("vue-after")["binary_sha256"]["dashdom"], after)
        if (RESULTS / "paired.json").exists():
            builds = report("paired")["run"]["builds"]
            for role, digest in (("baseline", before), ("candidate", after)):
                self.assertEqual(builds[role]["sha256"], digest)
                self.assertEqual(builds[role]["server"], dict(name="dashdom", version="2.1.1"))

    def check_trial(self, name, fixed, mode, cases, native_checks, references, **extra):
        trial = report(name)
        hashes = {engine: REFERENCES[engine][1] for engine in references}
        hashes["dashdom"] = trial["binary_sha256"]["dashdom"]
        versions = {engine: REFERENCES[engine][0] for engine in references}
        versions["dashdom"] = "dashdom 2.1.1"
        if mode == "vue_transition_loopback":
            versions["vue"] = "3.5.13"
        expected = dict(mode=mode, public_corpus_credit=0, idle_ms=80, versions=versions,
                        binary_sha256=hashes, checks=dict(dashdom=native_checks, **references),
                        page_sha256={k: sha256(v["html"].encode()).hexdigest() for k, v in cases.items()},
                        passed=fixed, **extra)
        # Compare JSON types as well as values. In Python, False == 0.
        self.assertEqual(json.dumps(trial, sort_keys=True, indent=2), json.dumps(expected, sort_keys=True, indent=2))

    def test_interval_and_frame_trials(self):
        failures = dict(interval="missing_interval", frames="missing_frames",
                        timetable="missing_interval", throwing="missing_interval")
        controls = {name: reference(name == "throwing") for name in failures}
        for name, fixed in (("before", False), ("after", True)):
            with self.subTest(name=name):
                checks = {key: native(2, None if fixed else failure, key == "throwing")
                          for key, failure in failures.items()}
                self.check_trial(name, fixed, "scheduled_callbacks_loopback", scheduled.CASES,
                                 checks, {engine: controls for engine in REFERENCES})

    def test_vue_control_and_transition_trials(self):
        (archive, member, digest), = vue.frameworks.RUNTIMES["vue"]
        self.assertEqual((archive, member), ("vue-3.5.13.tgz", "dist/vue.runtime.global.prod.js"))
        for name, fixed in (("vue-before", False), ("vue-after", True)):
            with self.subTest(name=name):
                checks = dict(control=native(3), transition=native(3, None if fixed else "timeout"))
                chrome = dict(control=reference(requests=2), transition=reference(requests=2))
                self.check_trial(name, fixed, "vue_transition_loopback", vue.CASES, checks, dict(chrome=chrome),
                                 archives_sha256={"3.5.13": digest},
                                 runtime_sha256="c30803c46b41d8bbd0ff02e4a790a06a5e3d7a39f72df3cf380389926044cbd4")


if __name__ == "__main__":
    unittest.main()
