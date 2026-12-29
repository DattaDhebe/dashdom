"""Offline checks for the DashDOM v1 CLI and MCP compatibility floor."""

from copy import deepcopy
import json
from pathlib import Path
from subprocess import CompletedProcess
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_v1_contract import BASELINE, call, check_cli, check_tools, cli


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.schemas = deepcopy(BASELINE)

    def check(self):
        check_tools([dict(name=k, inputSchema=v) for k, v in self.schemas.items()])

    def test_all_tools_and_compatible_extensions(self):
        self.assertEqual(len(BASELINE), 22)
        self.schemas["dashdom_extra"] = {"type": "object"}
        nav = self.schemas["dashdom_navigate"]["properties"]
        nav["extra"] = {"type": "integer", "default": 1}
        nav["view"]["enum"].append("outline")
        nav["idle_ms"]["maximum"] += 1
        nav["url"]["description"] = "Updated instructions"
        self.check()

    def test_renames(self):
        self.schemas["dashdom_new"] = self.schemas.pop("dashdom_click")
        with self.assertRaisesRegex(ValueError, "dashdom_click: missing tool"):
            self.check()
        self.schemas["dashdom_click"] = self.schemas.pop("dashdom_new")
        args = self.schemas["dashdom_click"]["properties"]
        args["renamed"] = args.pop("element_ref")
        with self.assertRaisesRegex(ValueError, "element_ref: missing"):
            self.check()

    def test_tightened_schema(self):
        for key, changes, reason in [
            ("session_id", {"type": "string"}, "argument type"),
            ("selector", {"type": "integer"}, "argument type"),
            ("text_only", {"default": True}, "changed default"),
            ("locator", {"default": 0}, "changed default"),
            ("limit", {"maximum": 2}, "narrower maximum"),
        ]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, reason):
                self.schemas = deepcopy(BASELINE)
                self.schemas["dashdom_extract"]["properties"][key].update(changes)
                self.check()

    def test_new_required_argument_or_nested_field(self):
        workflow = self.schemas["dashdom_workflow"]
        workflow["required"].append("fields")
        with self.assertRaisesRegex(ValueError, "newly required"):
            self.check()
        workflow["required"].remove("fields")
        field = workflow["properties"]["fields"]["items"]
        field["required"].append("role")
        with self.assertRaisesRegex(ValueError, r"fields\[\]: newly required"):
            self.check()

    def test_referenced_view_lost_choice(self):
        schema = self.schemas["dashdom_navigate"]
        fields = schema["properties"]
        choices = fields["view"]["enum"]
        fields["view"] = {"$ref": "#/$defs/View"}
        schema["$defs"] = {"View": {"oneOf": [{"type": "string", "const": s} for s in choices]}}
        self.check()
        schema["$defs"]["View"]["oneOf"].pop()
        with self.assertRaisesRegex(ValueError, "view: narrower enum"):
            self.check()

    def test_broken_replies(self):
        client = Mock()
        data = {"error": "No page", "diagnostic": {"code": "no_page", "stage": "other", "hint": "Read first"}}
        result = client._request.return_value = dict(
            content=[dict(type="text", text=json.dumps(data))], structuredContent=data, isError=True)
        with self.assertRaisesRegex(ValueError, "incompatible diagnostic"):
            call(client, "snapshot", error=("no_page", "navigation"))
        result["content"][0]["text"] = "{}"
        with self.assertRaisesRegex(ValueError, "reply mismatch"):
            call(client, "snapshot")

    @patch("check_v1_contract.subprocess.run")
    def test_cli_channels_and_exit_status(self, run):
        for code, stdout, stderr, error in [(1, b"{}", b"", False), (0, b"", b"{}", True),
                                             (1, b"{}", b"{}", True), (0, b"[]", b"", False)]:
            with self.subTest(code=code, stdout=stdout, error=error), self.assertRaises(ValueError):
                run.return_value = CompletedProcess([], code, stdout, stderr)
                cli("dashdom", "navigate", "http://127.0.0.1/", error=error)

    @patch("check_v1_contract.cli")
    def test_cli_text_gap_fails(self, invoke):
        url = "http://127.0.0.1/"
        invoke.side_effect = [
            dict(url=url, status=200, title="Fixture", text="Trips Search", revision=1,
                 elements=[dict(reference="a", value="Tokyo"), dict(reference="b", text="Search")]),
            dict(url=url, elements=[dict(tag="h1", text="Static")]),
            dict(url=url, offset=0, next_offset=5, total=12, text="Trips"),
            dict(url=url, offset=5, next_offset=None, total=12, text="Search"),
        ]
        with self.assertRaisesRegex(ValueError, "CLI text continuation"):
            check_cli("dashdom", url)


if __name__ == "__main__":
    unittest.main()
