"""Offline replay checks for the paired Windows DashDOM build comparison."""

import gzip
import json
from pathlib import Path
from statistics import median
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compare_builds as builds


COST = builds.ROOT / "docs/results/web-api/cost"
SAMPLES = COST / "samples.jsonl.gz"
REPORT = COST / "report.json"


class PublishedWindowsComparisonTests(unittest.TestCase):
    def test_runtime_pool_comparisons_match_both_ten_tab_workloads(self):
        from render_runtime import BASE, FOLDER, INDEXED

        for trial in ("paired", "repeat"):
            report = builds.replay(FOLDER / f"{trial}.jsonl.gz")
            self.assertEqual(report, json.loads((FOLDER / f"{trial}.json").read_bytes()))
            identities = report["run"]["builds"]
            self.assertEqual(identities["baseline"]["sha256"], BASE)
            self.assertEqual(identities["candidate"]["sha256"], INDEXED)

        tabs = json.loads((FOLDER / "sessions.json").read_bytes())
        self.assertEqual(tabs["executable_sha256"], INDEXED)
        self.assertEqual(tabs["sessions_per_worker"], [25] * 4)
        self.assertEqual(tabs["peak_pending_initial_requests"], 100)
        self.assertEqual(tabs["rounds_passed"], 10)
        self.assertEqual(tabs["samples_passed"], 1000)
        self.assertEqual(tabs["samples_failed"] + tabs["samples_incomplete"], 0)
        self.assertEqual(tabs["requests"], 3000)
        self.assertEqual(tabs["checks"], dict.fromkeys(
            ("open", "interact", "revisit", "close", "reopen", "release"), 1000))
        self.assertEqual(tabs["status"], "passed")
        self.assertIs(tabs["clean_exit"], True)
        self.assertLessEqual(tabs["sampled_worker_rss_bytes"]["peak"], 512 * 2**20)
        react = json.loads((FOLDER / "react.json").read_bytes())
        self.assertEqual(react["binary_sha256"], INDEXED)
        previous = json.loads((FOLDER.parent / "message-channels/react-after.json").read_bytes())
        self.assertEqual(previous["binary_sha256"], BASE)
        for field in ("packages", "page_sha256", "checks"):
            self.assertEqual(react[field], previous[field])
        self.assertIs(react["passed"], True)

    def test_scripted_checks_use_the_same_binaries_as_the_timing_trials(self):
        for study, name, before, after in (
            ("jquery", "paired", "baseline", "candidate"),
            ("jquery", "ready-paired", "ready-before", "ready-after"),
            ("scheduled-callbacks", "paired", "before", "after"),
            ("service-navigation", "paired", "before", "after"),
            ("declarative-shadow", "paired", "lit-before", "lit-after"),
            ("slot-events", "paired", "before", "after"),
            ("on-demand-apis", "paired", "dates-before", "dates-after"),
            ("active-tabs", "paired", "blobs-before", "blobs-after"),
            ("mixed-tabs", "paired", "media-before", "media-after"),
            ("framework-clients", "paired", "angular-before", "angular-after"),
            ("framework-clients", "paired", "lit-before", "lit-after"),
            ("blob-reads", "paired", "before", "after"),
            ("date-reads", "paired", "before", "after"),
            ("frame-reads", "paired", "before", "after"),
            ("media-fallback", "paired", "before", "after"),
            ("media-fallback", "repeat", "before", "after"),
            ("selection-reads", "paired", "before", "after"),
            ("selection-reads/on-demand", "paired", "../after", "after"),
            ("worker-blobs", "paired", "before", "after"),
            ("message-channels", "paired", "before", "after"),
            ("message-channels", "repeat", "before", "after"),
        ):
            folder = builds.ROOT / "docs/results" / study
            with self.subTest(study=study, comparison=name):
                report = builds.replay(folder / f"{name}.jsonl.gz")
                self.assertEqual(report, json.loads((folder / f"{name}.json").read_bytes()))
                for side, result in (("baseline", before), ("candidate", after)):
                    recorded = json.loads((folder / f"{result}.json").read_bytes())
                    if study == "slot-events":
                        digest = recorded["dashdom_sha256"]
                    else:
                        digest = recorded["binaries" if study == "worker-blobs" else "binary_sha256"]["dashdom"]
                    self.assertEqual(digest, report["run"]["builds"][side]["sha256"])
                    timing = report["results"][side]
                    self.assertEqual((timing["rounds"], timing["private_samples"]), (80, 1600))

    def test_deferred_apis_share_builds_across_all_workloads(self):
        from compare_startup import check_saved
        from render_deferred import FOLDER, HASHES, load_trials
        import check_date_reads

        def read(name):
            return json.loads((FOLDER / f"{name}.json").read_bytes())

        pins = dict(baseline=HASHES["previous"], candidate=HASHES["new"])
        for name in ("standard", "standard-repeat", "dense", "dense-repeat"):
            trial = check_saved(FOLDER / name, pins, dense=name.startswith("dense"))
            self.assertEqual(trial["run"]["pairs"], 30)
            self.assertEqual(trial["run"]["mode"], "paired")
            self.assertEqual(trial["per_build"]["completed_checks"], 1800)
        self.assertEqual([len(rows) for rows in load_trials().values()], [2, 2])
        initial = read("../date-reads/before")
        for stage, digest in (("before", pins["baseline"]), ("after", pins["candidate"])):
            dates = read(f"dates-{stage}")
            check_date_reads.verify(initial, dates, all_browsers=True)
            self.assertEqual(dates["binary_sha256"]["dashdom"], digest)
            for prefix in ("indexed", "socket"):
                self.assertEqual(read(f"{prefix}-{stage}")["dashdom_sha256"], digest)
        self.assertEqual(read("legacy")["executable_sha256"], pins["candidate"])
        self.assertEqual(read("legacy")["status"], "passed")
        self.assertEqual(read("playwright")["binary_sha256"], pins["candidate"])

    def test_active_tabs_use_the_same_builds_and_preserve_failures(self):
        from compare_startup import check_saved
        from render_active import FOLDER, HASHES, load_trials
        import check_blob_reads
        import check_worker_blobs
        import scale

        def read(name):
            return json.loads((FOLDER / f"{name}.json").read_bytes())

        pins = dict(baseline=HASHES["previous"], candidate=HASHES["new"])
        for name in ("standard", "standard-repeat", "dense", "dense-repeat"):
            trial = check_saved(FOLDER / name, pins, dense=name.startswith("dense"))
            self.assertEqual(trial["run"]["pairs"], 30)
            self.assertEqual(trial["per_build"]["completed_checks"], 1800)
        self.assertEqual([row["status"] for row in load_trials(active=False)], ["passed"] * 4)
        trials = load_trials()
        self.assertEqual([row["status"] for row in trials], ["failed", "passed", "passed", "failed"])
        for row in (trials[0], trials[-1]):
            args = scale.options(["--javascript", "--active-apis", "--sessions", "500", "--max-rss-mib", "1024",
                                  "--sha256", HASHES["previous"], "--check", "unused"])
            with self.assertRaises(ValueError):
                scale.verify(row, scale.plan(args))
        for stage, digest in (("before", pins["baseline"]), ("after", pins["candidate"])):
            blobs, workers = read(f"blobs-{stage}"), read(f"workers-{stage}")
            check_blob_reads.verify(read("../blob-reads/before"), blobs, all_browsers=True)
            check_worker_blobs.verify(read("../worker-blobs/before"), workers)
            self.assertEqual(blobs["binary_sha256"]["dashdom"], digest)
            self.assertEqual(workers["binaries"]["dashdom"], digest)
            for prefix in ("data", "web-api"):
                report = read(f"{prefix}-{stage}")
                self.assertEqual(report["dashdom_sha256"], digest)
                self.assertIs(report["summary"]["all_passed"], True)
        self.assertEqual(read("legacy")["executable_sha256"], pins["candidate"])
        self.assertEqual(read("legacy")["status"], "passed")
        self.assertEqual(read("playwright")["binary_sha256"], pins["candidate"])

    def test_mixed_tabs_replay_both_controls_and_the_memory_stops(self):
        from compare_startup import check_saved
        from render_mixed import FOLDER, HASHES, load_trials
        import scale

        pins = dict(baseline=HASHES["previous"], candidate=HASHES["new"])
        for name in ("standard", "standard-repeat", "dense", "dense-repeat"):
            trial = check_saved(FOLDER / name, pins, dense=name.startswith("dense"))
            self.assertEqual((trial["run"]["mode"], trial["run"]["pairs"]), ("paired", 30))
            self.assertEqual(trial["per_build"]["completed_checks"], 1800)
        for prefix, schema in (("basic", "dashdom-scripted-scale-v1"), ("active", scale.ACTIVE_SCHEMA)):
            rows = load_trials(prefix)
            self.assertEqual([(row["schema"], row["status"]) for row in rows], [(schema, "passed")] * 4)
        self.assertEqual([row["tool_calls"] for row in load_trials("mixed", 450)], [4050] * 4)
        rows = load_trials("mixed")
        self.assertEqual([row["schema"] for row in rows], [scale.MIXED_SCHEMA] * 4)
        self.assertEqual([row["status"] for row in rows], ["failed", "passed", "failed", "failed"])
        # A preserved failure must still be refused by the normal success verifier.
        for row in rows:
            args = scale.options(["--javascript", "--active-apis", "--mixed-apis",
                                  "--sessions", "500", "--max-rss-mib", "1024",
                                  "--sha256", row["executable_sha256"], "--check", "unused"])
            if row["status"] == "failed":
                with self.assertRaisesRegex(ValueError, "Incomplete run"):
                    scale.verify(row, scale.plan(args))
            else:
                scale.verify(row, scale.plan(args))

    def test_mixed_tabs_preserve_browser_results_for_both_builds(self):
        from render_mixed import FOLDER, HASHES
        import check_frame_reads
        import check_media_fallback

        def read(name):
            return json.loads((FOLDER / f"{name}.json").read_bytes())

        for stage, digest in (("before", HASHES["previous"]), ("after", HASHES["new"])):
            for prefix, study, checker in (("frame", "frame-reads", check_frame_reads),
                                           ("media", "media-fallback", check_media_fallback)):
                report = read(f"{prefix}-{stage}")
                checker.verify(read(f"../{study}/before"), report, all_browsers=True)
                self.assertEqual(report["binary_sha256"]["dashdom"], digest)
            # Chrome and Edge disagree with Firefox and DashDOM on component-html.
            # Preserve that exact split as well as the fully agreed cases.
            for suite, prior in (("components", "web-api/components"),
                                 ("definition", "web-api/definition-after"),
                                 ("declarative", "declarative-shadow/after"), ("slots", "slot-events/after")):
                with self.subTest(stage=stage, suite=suite):
                    report, expected = read(f"{suite}-{stage}"), read(f"../{prior}")
                    self.assertEqual(report["dashdom_sha256"], digest)
                    for key in ("format", "suite_sha256", "public_corpus_credit", "cases", "summary"):
                        self.assertEqual(report[key], expected[key])
                    for browser in ("chrome", "edge", "firefox"):
                        self.assertEqual(report["versions"][browser], expected["versions"][browser])
        self.assertEqual(read("legacy")["executable_sha256"], HASHES["new"])
        self.assertEqual(read("legacy")["status"], "passed")
        matrix = read("playwright")
        self.assertEqual(matrix["binary_sha256"], HASHES["new"])
        self.assertEqual(matrix["results"], read("../active-tabs/playwright")["results"])
        self.assertEqual((matrix["passed_in_both"], matrix["defined"]), (116, 117))

    def test_two_orders_of_the_same_500_tab_workload(self):
        self.check_scale_orders("selection-reads/on-demand", "deferred")

    def test_slot_events_keep_the_failed_run_and_both_repeat_orders(self):
        starts = self.check_scale_orders("slot-events", "new")
        folder = builds.ROOT / "docs/results/slot-events"
        initial = json.loads((folder / "first-500.json").read_bytes())
        self.assertLess(initial["started_utc"], starts[0])
        self.assertEqual((initial["status"], initial["reason"], initial["phase"]),
                         ("failed", "MemoryError", "open"))
        self.assertEqual((initial["sessions"], initial["checks"]["open"]), (500, 500))
        self.assertEqual(initial["rss_limit_mib"], 1024)
        self.assertGreater(initial["sampled_worker_rss_bytes"]["open"], 1024 * 2**20)
        self.assertTrue(initial["clean_exit"])
        self.assertEqual(initial["workers_reaped"], 20)

    def check_scale_orders(self, study, candidate):
        sys.path.insert(0, str(builds.ROOT / "benchmarks/compat"))
        import scale

        folder = builds.ROOT / "docs/results" / study
        reports = json.loads((folder / "paired.json").read_bytes())["run"]["builds"]
        starts = []
        for order, kinds in (("first", ("previous", candidate)), ("second", (candidate, "previous"))):
            for kind in kinds:
                with self.subTest(order=order, kind=kind):
                    side = "baseline" if kind == "previous" else "candidate"
                    digest = reports[side]["sha256"]
                    path = folder / f"{kind}-{order}.json"
                    args = scale.options(["--sha256", digest, "--javascript", "--sessions", "500",
                                          "--max-rss-mib", "1024", "--check", str(path)])
                    trial = json.loads(path.read_bytes())
                    scale.verify(trial, scale.plan(args))
                    starts.append(trial["started_utc"])
        self.assertEqual(len(starts), 4)
        self.assertEqual(starts, sorted(set(starts)))
        return starts

    def test_page_startup_experiments_replay_against_the_original_builds(self):
        folder = builds.ROOT / "docs/results/page-startup"
        previous = builds.ROOT / "docs/results/document-256471c"
        original = json.loads((previous / "paired.json").read_bytes())["run"]["builds"]
        book = json.loads((folder / "mdbook.json").read_bytes())
        self.assertEqual(book["inputs"], json.loads((previous / "256471c-mdbook.json").read_bytes())["inputs"])
        self.assertEqual(book["checks"]["static_control"], {"result": "pass", "scripts": 0})
        self.assertEqual(book["checks"]["dashdom"], {"result": "pass", "scripts": 8})
        self.assertEqual(book["public_corpus_credit"], 0)
        optimized = book["engines"]["dashdom"]["sha256"]
        for experiment, baseline in (("threshold", "candidate"), ("combined", "candidate"), ("overall", "baseline")):
            with self.subTest(experiment=experiment):
                report = builds.replay(folder / f"{experiment}.jsonl.gz")
                self.assertEqual(report, json.loads((folder / f"{experiment}.json").read_bytes()))
                workers = report["run"]["builds"]
                self.assertEqual(workers["baseline"], original[baseline])
                if experiment == "threshold":
                    self.assertNotEqual(workers["candidate"]["sha256"], optimized)
                else:
                    self.assertEqual(workers["candidate"]["sha256"], optimized)
                for result in report["results"].values():
                    self.assertEqual((result["rounds"], result["private_samples"]), (80, 1600))

    def test_document_api_cost_uses_the_workers_from_the_mdbook_check(self):
        folder = builds.ROOT / "docs/results/document-256471c"
        report = builds.replay(folder / "paired.jsonl.gz")
        self.assertEqual(report, json.loads((folder / "paired.json").read_bytes()))
        inputs = []
        for side, revision, expected in (
            ("baseline", "48b2e65", "javascript"), ("candidate", "256471c", "pass")
        ):
            with self.subTest(side=side):
                book = json.loads((folder / f"{revision}-mdbook.json").read_bytes())
                inputs.append(book["inputs"])
                self.assertEqual(book["public_corpus_credit"], 0)
                self.assertEqual(book["idle_ms"], 60)
                self.assertEqual(book["engines"]["dashdom"]["sha256"], report["run"]["builds"][side]["sha256"])
                self.assertEqual(book["checks"]["static_control"], {"result": "pass", "scripts": 0})
                self.assertEqual(book["checks"]["dashdom"], {"result": expected, "scripts": 8})
                if side == "candidate":
                    self.assertEqual(book["checks"]["chrome"], {"result": "pass", "scripts": 8})
                result = report["results"][side]
                self.assertEqual((result["rounds"], result["private_samples"]), (80, 1600))
        self.assertEqual(inputs[0], inputs[1])
        self.assertEqual(inputs[0]["index.html"], "0d8aa459c58914357d89b659ace9b5c5654ae0407c1d592c81ffd0b121c87cea")

    def test_warm_comparison_uses_both_release_executables(self):
        for before, after in (("2.0.1", "2.0.2"), ("2.0.2", "2.1.0")):
            with self.subTest(before=before, after=after):
                self.check_warm_pair(before, after)

    def check_warm_pair(self, before, after):
        results = builds.ROOT / "docs/results"
        folder = results / ("v" + after) / "warm"
        report = builds.replay(folder / "observations.jsonl.gz")
        self.assertEqual(report, json.loads((folder / "report.json").read_bytes()))
        for side, version in (("baseline", before), ("candidate", after)):
            with self.subTest(version=version):
                package = json.loads((results / ("v" + version) / "packages.json").read_bytes())
                worker = report["run"]["builds"][side]
                self.assertEqual(package["version"], version)
                self.assertEqual(worker["server"], {"name": "dashdom", "version": version})
                self.assertEqual(worker["sha256"], package["executables"]["win32-x64"])
                measured = report["results"][side]
                self.assertEqual((measured["rounds"], measured["private_samples"]), (80, 1600))


class BuildComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(REPORT.read_bytes())
        with gzip.open(SAMPLES, "rt", encoding="utf-8") as stream:
            cls.rows = list(map(json.loads, stream))
        cls.starts = [i for i, row in enumerate(cls.rows) if row["kind"] == "start"]

    def test_published_summary_and_paired_direction(self):
        self.assertEqual(builds.workload_digest(), builds.FROZEN_SHA256)
        self.assertEqual(builds.replay(SAMPLES), self.report)
        self.assertEqual(len(self.starts), 6)
        for result in self.report["results"].values():
            self.assertEqual((result["rounds"], result["private_samples"]), (80, 1600))
        for i, trial in enumerate(self.report["trials"]):
            totals = {"baseline": [0] * 40, "candidate": [0] * 40}
            for row in self.rows[self.starts[i] + 1:self.starts[i + 1] - 1]:
                if row["block"]:
                    totals[row["side"]][row["block"] - 1] += row["elapsed_ns"]
            ratios = [b / a for a, b in zip(totals["baseline"], totals["candidate"])]
            self.assertEqual(trial["median_ratio"], median(ratios))
            self.assertEqual(trial["candidate_wins"], sum(r < 1 for r in ratios))

    def test_locale_and_realtime_reports_share_the_same_intermediate_binary(self):
        previous = None
        for name in ("intl-cost", "realtime-cost"):
            report = json.loads((COST / f"{name}.json").read_bytes())
            self.assertEqual(builds.replay(COST / f"{name}.jsonl.gz"), report)
            self.assertEqual(report["run"]["workload"], self.report["run"]["workload"])
            executables = report["run"]["builds"]
            if previous is not None:
                self.assertEqual(executables["baseline"], previous)
            previous = executables["candidate"]
            for result in report["results"].values():
                self.assertEqual((result["rounds"], result["private_samples"]), (80, 1600))

    def test_agent_sdk_comparison_reuses_the_realtime_candidate(self):
        folder = COST.parent.parent / "agent-sdk"
        previous = json.loads((COST / "realtime-cost.json").read_bytes())
        report = json.loads((folder / "reader-cost.json").read_bytes())
        self.assertEqual(builds.replay(folder / "reader-cost.jsonl.gz"), report)
        self.assertEqual(report["run"]["builds"]["baseline"], previous["run"]["builds"]["candidate"])
        self.assertEqual(report["run"]["builds"]["candidate"]["sha256"],
                         "7a320ada900e36544136fe54e029651a6a31db6e5a68a20e7322994c5a720a37")
        for result in report["results"].values():
            self.assertEqual((result["rounds"], result["private_samples"]), (80, 1600))

    def test_on_demand_reversed_build_order(self):
        reports = {}
        for name in ("on-demand", "reversed"):
            samples = COST / f"{name}.jsonl.gz"
            report = json.loads((COST / f"{name}.json").read_bytes())
            self.assertEqual(builds.replay(samples), report)
            reports[name] = report["run"]["builds"]
        self.assertEqual(reports["on-demand"]["baseline"], self.report["run"]["builds"]["candidate"])
        self.assertEqual(reports["on-demand"]["baseline"], reports["reversed"]["candidate"])
        self.assertEqual(reports["on-demand"]["candidate"], reports["reversed"]["baseline"])

    def reject(self, index, reason, **edits):
        rows = self.rows.copy()
        rows[index] = {**rows[index], **edits}
        with (patch.object(builds, "interval", return_value=[]),
              self.assertRaisesRegex(ValueError, reason)):
            builds.summarize(iter(rows))

    def test_identity_workload_and_order_are_checked(self):
        header = self.rows[0]
        duplicate = dict(header["builds"], candidate=header["builds"]["baseline"])
        self.reject(0, "two identified executables", builds=duplicate)
        self.reject(0, "workload", workload="0" * 64)
        self.reject(self.starts[1], "start order", sides=["baseline", "candidate"])
        measured = next(i for i, r in enumerate(self.rows) if r.get("block") == 1)
        for edit in (dict(seed=0), dict(answer=None), dict(requests=[]), dict(calls=[])):
            with self.subTest(edit=edit):
                self.reject(measured, "Invalid task", **edit)
        self.reject(self.starts[1] - 1, "request mismatch", requests=0)

    def test_warmup_checked_but_excluded_from_timing_and_memory(self):
        self.reject(self.starts[0] + 1, "Invalid task", answer=None)
        rows = self.rows.copy()
        for i, row in enumerate(rows):
            if row.get("block") == 0:
                rows[i] = dict(row, elapsed_ns=builds.TIMEOUT_MS * 1_000_000)
                if "private_bytes" in row:
                    rows[i]["private_bytes"] = [1 << 40]
        with patch.object(builds, "interval", return_value=[]):
            result = builds.summarize(iter(rows))
        self.assertEqual(result["results"], self.report["results"])

    def test_memory_phase_requires_exactly_one_live_worker(self):
        self.reject(self.starts[0] + 1, "Mixed measurement", private_bytes=[10])
        memory = self.starts[2] + 1
        for edit in (dict(exited=1), dict(private_bytes=[10, 20]), dict(private_bytes=[0])):
            with self.subTest(edit=edit):
                self.reject(memory, "single live", **edit)

    def test_final_stop_required_and_no_trailing_records(self):
        with patch.object(builds, "interval", return_value=[]):
            with self.assertRaises((StopIteration, ValueError)):
                builds.summarize(iter(self.rows[:-1]))
            with self.assertRaisesRegex(ValueError, "Trailing records"):
                builds.summarize(iter(self.rows + self.rows[-1:]))


if __name__ == "__main__":
    unittest.main()
