"""Exercise registration with test_roster's synthetic data in a temporary private directory."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import review_tasks as reviews
import roster
import test_roster


class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = test_roster.plan()
        cls.identity = dict(cls.spec, scripted=[], interaction=[])

    def setUp(self):
        stage = tempfile.TemporaryDirectory()
        self.addCleanup(stage.cleanup)
        root = Path(stage.name)
        self.notes = root / "notes"
        self.notes.mkdir()
        self.draft = root / "draft.json"
        self.output = root / "plan.json"

    def sample(self, name="scripted", index=0):
        item = reviews.template(name)
        item["task"] = dict(self.spec[name][index])
        del item["task"]["review_sha256"]
        item["review"] = {k: f"Synthetic test field {k}" for k in item["review"]}
        item["review"].update(reviewed_on="2025-02-02", reviewer_ref="unit-test")
        return item

    def submit(self, item):
        self.draft.write_text(json.dumps(item), encoding="utf-8")
        return reviews.record(self.notes, self.draft)

    def test_incomplete_counts_are_private_and_never_register(self):
        self.assertFalse(reviews.inspect(self.notes)["definitions_complete"])
        item = self.sample()
        receipt = self.submit(item)
        status = reviews.inspect(self.notes)
        self.assertEqual(status["cohorts"]["scripted"]["missing"], 99)
        self.assertEqual(status["cohorts"]["interaction"]["missing"], 100)
        self.assertNotIn("unit-test", json.dumps(status))
        self.assertNotIn(item["task"]["url"], json.dumps(receipt))
        with self.assertRaises(ValueError):
            reviews.assemble(self.notes, self.identity, self.output)
        self.assertFalse(self.output.exists())

    def test_strict_notes_and_task_validation(self):
        for patch in [{"permission": "TBD"}, {"control": ""}, {"reviewed_on": "2999-01-01"},
                      {"action_scope": None}, {"request_basis": "Synthetic test field purpose"}]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                item = self.sample("interaction")
                item["review"].update(patch)
                self.submit(item)
        for patch in [{"review_sha256": roster.digest("copied")}, {"subrequests": True},
                      {"site": "python.org", "url": "https://www.python.org/"}]:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                item = self.sample()
                item["task"].update(patch)
                self.submit(item)
        self.draft.write_text('{"cohort":1,"cohort":2}', encoding="utf-8")
        with self.assertRaises(ValueError):
            reviews.record(self.notes, self.draft)
        self.assertFalse(list(self.notes.iterdir()))

    def test_exclusive_files_duplicate_sites_and_definition_checks(self):
        item = self.sample()
        key = self.submit(item)["review_sha256"]
        path = self.notes / (key + ".json")
        raw = path.read_bytes()
        self.assertEqual(reviews.sha256(raw).hexdigest(), key)
        with self.assertRaises(FileExistsError):
            reviews.create(path, b"")
        self.assertEqual(raw, path.read_bytes())
        other = self.sample(index=1)
        other["task"]["after"] = item["task"]["after"]
        with self.assertRaises(ValueError):
            self.submit(other)
        other = self.sample("interaction")
        for field in ("site", "url"):
            other["task"][field] = item["task"][field]
        with self.assertRaises(ValueError):
            self.submit(other)
        path.write_bytes(raw + b" ")
        with self.assertRaises(ValueError):
            reviews.inspect(self.notes)

    def test_class_reviews_use_exactly_one_target_and_bind_its_spelling(self):
        for name in reviews.NEW:
            draft = reviews.template(name, "css")
            self.assertIn("target_css", draft["task"])
            self.assertNotIn("target_id", draft["task"])
            item = self.sample(name)
            item["task"]["target_css"] = ".row:first-child > .time"
            with self.assertRaises(ValueError):
                reviews.definition(item)
            del item["task"]["target_id"]
            original = self.submit(item)["review_sha256"]
            item["task"]["target_css"] = ".row:nth-child(1) > .time"
            self.assertNotEqual(original, reviews.definition(item)[1]["review_sha256"])
            other = self.sample(name, 1)
            del other["task"]["target_id"]
            other["task"].update(target_css=item["task"]["target_css"], after=item["task"]["after"])
            with self.assertRaisesRegex(ValueError, "Repeated definition"):
                self.submit(other)

    def test_complete_set_roundtrips_and_rebinds_changes(self):
        for name in reviews.NEW:
            for index in range(100):
                item = self.sample(name, index)
                if index == 1:
                    del item["task"]["target_id"]
                    item["task"]["target_css"] = ".row:first-child > .time"
                _, row = reviews.definition(item)
                (self.notes / (row["review_sha256"] + ".json")).write_bytes(reviews.encode(item))
        self.assertTrue(reviews.inspect(self.notes)["definitions_complete"])
        receipt = reviews.assemble(self.notes, self.identity, self.output)
        plan = roster.read(self.output)
        pins, _ = reviews.verify_reviews(plan, self.notes)
        self.assertEqual(receipt["registration"], pins["registration"])
        self.assertEqual(pins, roster.register(plan)[0])
        with self.assertRaises(FileExistsError):
            reviews.assemble(self.notes, self.identity, self.output)
        for change in [{"after": "Changed"}, {"review_sha256": roster.digest("other note")}]:
            different = copy.deepcopy(plan)
            different["interaction"][0].update(change)
            roster.register(different)
            with self.assertRaises(ValueError):
                reviews.verify_reviews(different, self.notes)
        record = self.sample("interaction")
        old = reviews.definition(record)[1]["review_sha256"]
        record["review"]["purpose"] = "Synthetic revised purpose"
        self.assertNotEqual(old, reviews.definition(record)[1]["review_sha256"])


if __name__ == "__main__":
    unittest.main()
