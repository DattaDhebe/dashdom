"""Replay public listing checks offline. Never call a package service."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_registry_listings as audit

SAVED = HERE.parent / "docs/results/launch/packages/listings-2027-01-01-utc.json"


class Listings(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(SAVED.read_text(encoding="utf8"), object_pairs_hook=audit.unique)

    def test_saved_public_responses(self):
        self.assertEqual(audit.verify(self.report), dict.fromkeys(audit.LOOKUPS, "not_found"))
        with self.assertRaises(FileExistsError):
            audit.capture(SAVED)

    def test_incomplete_and_mixed_evidence(self):
        checks = self.report["checks"]
        for field, value in (("url", "https://wrong.example"), ("status", True),
                             ("status", 403), ("error", checks["pypi"]["error"])):
            with self.subTest(field=field), patch.dict(checks["npm"], {field: value}), self.assertRaises(ValueError):
                audit.verify(self.report)
        del checks["npm"]
        with self.assertRaises(ValueError):
            audit.verify(self.report)

    def test_public_get_only(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(audit, "HTTPSConnection") as https:
            conn = https.return_value
            response = conn.getresponse.return_value.__enter__.return_value
            response.status = 404
            response.headers.get_content_type.return_value = "application/json"
            response.read.side_effect = [json.dumps(args[2]).encode() for args in audit.LOOKUPS.values()]
            path = Path(folder) / "new.json"
            audit.capture(path)
            saved = json.loads(path.read_text(encoding="utf8"))
            self.assertEqual(saved["checks"], self.report["checks"])
            self.assertEqual([call.args for call in https.call_args_list],
                             [(host,) for host, _, _ in audit.LOOKUPS.values()])
            self.assertEqual([call.args for call in conn.request.call_args_list],
                             [("GET", path) for _, path, _ in audit.LOOKUPS.values()])
            for call in conn.request.call_args_list:
                self.assertEqual(set(call.kwargs["headers"]), {"Accept", "User-Agent"})

    def test_non_registry_errors_and_conflicts_fail_closed(self):
        with patch.object(audit, "HTTPSConnection") as https:
            conn = https.return_value
            response = conn.getresponse.return_value.__enter__.return_value
            for code, mime, data in (
                (200, "application/json", b"{}"), (302, "text/html", b""),
                (403, "application/json", b"{}"), (404, "text/html", b'{"error":"Not found"}'),
                (404, "application/json", b'{"error":"test","error":"Not found"}'),
                (404, "application/json", b"x" * (audit.BOUND + 1)),
                (404, "application/json", b"{}"), (429, "application/json", b"{}"),
            ):
                with self.subTest(code=code, mime=mime):
                    response.status = code
                    response.headers.get_content_type.return_value = mime
                    response.read.return_value = data
                    row = audit.lookup(*audit.LOOKUPS["npm"])
                    self.assertIsNone(row["error"])
                    self.report["checks"]["npm"] = row
                    result = audit.verify(self.report)["npm"]
                    self.assertEqual(result, "review_listing" if code == 200 else "inconclusive")
            conn.request.side_effect = TimeoutError()
            self.report["checks"]["npm"] = audit.lookup(*audit.LOOKUPS["npm"])
            self.assertEqual(audit.verify(self.report)["npm"], "inconclusive")


if __name__ == "__main__":
    unittest.main()
