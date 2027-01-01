"""Check the supplemental browser reports offline using only in-memory edits."""

from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_framework_references as references


RESULTS = Path(__file__).resolve().parents[1] / "docs/results/framework-clients"


class FrameworkReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report, cls.angular, cls.lit = (
            json.loads((RESULTS / f"{name}.json").read_bytes())
            for name in ("references", "angular-after", "lit-after")
        )

    def test_published_controls_use_the_same_inputs(self):
        self.assertIsNone(references.verify(self.report, self.angular, self.lit))
        self.assertEqual(set(self.report["checks"]), {"edge", "firefox", "webkit"})
        self.assertEqual(self.report["angular_inputs_sha256"], self.angular["inputs_sha256"])
        self.assertEqual(self.report["lit_inputs_sha256"], {
            name: self.lit[name] for name in ("page_sha256", "archives_sha256", "runtime_sha256")
        })

    def reject(self, path, value=None):
        changed = deepcopy(self.report)
        *keys, field = path.split()
        target = changed
        for key in keys:
            target = target[key]
        if value is None:
            del target[field]
        else:
            target[field] = value
        with self.subTest(path=path), self.assertRaises((KeyError, TypeError, ValueError)):
            references.verify(changed, self.angular, self.lit)

    def test_inputs_and_corpus_credit(self):
        for path in ("angular_inputs_sha256 sources package-lock.json", "angular_inputs_sha256 assets /app.js",
                     "lit_inputs_sha256 page_sha256 click", "lit_inputs_sha256 archives_sha256 3.3.3",
                     "lit_inputs_sha256 runtime_sha256"):
            self.reject(path, "a" * 64)
        self.reject("mode", "public")
        self.reject("public_corpus_credit", 1)
        self.reject("public_corpus_credit", False)

    def test_underlying_trials_must_share_the_same_builds(self):
        for engine in ("dashdom", "chrome"):
            lit = deepcopy(self.lit)
            lit["binary_sha256"][engine] = "a" * 64
            with self.subTest(engine=engine), self.assertRaises(ValueError):
                references.verify(self.report, self.angular, lit)

    def test_exact_engine_set_versions_and_fields(self):
        self.reject("checks edge")
        self.reject("checks chrome", self.report["checks"]["edge"])
        self.reject("checks webkit version", "unknown")
        self.reject("checks edge lit render version", "1.2.3")
        self.reject("checks firefox lit click version", "1.2.3")
        for path in ("detail", "checks edge url", "checks firefox angular plain debug", "checks webkit lit click log"):
            self.reject(path, "private")

    def test_complete_angular_and_lit_tasks(self):
        self.reject("checks edge angular fetch")
        self.reject("checks firefox lit render")
        for path, value in (
            ("edge angular xhr result", "output"), ("firefox angular fetch stage", "select"),
            ("webkit angular plain requests", 4), ("edge angular plain clean", 1),
            ("firefox angular xhr passed", False), ("webkit angular fetch passed", 1),
            ("edge lit click phase", "scripted"), ("webkit lit render requests", 3.0),
            ("firefox lit click requests", 4), ("edge lit render passed", 1),
        ):
            self.reject("checks " + path, value)


if __name__ == "__main__":
    unittest.main()
