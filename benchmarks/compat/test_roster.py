"""Offline protocol tests. Synthetic in-memory inputs never constitute website evidence."""
import copy
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roster as r


def plan():
    spec = r.starter()
    spec.update(run_id="dry-run-0001", revision=r.digest("revision")[:40])
    for name, engine in spec["engines"].items():
        engine.update(version="1.5.0", binary_sha256=r.digest(name))
    for cohort in r.COHORTS[1:]:
        for n in range(100):
            key = f"{cohort}-{n}"
            site = r.digest(key)[:32] + ".org"
            row = dict(site=site, url=f"https://{site}/", target_id="receipt", group="travel",
                       language="fr", after=f"Départ {n}", documents=1, subrequests=2,
                       review_sha256=r.digest(["review", key]))
            if cohort == "interaction":
                row.update(button="Voir", before="Départ prévu")
            spec[cohort].append(row)
    return spec


def shard(pins, name, rows):
    result = {k: v for k, v in pins.items() if k != "cohorts"}
    result.update(format=r.RESULT, cohort=name, cohort_sha256=pins["cohorts"][name],
                  attempt=1, cases=[])
    for row in rows:
        answer = r.live.normalize(row["contains"]) if name == "legacy" else row["after"]
        record = dict(result="observed", http=200, documents=1, subrequests=2,
                      clicks=int(name == "interaction"), initialized=True, settled=True,
                      static_match=name == "legacy", script_issues=0, matches=1,
                      answer_sha256=r.text_digest(answer))
        if name == "interaction":
            record.update(before_matches=int(row["before"] is not None),
                          before_sha256=r.text_digest(row["before"]))
        result["cases"].append(dict(id=row["id"], task_sha256=r.digest(row),
                                    observations={k: record.copy() for k in r.ENGINES}))
    return copy.deepcopy(result)


class Roster(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = plan()
        cls.pins, cls.cohorts = r.register(cls.spec)
        cls.reports = [shard(cls.pins, k, v) for k, v in cls.cohorts.items()]

    def score(self, reports):
        return r.score(self.spec, self.pins["registration"], reports)

    def test_legacy_and_complete_denominator(self):
        self.assertEqual(self.cohorts["legacy"], r.live.plan())
        # The original all-ID test plan keeps its pre-extension receipt.
        self.assertEqual(self.pins["registration"],
                         "998f231d506f4e814eed78a39fe937b7b6fe2ecefbc7ad508a20ce3b27b2544f")
        self.assertEqual(len({row["id"] for rows in self.cohorts.values() for row in rows}), 300)
        with self.assertRaises(ValueError):
            r.register(r.starter())
        alone = self.score(self.reports[:1])
        self.assertEqual((alone["planned"], alone["verified"], alone["outcomes"]["missing"]),
                         (300, 100, 200))
        self.assertFalse(alone["gate_90"])
        self.assertEqual(self.score(reversed(self.reports))["verified"], 300)

    def test_class_targets_bind_identity_and_keep_control_gates(self):
        spec = copy.deepcopy(self.spec)
        for name in ("scripted", "interaction"):
            task = spec[name][0]
            del task["target_id"]
            task["target_css"] = "div.quote:nth-child(4) small.author"
        pins, cohorts = r.register(spec)
        self.assertEqual(pins["cohorts"]["legacy"], self.pins["cohorts"]["legacy"])
        for name in ("scripted", "interaction"):
            row = cohorts[name][0]
            self.assertEqual(r.target_selector(row), "body div.quote:nth-child(4) small.author:not(title)")
            self.assertNotEqual(pins["cohorts"][name], self.pins["cohorts"][name])
            report = shard(pins, name, cohorts[name])
            record = report["cases"][0]["observations"]["chrome"]
            self.assertEqual(r.outcome(name, row, record), "pass")
            for update in (dict(matches=2), dict(static_match=True)):
                self.assertEqual(r.outcome(name, row, dict(record, **update)), "control")
            report["cases"][0]["task_sha256"] = r.digest(self.cohorts[name][0])
            with self.assertRaises(ValueError):
                r.score(spec, pins["registration"], [report])
        with self.assertRaises(ValueError):
            r.score(spec, self.pins["registration"], [])

    def test_css_grammar_and_exclusive_targets(self):
        row = dict(self.spec["scripted"][0])
        del row["target_id"]
        for css in (".quote", ".a.b.c:first-child > small.author", "li.item:nth-child(100)",
                    ".board .row > .label .name"):
            with self.subTest(css=css):
                item = r.task(dict(row, target_css=css), "scripted")
                self.assertEqual(r.target_selector(item), "body " + css + ":not(title)")
        for css in (None, [], "", "div", "body .a", "title.name", "#id", ".1bad", ".a.a",
                    ".a.b.c.d", ".x .y .z .r .n", ".x>.y", ".x  .y", ".a > .b ", ".x\n.y",
                    ".x,.y", ".a + .b", ".a ~ .b", ".x[value]", ".x:has(.b)", ".a:first-of-type",
                    ".x:nth-child(0)", ".x:nth-child(01)", ".x:nth-child(101)", ".x:nth-child(odd)",
                    ".x:last-child", ".a/*comment*/.b", ".x >> text=match", ".x\\.y",
                    ".x:nth-child(1):first-child", "." + "x" * 65, " ".join(["." + "x" * 64] * 4)):
            with self.subTest(css=css), self.assertRaises(ValueError):
                r.task(dict(row, target_css=css), "scripted")
        for extra in ({}, {"target_id": "sample", "target_css": ".x"}, {"selector": ".x"},
                      {"selector": ".x", "target_css": ".x"}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                r.task(dict(row, **extra), "scripted")

    def test_css_aliases_cannot_duplicate_a_definition(self):
        spec = copy.deepcopy(self.spec)
        for index, css in enumerate((".quote.featured:first-child", ".featured.quote:nth-child(1)")):
            row = spec["scripted"][index]
            del row["target_id"]
            row.update(target_css=css, after="Same")
        with self.assertRaisesRegex(ValueError, "Duplicate task definition"):
            r.register(spec)

    def test_malformed_duplicate_and_placeholder_rejection(self):
        for change in [
            {"site": "example.org", "url": "https://example.org/"},
            {"site": "python.org", "url": "https://docs.python.org/"},
            {"site": "missing.invalid", "url": "https://missing.invalid/"},
            {"url": "https://127.0.0.1/"}, {"review_sha256": "0" * 64},
            {"after": "TBD"}, {"target_id": "placeholder"}, {"button": "<name>"},
            {"before": "Départ 0"}, {"after": "Départ 1"},
            {"review_sha256": self.spec["scripted"][1]["review_sha256"]},
            {"subrequests": True}, {"documents": 0}, {"action": "submit"},
        ]:
            spec = copy.deepcopy(self.spec)
            spec["interaction"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                r.register(spec)
        for change in [{"format": "v2"}, {"legacy_sha256": "x"}, {"revision": None},
                       {"script_policy": "recover"},
                       {"engines": {}}, {"scripted": self.spec["scripted"][1:]}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                r.register(dict(self.spec, **change))

    def test_identity_and_first_attempt(self):
        bad = self.reports[0]
        for update in [{"attempt": 2}, {"attempt": True}, {"run_id": "another-run"},
                       {"script_policy": "recover"},
                       {"cohort": "scripted"}, {"registration": r.digest("new")},
                       {"engines": {}}, {"revision": r.digest("change")[:40]},
                       {"cases": bad["cases"][:1] * 2},
                       {"cases": [dict(bad["cases"][0], task_sha256=r.digest("wrong"))]}]:
            with self.subTest(change=list(update)), self.assertRaises(ValueError):
                self.score([dict(bad, **update)])
        with self.assertRaises(ValueError):
            self.score([bad, bad])
        changed = copy.deepcopy(self.spec)
        changed["scripted"][0]["after"] = "Arrivée"
        with self.assertRaises(ValueError):
            r.score(changed, self.pins["registration"], [])
        changed = copy.deepcopy(self.reports[1])
        changed["engines"]["edge"]["binary_sha256"] = r.digest("new binary")
        with self.assertRaises(ValueError):
            self.score([changed])

    def test_absent_initial_target_and_malformed_counter(self):
        spec = copy.deepcopy(self.spec)
        spec["interaction"][0]["before"] = None
        pins, cohorts = r.register(spec)
        report = shard(pins, "interaction", cohorts["interaction"])
        scored = r.score(spec, pins["registration"], [report])
        self.assertEqual(scored["verified"], 100)
        self.assertEqual(scored["cohorts"]["interaction"]["sha256"], pins["cohorts"]["interaction"])
        report["cases"][0]["observations"]["dashdom"]["matches"] = True
        with self.assertRaises(ValueError):
            r.score(spec, pins["registration"], [report])

    def test_preconditions_state_and_requests(self):
        reports = copy.deepcopy(self.reports)
        scripted = reports[1]["cases"]
        scripted[0]["observations"]["chrome"]["static_match"] = True
        del scripted[1]["observations"]["edge"]
        scripted[2]["observations"]["dashdom"]["matches"] = 2
        scripted[3]["observations"]["dashdom"]["subrequests"] = 1
        scripted[4]["observations"]["dashdom"]["answer_sha256"] = r.digest("different")
        actions = reports[2]["cases"]
        for n, change in enumerate([{"clicks": 2}, {"before_sha256": None},
                                    {"initialized": False}, {"settled": False},
                                    {"before_matches": 2}, {"script_issues": 1}]):
            actions[n]["observations"]["dashdom"].update(change)
        summary = self.score(reports)
        self.assertEqual(summary["verified"], 289)
        self.assertEqual(summary["outcomes"]["unverified"], 2)
        self.assertFalse(summary["complete"])
        self.assertFalse(summary["gate_90"])

    def test_gate_requires_270_and_no_missing_evidence(self):
        reports = copy.deepcopy(self.reports)
        cases = reports[0]["cases"]
        for row in cases[:30]:
            row["observations"]["dashdom"] = {"result": "unavailable"}
        self.assertTrue(self.score(reports)["gate_90"])
        cases[30]["observations"]["firefox"] = {"result": "failed"}
        summary = self.score(reports)
        self.assertFalse(summary["gate_90"])
        self.assertEqual(summary["verified"], 269)
        self.assertEqual(summary["outcomes"]["unavailable"], 30)

    def test_strict_json(self):
        for raw in [b'{"a":2,"a":3}', b" " * (r.BOUND + 1)]:
            path = Mock()
            path.open.return_value = io.BytesIO(raw)
            with self.assertRaises(ValueError):
                r.read(path)
        self.assertNotIn("Départ", json.dumps(self.score(self.reports), ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
