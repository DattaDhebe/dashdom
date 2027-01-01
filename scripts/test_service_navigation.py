"""Verify the recorded GOV.UK journeys offline, without a browser or npm package."""

from contextlib import nullcontext, redirect_stderr, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_service_navigation as nav


RESULTS = Path(__file__).resolve().parents[1] / "docs/results"
ENGINES = ("dashdom", "chrome", "edge", "firefox", "webkit")
NAMES = ("accordion", "inline", "root", "stylesheet")
FIXTURES = nav.cases("/* local placeholder */")


class ServiceNavigation(unittest.TestCase):
    def test_published_pair_uses_the_same_assets_answers_and_reference_browsers(self):
        def read(name):
            return json.loads((RESULTS / name).read_bytes())

        before = read("service-navigation/before.json")
        after = read("service-navigation/after.json")
        previous = read("runtime-pools/paired.json")["run"]["builds"]["candidate"]
        self.assertEqual(before["binary_sha256"]["dashdom"], previous["sha256"])
        self.assertEqual(before["versions"]["dashdom"], previous["server"]["version"])
        chrome = before["binary_sha256"]["chrome"]
        binaries = {chrome, before["binary_sha256"]["dashdom"], after["binary_sha256"]["dashdom"]}
        self.assertEqual(len(binaries), 3)
        for pin in binaries:
            self.assertRegex(pin, r"^[a-f0-9]{64}$")
        versions = before["versions"]
        self.assertEqual(set(versions), set(ENGINES))
        for version in versions.values():
            self.assertRegex(version, r"^[0-9]+(?:\.[0-9]+){1,3}$")
        pages = {name: sha256(FIXTURES[name]["html"].encode()).hexdigest() for name in NAMES[:-1]}
        # The full stylesheet is supplied only during capture and is not redistributed.
        pages["stylesheet"] = "ca342f9aae8d8bbdac11717cba7de47fded21b4102f369737171005735920117"
        answers = {name: sha256(test["expected"].encode()).hexdigest() for name, test in FIXTURES.items()}
        for trial, fixed in ((before, False), (after, True)):
            checks = {}
            for engine in ENGINES:
                checks[engine] = {}
                for name in NAMES:
                    passed = engine != "dashdom" or fixed or name in ("accordion", "inline")
                    checks[engine][name] = dict(static=True, initialized=passed, passed=passed,
                                                requests=3, result="exact" if passed else "javascript")
            counts = dict.fromkeys(ENGINES, 4)
            if not fixed:
                counts["dashdom"] = 2
            expected = dict(mode="service_navigation_loopback", public_corpus_credit=0,
                            assets_sha256=nav.PINS, page_sha256=pages, expected_sha256=answers,
                            binary_sha256=dict(chrome=chrome, dashdom=trial["binary_sha256"]["dashdom"]),
                            versions=versions, checks=checks, passed=counts)
            # Compare JSON types as well as values, including booleans and zero study credit.
            self.assertEqual(json.dumps(trial, sort_keys=True), json.dumps(expected, sort_keys=True))

    def test_only_the_source_of_the_breakpoint_varies_between_menu_cases(self):
        self.assertEqual(set(FIXTURES), set(NAMES))
        for name, test in FIXTURES.items():
            body = test["html"]
            answer = "Collect at Monday 09:30" if name == "accordion" else "Collect: /travel/collect"
            self.assertEqual(test["expected"], answer)
            self.assertIn("<main>Wait</main>", body)
            self.assertNotIn(answer, body)
            self.assertEqual(body.count('<script src="/all.bundle.js">'), 1)
            self.assertEqual(nav.NAVIGATE in body, name != "accordion")
            self.assertEqual("style.setProperty" in body, name == "inline")
            self.assertEqual(":root{--govuk-breakpoint-tablet:40.0625rem;}" in body, name == "root")
            self.assertEqual("/* local placeholder */" in body, name == "stylesheet")

    def test_bad_archive_is_rejected_before_parsing(self):
        with (patch.object(Path, "read_bytes", return_value=b"untrusted archive"),
              patch.object(tarfile, "open") as opened,
              self.assertRaisesRegex(ValueError, "unexpected GOV.UK Frontend archive")):
            nav.unpack(Path("."))
        opened.assert_not_called()

    def test_each_member_is_checked_even_when_the_archive_pin_matches(self):
        raw = BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz") as archive:
            for name in ("all.bundle.js", "govuk-frontend.min.css"):
                info = tarfile.TarInfo("package/dist/govuk/" + name)
                info.size = len(name)
                archive.addfile(info, BytesIO(name.encode()))
        data = raw.getvalue()
        with (patch.object(Path, "read_bytes", return_value=data),
              patch.dict(nav.PINS, {nav.ARCHIVE: sha256(data).hexdigest()})):
            for name in ("all.bundle.js", "govuk-frontend.min.css"):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "unexpected GOV.UK Frontend asset"):
                    nav.unpack(Path("."))
                nav.PINS[name] = sha256(name.encode()).hexdigest()
            self.assertEqual(nav.unpack(Path(".")), ("all.bundle.js", "govuk-frontend.min.css"))

    def test_strict_crawl_requires_the_static_control_and_clean_script_initialization(self):
        for change, outcome in (
            ({}, "exact"), ({"error": "javascript"}, "javascript"),
            ({"script_issues": {}}, "javascript"), ({"texts": ["Wait"]}, "output"),
            ({"control": {"initialized": False}}, "javascript"),
            ({"control": {"texts": ["Ready"]}}, "control"),
            ({"control": {"script_candidates": 2}}, "control"),
            ({"javascript": {"over_budget": 1}}, "budget"),
        ):
            test = FIXTURES["root"]
            page = dict(url="local/index.html", status=200, texts=[test["expected"]],
                        control=dict(initialized=True, texts=["Wait"], script_candidates=3))
            report = dict(pages=[page], javascript=dict(subrequests=1, blocked_by_robots=0, over_budget=0))
            for key, value in change.items():
                if key == "javascript":
                    report[key].update(value)
                elif key == "control":
                    page[key].update(value)
                else:
                    page[key] = value
            process = Mock(returncode=0, stdout=json.dumps(report).encode())
            with self.subTest(change=change), patch.object(nav.subprocess, "run", return_value=process) as run:
                self.assertEqual(nav.native("binary", "local", test, {}), outcome)
                argv = run.call_args.args[0]
                self.assertNotIn("--recover-scripts", argv)
                self.assertIn("--compare-static", argv)
                self.assertEqual(argv[argv.index("--allow-origin") + 1], "local")
                self.assertEqual(argv[argv.index("--max-subrequests") + 1], "1")

    def test_wrong_trace_and_private_browser_errors_fail_without_leaking_text(self):
        expected = ["/index.html", "/index.html", "/all.bundle.js"]
        for trace in (expected[:-1], expected[::-1], [*expected, "private request"]):
            with patch.object(nav.recovery, "fixture", return_value=nullcontext(("local", trace))):
                row = nav.measure(None, Mock(return_value="exact"), {"root": FIXTURES["root"]})["root"]
                self.assertFalse(row["passed"])
                self.assertEqual(row["result"], "requests")
                self.assertNotIn("private", json.dumps(row))
        with patch.object(nav.recovery, "fixture", return_value=nullcontext(("local", expected))):
            reader = Mock(side_effect=RuntimeError("private browser error"))
            row = nav.measure(None, reader, {"root": FIXTURES["root"]})["root"]
            self.assertEqual(row, dict(passed=False, initialized=False, static=False, requests=3, result="adapter"))

    def test_command_requires_all_engines_and_never_overwrites_an_existing_report(self):
        for dashdom, chrome, exit_code in ((2, 4, 1), (4, 3, 1), (4, 4, 0)):
            report = dict(page_sha256=dict.fromkeys(NAMES, "a" * 64), passed=dict(dashdom=dashdom, chrome=chrome))
            with TemporaryDirectory() as tmp:
                output = Path(tmp) / "trial.json"
                argv = ["check", "--packages", tmp, "--dashdom", "binary", "--browser", "chrome", "--output", str(output)]
                with (patch.object(sys, "argv", argv), patch.object(nav, "run", return_value=report) as run,
                      redirect_stdout(StringIO()), redirect_stderr(StringIO())):
                    self.assertEqual(nav.main(), exit_code)
                    with self.assertRaises(SystemExit):
                        nav.main()
                    run.assert_called_once()
                    self.assertEqual(json.loads(output.read_bytes()), report)


if __name__ == "__main__":
    unittest.main()
