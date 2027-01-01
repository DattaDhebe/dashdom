"""Replay both recorded rehearsals and reject false public-pilot credit."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import launch_pilot as p


def trial():
    tasks = p.candidates()
    now = datetime(2027, 1, 1, tzinfo=timezone.utc)
    registration = dict(plan_sha256=p.PIN, host_sha256=p.r.digest("synthetic"),
                        registered_at=now.isoformat(), reviews=[])
    for task in tasks:
        registration["reviews"].append(dict(task_sha256=p.r.digest(task),
                                            review_sha256=p.r.digest(["review", task]),
                                            rehearsal_sha256=p.r.digest(["practice", task])))
    rows = []
    for key in p.schedule():
        task = tasks[key["case"] - 1]
        obs = dict(result="observed", http=200, documents=1, subrequests=task["subrequests"],
                   static_match=False, initialized=True, settled=True, script_issues=0, matches=1,
                   clicks=0, answer_sha256=p.r.text_digest(task["after"]))
        rows.append(dict(key, registration=p.r.digest(registration), start=now.isoformat(),
                         finish=(now + timedelta(seconds=3)).isoformat(), observation=obs))
        now += timedelta(seconds=8)
    return registration, rows


class Pilot(unittest.TestCase):
    def test_drafts_and_locked_control(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "questions"
            p.drafts(out)
            self.assertEqual(len(list(out.glob("*-review.json"))), 10)
            for path in out.glob("*-review.json"):
                self.assertTrue(all(v is None for v in p.r.read(path)["review"].values()))
            with self.assertRaises(FileExistsError):
                p.drafts(out)
        first, fixed = p.practice()
        self.assertFalse(first["ready_for_review"])
        self.assertTrue(fixed["ready_for_review"])
        self.assertEqual(fixed["public_corpus_credit"], 0)

    def test_plan_is_not_a_score(self):
        data = p.verify(p.RESULTS / "launch/pilot")
        self.assertEqual([r["untested"] for r in data["rows"]], [10, 10, 10])
        with tempfile.TemporaryDirectory() as root:
            dest = Path(root) / "pilot"
            self.assertEqual(p.plan(dest), data)
            data["rows"][0]["correct"] = 1
            (dest / "report.json").write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                p.verify(dest)

    def test_issues_and_static_matches_are_not_successes(self):
        marker, records = trial()
        records[0]["observation"]["static_match"] = True
        records[1]["observation"]["script_issues"] = 1
        records[2]["observation"]["matches"] = 2
        records[3]["observation"]["subrequests"] += 1
        records[4]["observation"]["clicks"] = 1
        records[5]["observation"] = {"result": "partial"}
        records[6]["observation"] = {"result": "unavailable"}
        records[7]["observation"] = {"result": "timeout"}
        records[8]["observation"]["answer_sha256"] = p.r.text_digest("wrong")
        summary = p.classify(records, marker)["rows"][0]
        self.assertEqual((summary["correct"], summary["partial"], summary["failed"],
                          summary["unavailable"], summary["total"]), (1, 1, 7, 1, 10))

    def test_input_identity_order_and_pacing(self):
        registration, records = trial()
        self.assertEqual(p.classify(records, registration)["rows"][0]["correct"], 10)
        for bad in [records[1:], records[1:] + records[:1], records + records[-1:],
                    records[:1] + records[:1] + records[2:]]:
            with self.assertRaises(ValueError):
                p.classify(bad, registration)
        records[1]["finish"] = records[3]["finish"]
        with self.assertRaises(ValueError):
            p.classify(records, registration)
        with self.assertRaises(ValueError):
            p.classify(records)

    def test_missing_reviews_do_not_qualify(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                p.qualify(Path(folder), Path(folder))


if __name__ == "__main__":
    unittest.main()
