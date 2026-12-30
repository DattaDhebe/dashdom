"""Check the exported nodes and exercise the bridge without n8n or a network."""

import json
from pathlib import Path
import sys
from unittest import TestCase, main
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import UUID

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "local-api"))
import test_server as bridge


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON property")
    return result


class Workflow(TestCase):
    def setUp(self):
        self.workflow = json.loads((HERE / "dashdom-read.json").read_bytes(), object_pairs_hook=unique_object)
        self.trigger, self.read = self.workflow["nodes"]
        self.params = self.read["parameters"]

    def test_manual_only(self):
        workflow = self.workflow
        self.assertEqual(set(workflow), {"name", "active", "nodes", "connections", "settings"})
        self.assertIs(workflow["active"], False)
        self.assertEqual(workflow["settings"], {
            "executionOrder": "v1", "saveManualExecutions": False, "saveExecutionProgress": False,
        })
        keys = {"id", "name", "type", "typeVersion", "position", "parameters"}
        self.assertEqual(set(self.trigger), keys)
        self.assertEqual(set(self.read), keys | {"retryOnFail", "onError"})
        self.assertNotEqual(UUID(self.trigger["id"]), UUID(self.read["id"]))
        self.assertNotEqual(self.trigger["name"], self.read["name"])
        self.assertEqual(self.trigger["type"], "n8n-nodes-base.manualTrigger")
        self.assertEqual(self.trigger["typeVersion"], 1)
        self.assertEqual(self.trigger["parameters"], {})
        self.assertEqual(self.read["type"], "n8n-nodes-base.httpRequest")
        self.assertEqual(self.read["typeVersion"], 4.5)
        self.assertIs(self.read["retryOnFail"], False)
        self.assertEqual(self.read["onError"], "stopWorkflow")
        self.assertEqual(workflow["connections"], {
            self.trigger["name"]: {"main": [[{"node": self.read["name"], "type": "main", "index": 0}]]},
        })

    def test_fixed_request_and_unbound_credential(self):
        params = self.params
        self.assertEqual(set(params), {"method", "url", "authentication", "genericAuthType",
                                       "sendBody", "contentType", "specifyBody", "jsonBody", "options"})
        self.assertEqual(params["url"], "http://127.0.0.1:8797/v1/read")
        self.assertEqual(params["method"], "POST")
        self.assertEqual(params["authentication"], "genericCredentialType")
        self.assertEqual(params["genericAuthType"], "httpHeaderAuth")
        self.assertIs(params["sendBody"], True)
        self.assertEqual(params["contentType"], "json")
        self.assertEqual(params["specifyBody"], "json")
        body = json.loads(params["jsonBody"], object_pairs_hook=unique_object)
        self.assertEqual(body, {"url": "https://example.org/", "format": "overview", "no_js": True})
        self.assertIs(body["no_js"], True)
        self.assertEqual(params["options"], {
            "redirect": {"redirect": {"followRedirects": False}},
            "response": {"response": {"responseFormat": "json", "neverError": False}},
            "timeout": 50000,
        })

    def test_bridge_contract(self):
        endpoint = urlsplit(self.params["url"])
        request = dict(method=self.params["method"], path=endpoint.path, host=endpoint.netloc,
                       mime="application/" + self.params["contentType"], raw=self.params["jsonBody"].encode())
        with patch.object(bridge.server.subprocess, "run") as worker:
            self.assertIn(b"401 Unauthorized", bridge.request(**request, token=""))
            worker.assert_not_called()
            worker.return_value.stdout = b'{"title":"Example Domain"}'
            response = bridge.request(**request)
            self.assertIn(b"200 OK", response)
            self.assertEqual(json.loads(response.split(b"\r\n\r\n", 1)[1]), {"title": "Example Domain"})
            worker.assert_called_once()
            self.assertEqual(worker.call_args.args[0], [
                "/opt/dashdom", "navigate", "https://example.org/", "--overview", "--no-js",
            ])
            self.assertNotIn(bridge.server.TOKEN, worker.call_args.kwargs["env"])


if __name__ == "__main__":
    main()
