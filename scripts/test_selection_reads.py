"""Offline checks for live range reads and clipboard-denied setup pages."""

from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_selection_reads as reads


def trials():
    def rows(version, fixed=True):
        checks = {}
        for name, observations in (("text", 2), ("partial", 2), ("install", 3), ("agents", 3)):
            passed = fixed or name == "text"
            row = checks[name] = dict(version=version, passed=passed, phase="complete",
                                      requests=2, observations=observations)
            if not passed:
                row.update(phase="scripted" if name == "partial" else "click", error="unavailable")
        return checks

    controls = dict(chrome=rows("159.0.0.0"), edge=rows("159.0.0.1"), firefox=rows("162.0.1"), webkit=rows("27.2"))
    before = reads.report(dict(dashdom="a"*64, chrome="b"*64), dict(dashdom=rows("2.1.1", False), **controls))
    after = reads.report(dict(dashdom="c"*64, chrome="b"*64), dict(dashdom=rows("2.1.1"), **deepcopy(controls)))
    return before, after


class SelectionReads(unittest.TestCase):
    def test_original_application_scripts_see_only_the_denied_mock(self):
        for name in ("install", "agents"):
            source = reads.SOURCES[name]
            script = source.split("<script>")[1].split("</script>")[0]
            fixture = reads.PAGES[name].decode()
            self.assertEqual(fixture.count(script), 1)
            self.assertLess(fixture.index("const navigator = "), fixture.index(script))
            self.assertIn('Promise.reject(new DOMException("Clipboard denied", "NotAllowedError"))', fixture)
            self.assertIn("await original.call(this, event)", fixture)
            self.assertIn("attempts.length !== 1 || attempts[0] !== text", fixture)
            self.assertIn("selection.getRangeAt(0).toString() !== text", fixture)
            self.assertNotIn('src="icons/', fixture)
            self.assertEqual(fixture.count("<script>"), 1)
            markup = source.replace(script, "")
            self.assertRegex(markup, r'<pre id="command"[^>]*></pre>')
            self.assertNotIn(reads.COMMANDS[name], markup)
            self.assertNotIn(reads.TIP, markup)
            for updated in (source + "<script></script>",
                            source.replace("<script>", "<script>navigator.userAgent;"),
                            source.replace("<script>", "<script>navigator.platform;"),
                            source.replace("await navigator.", "await window.navigator.")):
                with self.assertRaises(ValueError):
                    reads.instrument(name, updated)

    def test_copy_needs_the_full_command_and_fallback_feedback(self):
        self.assertEqual(set(reads.PAGES), {"text", "partial", "install", "agents"})
        for name, steps in reads.EXPECTED.items():
            self.assertEqual(steps["static"], ["Wait"])
            self.assertIn(reads.OUTPUT.encode(), reads.PAGES[name])
        for name, command in reads.COMMANDS.items():
            self.assertEqual(len(command.splitlines()), 2)
            steps = reads.EXPECTED[name]
            self.assertEqual(steps["scripted"], reads.values(command))
            for bad in (steps["scripted"], reads.values(command.splitlines()[0], reads.TIP),
                        reads.values(command, "Copied"), reads.values(command.replace("\n", " "), reads.TIP)):
                self.assertFalse(reads.observe({"observations": 2}, bad, steps["click"]))
            self.assertTrue(reads.observe({"observations": 2}, reads.values(command, reads.TIP), steps["click"]))

    def test_partial_selection_must_update_after_the_intervening_edit(self):
        page = reads.PAGES["partial"].decode()
        self.assertNotIn("createRange", reads.PAGES["text"].decode())
        self.assertIn("🚂 G24", page)
        self.assertIn("range.setStart(board.firstElementChild.firstChild, 3)", page)
        self.assertIn("range.setEnd(board.lastElementChild.firstChild, 10)", page)
        self.assertLess(page.index("selection.addRange(range)"), page.index('textContent = "08:25"'))
        expected = reads.EXPECTED["partial"]["scripted"]
        self.assertEqual(expected, ["G24 07:25 Platform 3 → G24 08:25 Platform 3"])
        for stale in ("Unavailable", "G24 07:25 Platform 3", "G24 07:25 Platform 3 → G24 07:25 Platform 3"):
            self.assertFalse(reads.observe({"observations": 1}, [stale], expected))

    def test_archive_uses_the_complete_pair_after_the_setup_docs_change(self):
        pair = trials()
        for report in pair:
            report.update(deepcopy(reads.ARCHIVE))
        changed = deepcopy(reads.ARCHIVE)
        changed["source_sha256"]["install"] = "1"*64
        changed["page_sha256"]["install"] = "2"*64
        with patch.object(reads, "fingerprints", return_value=changed):
            reads.verify(*pair, all_browsers=True)
            latest = trials()
            reads.verify(*latest, all_browsers=True)
            with self.assertRaises(ValueError):
                reads.verify(pair[0], latest[1])
            for report in pair:
                report["page_sha256"]["install"] = "2"*64
            with self.assertRaises(ValueError):
                reads.verify(*pair)

    def test_replay_checks_every_outcome_and_the_exact_inputs(self):
        before, after = trials()
        self.assertEqual(before["passed_tasks"], dict(dashdom=1, chrome=4, edge=4, firefox=4, webkit=4))
        self.assertTrue(after["passed"])
        reads.verify(before, after, all_browsers=True)
        for index, field, value in (
            (0, "checks.dashdom.text.passed", False), (0, "checks.dashdom.partial.error", "adapter"),
            (0, "checks.dashdom.agents.phase", "static"), (1, "checks.dashdom.install.passed", 1),
            (1, "checks.dashdom.agents.observations", 2), (1, "checks.dashdom.install.requests", 3),
            (1, "page_sha256.partial", "d"*64), (0, "expected_sha256", "d"*64),
            (1, "source_sha256.install", "d"*64), (1, "binary_sha256.dashdom", "a"*64),
            (1, "binary_sha256.chrome", "d"*64), (0, "checks.edge.text.version", "159.1"),
            (0, "passed_tasks.dashdom", 4), (1, "public_corpus_credit", False), (1, "body", "private"),
        ):
            pair = trials()
            parent = pair[index]
            *fields, key = field.split(".")
            for step in fields:
                parent = parent[step]
            parent[key] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                reads.verify(*pair, all_browsers=True)
        del after["checks"]["webkit"]
        with self.assertRaises(ValueError):
            reads.verify(before, after, all_browsers=True)

    def test_adapter_failures_and_unexpected_requests_never_pass(self):
        def complete(origin, name, row):
            row["observations"] = len(reads.EXPECTED[name])
            return True

        for trace in (["index.html"], ["index.html", None], ["index.html"]*2 + ["install"]):
            with patch.object(reads, "fixture", return_value=nullcontext(("loopback", trace))):
                row = reads.evaluate(complete)["agents"]
            self.assertEqual(row, dict(phase="requests", passed=False, requests=len(trace), observations=3))
        with patch.object(reads, "fixture", return_value=nullcontext(("loopback", ["index.html"]*2))):
            self.assertFalse(reads.evaluate(lambda *_: True)["install"]["passed"])
            row = reads.evaluate(MagicMock(side_effect=RuntimeError("private")))["partial"]
        self.assertEqual(row, dict(phase="startup", passed=False, error="adapter", requests=2, observations=0))


if __name__ == "__main__":
    unittest.main()
