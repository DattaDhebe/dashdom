"""Offline tests for review bundles. No registry or release files required."""
from email.parser import BytesParser
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import tomllib
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package_wheel
import prepare_registry as review


class Registry(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def use_version(self, version):
        self.enterContext(patch.object(package_wheel, "VERSION", version))
        self.enterContext(patch.object(review, "VERSION", version))
        self.enterContext(patch.object(review, "DIST", f"dashdom-{version}"))

    def test_partial_bundle_never_becomes_the_output(self):
        destination = self.root / "review"
        with patch.object(review, "stage", side_effect=ValueError("incomplete")):
            with self.assertRaisesRegex(ValueError, "incomplete"):
                review.prepare(self.root, self.root, destination)
        self.assertFalse(destination.exists())
        destination.mkdir()
        with self.assertRaisesRegex(ValueError, "new review directory"):
            review.prepare(self.root, self.root, destination)

    def test_winget_platform_and_digest_are_bound(self):
        data = BytesIO()
        path = review.ROOT / "docs/winget" / review.ID / review.VERSION
        with ZipFile(data, "w") as output:
            for file in path.glob("*.yaml"):
                output.write(file, file.name)
        hashes = review.read_report(review.RECORDS / "packages.json")["assets"]
        with ZipFile(data) as archive:
            digest = hashes[review.DIST + "-x86_64-pc-windows-msvc.zip"]
            self.assertEqual(len(review.manifest_files(archive, digest)), 3)
            with self.assertRaisesRegex(ValueError, "WinGet target"):
                review.manifest_files(archive, "f" * 64)

    def test_wheel_tag_notices_and_record(self):
        self.use_version("2.1.1")
        file = package_wheel.build_wheel(self.root, "linux-x64", b"native", b"notices", b"license")
        data = BytesIO()
        with ZipFile(file) as wheel:
            sources = {"dashdom.py": wheel.read("dashdom/__init__.py")}
            review.check_wheel(wheel, "linux-x64", b"native", b"notices", b"license", sources)
            with self.assertRaisesRegex(ValueError, "wheel tag"):
                review.check_wheel(wheel, "linux-arm64", b"native", b"notices", b"license", sources)
            with self.assertRaisesRegex(ValueError, "payload mismatch"):
                review.check_wheel(wheel, "linux-x64", b"native", b"wrong", b"license", sources)
            candidate = self.root / "candidate.whl"
            review.python_candidate(wheel, candidate)
            with ZipFile(candidate) as prepared:
                changed = {name for name in wheel.namelist() if wheel.read(name) != prepared.read(name)}
                self.assertEqual(changed, {f"{review.DIST}.dist-info/{name}" for name in ("METADATA", "RECORD")})
                self.assertIn(b"Description-Content-Type: text/plain",
                              prepared.read(f"{review.DIST}.dist-info/METADATA"))
                review.check_wheel(prepared, "linux-x64", b"native", b"notices", b"license", sources)
            with ZipFile(data, "w") as output:
                for item in wheel.namelist():
                    contents = wheel.read(item)
                    if item.endswith("/RECORD"):
                        contents = contents.replace(b"sha256=", b"sha256=wrong", 1)
                    output.writestr(item, contents)
        with ZipFile(data) as wheel, self.assertRaisesRegex(ValueError, "RECORD digest"):
            review.check_wheel(wheel, "linux-x64", b"native", b"notices", b"license", sources)

    def test_new_wheels_ship_the_project_summary_and_stage_byte_for_byte(self):
        self.use_version("2.1.2")
        with (review.ROOT / "pyproject.toml").open("rb") as project:
            summary = tomllib.load(project)["project"]["description"]
        sources = {"dashdom.py": (review.ROOT / "integrations/clients/dashdom.py").read_text(
            encoding="utf-8").encode()}
        for platform in package_wheel.TAGS:
            with self.subTest(platform=platform):
                file = package_wheel.build_wheel(self.root, platform, b"native", b"notices", b"license")
                candidate = self.root / f"{platform}.whl"
                with ZipFile(file) as wheel:
                    meta = BytesParser().parsebytes(wheel.read(f"{review.DIST}.dist-info/METADATA"))
                    self.assertEqual(meta.get_all("Summary"), [summary])
                    self.assertEqual(meta.get_all("Description-Content-Type"), ["text/plain"])
                    review.check_wheel(wheel, platform, b"native", b"notices", b"license", sources)
                    review.python_candidate(wheel, candidate)
                self.assertEqual(candidate.read_bytes(), file.read_bytes())

    def test_new_wheels_require_one_plain_text_description_type(self):
        self.use_version("2.1.2")
        for types in ("", "Description-Content-Type: text/html\n",
                      "Description-Content-Type: text/plain\ndescription-content-type: text/plain\n"):
            with self.subTest(types=types):
                data = BytesIO()
                with ZipFile(data, "w") as output:
                    output.writestr(f"{review.DIST}.dist-info/METADATA", f"Name: dashdom\n{types}\nUsage\n")
                candidate = self.root / "candidate.whl"
                with ZipFile(data) as wheel, self.assertRaisesRegex(ValueError, "wheel description type"):
                    review.python_candidate(wheel, candidate)
                self.assertFalse(candidate.exists())

    def test_multiline_project_summary_is_rejected_before_build(self):
        self.use_version("2.1.2")
        (self.root / "pyproject.toml").write_text('[project]\ndescription = "first\\nsecond"\n', encoding="utf-8")
        with patch.object(package_wheel, "ROOT", self.root), self.assertRaisesRegex(ValueError, "single-line"):
            package_wheel.build_wheel(self.root, "linux-x64", b"native", b"notices", b"license")
        self.assertFalse(list(self.root.glob("*.whl")))


if __name__ == "__main__":
    unittest.main()
