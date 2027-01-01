"""Check the local comparison protocol without opening sockets or starting browsers."""
from contextlib import nullcontext
from copy import deepcopy
import json
from pathlib import Path
import sys
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import web_api


class Simulated:
    version = "simulated"

    def __init__(self, server, mode=None):
        self.server = server
        self.mode = mode
        self.phases = []

    def read(self, url, task):
        enabled = task["javascript"]
        self.phases.append(enabled)
        self.server.requests += 1
        if self.mode == "static":
            return ["Unexpected"]
        if not enabled:
            return []
        if self.mode == "extra_get":
            self.server.requests += 1
        if self.mode == "error":
            raise ValueError("internal diagnostic")
        if self.mode == "wrong":
            return ["a different answer"]
        return [task["contains"]] * (2 if self.mode == "duplicate" else 1)


class LocalAPI(unittest.TestCase):
    def setUp(self):
        self.server = SimpleNamespace(server_port=1, count_lock=Lock(), requests=0)

    def test_fixtures_are_distinct_and_dynamic(self):
        groups = {"web-api": ("mutation", "response"), "components": ("component",),
                  "definition": ("definition",), "declarative": ("declarative",), "slots": ("slot",),
                  "data": ("storage", "encoding", "stream"), "history": ("history",),
                  "indexed": ("indexed",), "locale": ("locale",)}
        self.assertEqual(set(web_api.SUITES), set(groups))
        plan = []
        for name, suite in web_api.SUITES.items():
            rows = list(suite())
            self.assertEqual({row["group"] for row, _ in rows}, set(groups[name]))
            plan.extend(rows)
        self.assertEqual(len({row["id"] for row, _ in plan}), len(plan))
        self.assertEqual(len({html for _, html in plan}), len(plan))
        for group in (group for names in groups.values() for group in names):
            self.assertEqual(sum(row["group"] == group for row, _ in plan),
                             {"locale": 10, "definition": 4, "declarative": 12, "slot": 16}.get(group, 8))
        for row, html in plan:
            self.assertIsInstance(json.loads(row["contains"]), list)
            self.assertLess(len(row["contains"]), 1000)
            self.assertTrue(row["exact"])
            self.assertEqual(row["selector"], "output#done")
            self.assertNotIn(b'id="done"', html)
            self.assertNotIn(b"fetch(", html)
            self.assertNotIn(b"src=", html)
            self.assertNotIn(b"http:", html)
            self.assertNotIn(b"https:", html)

    def test_initial_shadow_documents_and_lit_share_the_same_builds(self):
        directory = Path(__file__).resolve().parents[2] / "docs/results/declarative-shadow"
        before, after = (json.loads((directory / f"{stage}.json").read_bytes())
                         for stage in ("before", "after"))
        delta = web_api.compare(before, after, "declarative")
        self.assertEqual((delta["selected"], delta["before"], delta["after"]), (12, 2, 12))
        self.assertEqual(delta["lost"], [])
        for stage, report in (("before", before), ("after", after)):
            lit = json.loads((directory / f"lit-{stage}.json").read_bytes())
            self.assertEqual(lit["binary_sha256"]["dashdom"], report["dashdom_sha256"])
            self.assertEqual(lit["checks"]["chrome"]["upgrade"]["version"], report["versions"]["chrome"])
            for case in report["cases"]:
                control = case["id"] in {"declarative-inner-html", "declarative-invalid-host"}
                passed = stage == "after" or control
                self.assertEqual(case["engines"]["dashdom"], "pass" if passed else "content_mismatch")

    def test_saved_slot_notifications(self):
        directory = Path(__file__).resolve().parents[2] / "docs/results/slot-events"
        before, after = (json.loads((directory / f"{stage}.json").read_bytes())
                         for stage in ("before", "after"))
        delta = web_api.compare(before, after, "slots")
        self.assertEqual((delta["selected"], delta["before"], delta["after"]), (16, 0, 16))
        self.assertEqual(delta["lost"], [])
        retained = json.loads((directory / "declarative.json").read_bytes())
        self.assertEqual(retained["dashdom_sha256"], after["dashdom_sha256"])
        self.assertEqual(retained["suite_sha256"], web_api.suite_hash(list(web_api.SUITES["declarative"]())))
        self.assertEqual(retained["summary"]["results"]["dashdom"], {"pass": 12})
        lit = json.loads((directory / "lit-current.json").read_bytes())
        prior = json.loads((directory.parent / "declarative-shadow/lit-after.json").read_bytes())
        for key in ("page_sha256", "runtime_sha256", "archives_sha256", "checks"):
            self.assertEqual(lit[key], prior[key])
        self.assertTrue(lit["passed"])
        self.assertEqual(lit["binary_sha256"]["dashdom"], after["dashdom_sha256"])
        for case in before["cases"]:
            self.assertEqual(case["engines"]["dashdom"], "content_mismatch")
        for report in (before, after):
            for browser in ("chrome", "edge", "firefox"):
                self.assertEqual(report["summary"]["results"][browser], {"pass": 16})

    def test_deferred_indexeddb_retains_all_eight_observations(self):
        directory = Path(__file__).resolve().parents[2] / "docs/results/on-demand-apis"
        before, after = (json.loads((directory / f"indexed-{stage}.json").read_bytes())
                         for stage in ("before", "after"))
        delta = web_api.compare(before, after, "indexed")
        self.assertEqual((delta["selected"], delta["before"], delta["after"]), (8, 8, 8))

    def test_saved_history_and_database_observations(self):
        directory = Path(__file__).resolve().parents[2] / "docs/results/web-api"
        for suite in ("history", "indexed"):
            with self.subTest(suite=suite):
                report = json.loads((directory / f"{suite}.json").read_bytes())
                fixtures = list(web_api.SUITES[suite]())
                self.assertEqual(report["format"], f"dashdom-local-{suite}-v1")
                self.assertEqual(report["public_corpus_credit"], 0)
                self.assertEqual(report["suite_sha256"], web_api.suite_hash(fixtures))
                self.assertEqual(report["summary"], web_api.summarize(report["cases"], report["versions"]))
                self.assertEqual(report["summary"]["verified_by_all_four"], 8)
                self.assertEqual([r["id"] for r in report["cases"]], [row["id"] for row, _ in fixtures])

    def test_saved_component_result_preserves_reference_disagreement(self):
        path = Path(__file__).resolve().parents[2] / "docs/results/web-api/components.json"
        report = json.loads(path.read_bytes())
        fixtures = list(web_api.components())
        self.assertEqual(report["format"], "dashdom-local-components-v1")
        self.assertEqual(report["public_corpus_credit"], 0)
        self.assertEqual(report["suite_sha256"], web_api.suite_hash(fixtures))
        self.assertEqual(report["summary"], web_api.summarize(report["cases"], report["versions"]))
        self.assertEqual(report["summary"]["verified_by_all_four"], 7)
        self.assertEqual([r["id"] for r in report["cases"]], [row["id"] for row, _ in fixtures])
        for row in report["cases"]:
            for engine in ("dashdom", *web_api.REFERENCES):
                differs = row["id"] == "component-html" and engine in ("chrome", "edge")
                self.assertEqual(row["engines"][engine], "content_mismatch" if differs else "pass")

    def test_controls_counts_and_exact_observations(self):
        task, html = next(web_api.cases())
        for mode, result in [(None, "pass"), ("static", "already_present"),
                             ("duplicate", "content_mismatch"), ("wrong", "content_mismatch"),
                             ("extra_get", "request_count"), ("error", "adapter_error")]:
            with self.subTest(mode=mode):
                adapter = Simulated(self.server, mode)
                self.assertEqual(web_api.attempt(self.server, adapter, task, html), result)
                self.assertEqual(adapter.phases, [False] if mode == "static" else [False, True])

    def test_reference_failures_stay_in_the_denominator(self):
        args = SimpleNamespace(dashdom=Path(__file__))
        adapters = {"dashdom": Simulated(self.server)}
        with patch.object(web_api, "engines", return_value=adapters), \
                patch.object(web_api, "replay", return_value=nullcontext(self.server)):
            solo = web_api.run(args)
            self.assertIsNone(solo["summary"]["verified_by_all"])
            self.assertEqual(solo["public_corpus_credit"], 0)
            adapters.update(chrome=Simulated(self.server), edge=None, firefox=Simulated(self.server))
            report = web_api.run(args)
        self.assertEqual(solo["suite_sha256"], report["suite_sha256"])
        self.assertEqual(report["summary"]["verified_by_all_four"], 0)
        self.assertFalse(report["summary"]["all_passed"])
        self.assertEqual(report["summary"]["results"]["edge"], {"launch_failed": 16})
        self.assertNotIn(str(args.dashdom), json.dumps(report))

    def test_compare_requires_complete_matching_reference_evidence(self):
        agents = {k: Simulated(self.server) for k in ("dashdom", *web_api.REFERENCES)}
        with patch.object(web_api, "engines", return_value=agents), \
                patch.object(web_api, "replay", return_value=nullcontext(self.server)):
            after = web_api.run(SimpleNamespace(dashdom=Path(__file__)))
        before = deepcopy(after)
        before["dashdom_sha256"] = "a" * 64
        change = before["cases"][0]
        change["engines"]["dashdom"] = "content_mismatch"
        before["summary"] = web_api.summarize(before["cases"], before["versions"])
        self.assertEqual(web_api.compare(before, after)["gained"], [change["id"]])
        self.assertEqual(web_api.compare(after, before)["lost"], [change["id"]])
        for field, value in [("public_corpus_credit", 1), ("suite_sha256", "9" * 64),
                             ("dashdom_sha256", after["dashdom_sha256"]), ("cases", before["cases"][1:]),
                             ("versions", dict(before["versions"], chrome="changed")),
                             ("summary", after["summary"])]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                web_api.compare(dict(before, **{field: value}), after)
        change["engines"]["edge"] = "no_match"
        before["summary"] = web_api.summarize(before["cases"], before["versions"])
        with self.assertRaises(ValueError):
            web_api.compare(before, after)


if __name__ == "__main__":
    unittest.main()
