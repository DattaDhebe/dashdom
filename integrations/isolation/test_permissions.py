"""Offline tests for local policy parsing, catalog binding and audit decisions."""

from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from permissions import (
    MAX_AUDIT_LINE, MAX_AUDIT_RECORDS, MAX_NAME_LENGTH, MAX_NAMES,
    ToolPolicy, parse_allowlist,
)

READ = "dashdom_navigate"
TEXT = "dashdom_text"
CLICK = "dashdom_click"
CATALOG = [
    {"name": READ, "description": "Load a URL", "inputSchema": {"required": ["url"]}},
    {"name": CLICK, "annotations": {"readOnlyHint": True}},
    {"name": TEXT, "inputSchema": {"type": "object"}},
    {"name": "future.vendor-extension"},
]


class AllowlistTests(unittest.TestCase):
    def test_omission_and_exact_csv(self):
        self.assertIsNone(parse_allowlist(None))
        self.assertEqual(parse_allowlist(READ + ",dashdom_go_back"), {READ, "dashdom_go_back"})
        for invalid in (
            "", False, 1, [], {}, b"dashdom_text", " ", "*", "click", "read-only", "dashdom_*",
            "DashDOM_text", "dashdom_", "dashdom__text", "dashdom_text_", "dashdom_é",
            "dashdom_text\x00", "dashdom_text\n", "dashdom_text ", "," + TEXT, TEXT + ",",
            TEXT + ", " + READ, READ + ",," + TEXT, READ + "," + READ,
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                ToolPolicy(invalid)
        with self.assertRaises(ValueError):
            ToolPolicy(audit="false")

    def test_configuration_bounds(self):
        names = [f"dashdom_t{i}".ljust(MAX_NAME_LENGTH, "a") for i in range(MAX_NAMES)]
        self.assertEqual(parse_allowlist(",".join(names)), set(names))
        with self.assertRaises(ValueError):
            ToolPolicy(names[0] + "x")
        with self.assertRaises(ValueError):
            ToolPolicy(",".join(f"dashdom_t{i}" for i in range(MAX_NAMES + 1)))
        with self.assertRaises(ValueError):
            ToolPolicy("dashdom_" + "x" * 100_000)

    def test_default_preserves_all_worker_names_and_schemas(self):
        policy = ToolPolicy()
        self.assertFalse(policy.allows(READ))
        self.assertEqual(policy.bind(CATALOG), CATALOG)
        for tool in CATALOG:
            self.assertTrue(policy.allows(tool["name"]))
        self.assertFalse(policy.allows("dashdom_missing"))

    def test_filter_preserves_worker_order_and_binds_an_immutable_name_set(self):
        policy = ToolPolicy(TEXT + "," + READ)
        visible = policy.bind(CATALOG)
        self.assertEqual(visible, [CATALOG[0], CATALOG[2]])
        visible[0]["name"] = CLICK
        self.assertEqual(CATALOG[0]["name"], READ)
        with self.assertRaises(ValueError):
            policy.bind([{"name": CLICK}])
        self.assertTrue(policy.allows(READ))
        self.assertFalse(policy.allows(CLICK))

    def test_missing_ambiguous_or_invalid_catalog_does_not_enable_partial_access(self):
        for catalog in (
            [CATALOG[0]], [*CATALOG, CATALOG[0]], [*CATALOG, {}], [{"name": []}], None,
        ):
            policy = ToolPolicy(READ + "," + CLICK)
            with self.subTest(catalog=catalog), self.assertRaises(ValueError):
                policy.bind(catalog)
            self.assertFalse(policy.allows(READ))
            self.assertFalse(policy.allows(CLICK))

    def test_name_gate_precedes_worker_creation(self):
        policy = ToolPolicy(TEXT)
        factory = Mock()

        def call(params):
            if not policy.allows(params.get("name")):
                return False
            factory().call(params["name"], params.get("arguments", {}))
            return True

        self.assertFalse(call({"name": TEXT}))
        policy.bind(CATALOG)
        for name in (CLICK, READ, "dashdom_close_session", "dashdom_text\n", "dashdom_text.more",
                     "future.vendor-extension", {}, [TEXT], False, None, 2):
            self.assertFalse(call({"name": name, "arguments": {"role": "admin"}}))
        self.assertFalse(call({}))
        factory.assert_not_called()
        self.assertTrue(call({"name": TEXT}))
        factory.assert_called_once_with()
        factory.return_value.call.assert_called_once_with(TEXT, {})


class AuditTests(unittest.TestCase):
    def test_audit_is_opt_in_and_uses_only_the_requested_stream(self):
        out, err, provided = StringIO(), StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            quiet = ToolPolicy(READ, stream=provided)
            quiet.bind(CATALOG)
            self.assertTrue(quiet.allows(READ))
            self.assertEqual(provided.getvalue(), "")
            policy = ToolPolicy(READ, audit=True)
            policy.bind(CATALOG)
            self.assertTrue(policy.allows(READ))
            self.assertFalse(policy.allows(CLICK))
            self.assertFalse(policy.allows("https://private.invalid/\nnot-a-tool"))
            self.assertFalse(policy.allows({"id": "caller", "prompt": "private", "session_id": "tab"}))
        self.assertEqual(out.getvalue(), "")
        self.assertEqual([json.loads(line) for line in err.getvalue().splitlines()], [
            {"event": "tools/call", "decision": "allow", "tool": READ},
            *[{"event": "tools/call", "decision": "deny"}] * 3,
        ])

    def test_no_unreviewed_names_in_audit_only_mode(self):
        stream = StringIO()
        policy = ToolPolicy(audit=True, stream=stream)
        policy.bind(CATALOG)
        self.assertTrue(policy.allows("future.vendor-extension"))
        self.assertEqual(json.loads(stream.getvalue()), {"event": "tools/call", "decision": "allow"})

    def test_bounded_logging_does_not_change_later_decisions(self):
        name = "dashdom_tool".ljust(MAX_NAME_LENGTH, "a")
        stream = StringIO()
        policy = ToolPolicy(name, audit=True, stream=stream)
        policy.bind([{"name": name}])
        for _ in range(MAX_AUDIT_RECORDS + 2):
            self.assertTrue(policy.allows(name))
        self.assertFalse(policy.allows(CLICK))
        lines = stream.getvalue().splitlines(keepends=True)
        self.assertEqual(len(lines), MAX_AUDIT_RECORDS)
        for line in lines:
            self.assertTrue(line.endswith("\n"))
            self.assertLessEqual(len(line.encode("ascii")), MAX_AUDIT_LINE)
            self.assertEqual(json.loads(line)["tool"], name)

    def test_stream_failures_do_not_retry_or_publish_error_details(self):
        for failure in (OSError("private path"), ValueError("broken stream"), None):
            stream, err = Mock(), StringIO()
            stream.write.side_effect = failure
            stream.write.return_value = 1
            policy = ToolPolicy(READ, audit=True, stream=stream)
            policy.bind(CATALOG)
            with redirect_stderr(err):
                self.assertTrue(policy.allows(READ))
                self.assertFalse(policy.allows(CLICK))
            self.assertEqual(err.getvalue(), "")
            stream.write.assert_called_once()


if __name__ == "__main__":
    unittest.main()
