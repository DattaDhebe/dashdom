"""Verify the ten-session release chart against synthetic, offline observations."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from xml.etree.ElementTree import fromstring

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_compare_startup import fixture, startup
import render_startup as chart


class StartupChartTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.folder = self.root / "v2.0.2/startup"
        self.folder.mkdir(parents=True)
        self.rows = fixture()
        for row in self.rows[1:-1]:
            if row["side"] == "candidate":
                row["version"] = "2.0.2"
        for side, version in zip(startup.SIDES, ("2.0.1", "2.0.2"), strict=True):
            package = self.root / ("v" + version) / "packages.json"
            package.parent.mkdir(exist_ok=True)
            package.write_text(json.dumps(dict(version=version, executables={
                "win32-x64": self.rows[0]["hashes"][side]})), encoding="utf-8")

    def save(self):
        raw = b"".join(json.dumps(row).encode() + b"\n" for row in self.rows)
        (self.folder / startup.RAW).write_bytes(raw)
        (self.folder / startup.REPORT).write_text(
            json.dumps(startup.replay(self.folder)), encoding="utf-8")

    def test_paired_ratio_is_independent_of_marginal_medians(self):
        self.rows[3]["verified_open_ns"] = [i * 3_000_000 for i in range(1, 11)]
        self.save()
        report, curves = chart.load(self.folder, "2.0.1")
        self.assertEqual(curves["baseline"], [2.5 * i for i in range(1, 11)])
        self.assertEqual(curves["candidate"], [2.0 * i for i in range(1, 11)])
        # The within-pair ratios are 2 and 1. The ratio of medians would be 1.25.
        graphic = fromstring(chart.render(report, curves))
        labels = " ".join(graphic.itertext())
        self.assertIn("Median paired ratio 1.500×", labels)
        self.assertIn("95% bootstrap interval 1.000× to 2.000×", labels)
        self.assertIn("prefers-reduced-motion", labels)

    def test_release_pair_and_published_hashes_are_checked(self):
        self.save()
        with self.assertRaisesRegex(ValueError, "Unexpected baseline"):
            chart.load(self.folder, "2.0.0")
        path = self.root / "v2.0.1/packages.json"
        record = json.loads(path.read_bytes())
        record["executables"]["win32-x64"] = "c" * 64
        path.write_text(json.dumps(record), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "release executable"):
            chart.load(self.folder)

    def test_wrong_architecture_and_smoke_data_are_rejected(self):
        self.rows[0]["architecture"] = "ARM64"
        self.save()
        with self.assertRaisesRegex(ValueError, "Windows x64"):
            chart.load(self.folder)
        self.rows = fixture(smoke=True)
        self.save()
        with self.assertRaisesRegex(ValueError, "Smoke"):
            chart.load(self.folder)


if __name__ == "__main__":
    unittest.main()
