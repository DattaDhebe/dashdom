"""Replay the scripted extractor with optional real Hermes and LangChain hosts."""

import argparse
from http.server import ThreadingHTTPServer
import importlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
PLUGIN = HERE / "hermes-dashdom"
sys.path[:0] = [str(HERE), str(PLUGIN), str(HERE.parent / "dashdom")]
import scripted
from test_needs_javascript import HANDLED_CLIENT_FAILURES, Handler, TRAIN, ROOT

BINARY = None
HERMES = LANGCHAIN = DEVELOPMENT = False


class Scripted(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.origin = f"http://127.0.0.1:{cls.site.server_port}"
        cls.site.path = urlsplit(TRAIN[0])._replace(scheme="", netloc="").geturl()
        thread = Thread(target=cls.site.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(cls.site.server_close)
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(cls.site.shutdown)

    def setUp(self):
        self.site.document = (ROOT / "docs/routes.html").read_bytes()
        self.site.captures, self.site.unknown, self.site.posts = [], [], []

    def tearDown(self):
        self.assertFalse(self.site.posts or self.site.unknown)

    def replay(self, api):
        read = api.read_value

        def local(command, url, selector):
            self.assertEqual(command, [BINARY, "--https-only", "--allow-origin",
                                       "https://dattadhebe.github.io"])
            self.assertEqual(url, TRAIN[0])
            # The installed adapters have no private-network option.
            args = [BINARY, "--allow-private-network", "--allow-origin", self.origin]
            return read(args, self.origin + self.site.path, selector)

        return patch.object(api, "read_value", local)

    def checks(self, request):
        self.assertEqual(request(selector=TRAIN[1]), {"status": "ok", "untrusted_text": TRAIN[2]})
        self.assertEqual(request(selector=TRAIN[1], graphical=True)["status"], "graphical_handoff")
        self.assertEqual(len(self.site.captures), 1)
        self.site.document = b'<p id=result>CANARY</p><script>throw Error("CANARY")</script>'
        self.assertEqual(request(selector=TRAIN[1]), {"error": "script_failed"})
        self.assertEqual(len(self.site.captures), 2)
        if DEVELOPMENT:
            for code in HANDLED_CLIENT_FAILURES:
                with self.subTest(code=code):
                    self.site.document = b"<p id=result>CANARY</p><script>" + code + b"</script>"
                    self.assertEqual(request(selector=TRAIN[1]), {"error": "script_failed"})
            self.assertEqual(len(self.site.captures), 2 + len(HANDLED_CLIENT_FAILURES))

    def test_scripted(self):
        with self.replay(scripted):
            self.checks(lambda **kwargs: scripted.extract(BINARY, TRAIN[0], **kwargs))

    def test_limits_and_configuration(self):
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("CANARY", 30)) as run:
            for bad in ("https://127.0.0.1/private", "https://foo@example.org/",
                        "https://foo.local/path", "http://example.com/path"):
                self.assertEqual(scripted.extract(BINARY, bad, "h1"), {"error": "invalid_host_configuration"})
            self.assertEqual(scripted.extract(BINARY, TRAIN[0], " "), {"error": "invalid_arguments"})
            run.assert_not_called()
            self.assertEqual(scripted.extract(BINARY, TRAIN[0], "h1"), {"error": "timeout"})
            self.assertEqual(run.call_args.kwargs["timeout"], 30)
            self.assertNotIn("--allow-private-network", run.call_args.args[0])
            self.assertIn("--max-subrequests", run.call_args.args[0])
            self.assertIn("--compare-static", run.call_args.args[0])

    def test_graphical_handoff_is_manual(self):
        with (patch.dict(os.environ, DASHDOM_PAGE=TRAIN[0]),
              patch("webbrowser.open_new_tab", return_value=True) as open_tab,
              patch.object(sys, "argv", ["scripted.py", "--graphical"])):
            with self.assertRaises(SystemExit) as stopped:
                runpy.run_path(str(PLUGIN / "scripted.py"), run_name="__main__")
            self.assertEqual(stopped.exception.code, 0)
            open_tab.assert_called_once_with(TRAIN[0])

    def test_langchain(self):
        if not LANGCHAIN:
            self.skipTest("pass --langchain with langchain-core installed")
        from pydantic import ValidationError
        with self.replay(scripted):
            tool = scripted.langchain_scripted_tool(binary=BINARY, url=TRAIN[0])
            with self.assertRaises(ValidationError):
                tool.invoke(dict(selector="h1", url="https://example.org/"))
            self.checks(lambda **kwargs: tool.invoke(kwargs))

    def test_hermes(self):
        if not HERMES:
            self.skipTest("pass --hermes using a Hermes installation with hermes_sdk")
        import yaml
        from hermes_cli.plugins import PluginManager, PluginManifest, PluginContext
        from hermes_cli.plugin_sdk import registration
        from tools.registry import registry

        # Exercise the actual host registration and dispatch in a throwaway
        # process profile, without configuring a chat provider or starting a model.
        module = importlib.import_module("hermes-dashdom")
        manifest = PluginManifest(**yaml.safe_load((PLUGIN / "plugin.yaml").read_bytes()),
                                  source="user", path=str(PLUGIN))
        manager = PluginManager(owner_home=Path(os.environ["HERMES_HOME"]))
        try:
            registration(module)(PluginContext(manifest, manager))
            name, = manifest.provides_tools
            entry = registry.get_entry(name)
            self.assertEqual(name, "dashdom_extract_value")
            self.assertIsNotNone(entry)

            def invoke(**kwargs):
                return json.loads(entry.handler(kwargs))

            with self.replay(module.scripted):
                self.assertIn("error", invoke(selector="h1", url="https://example.org/"))
                self.checks(invoke)
        finally:
            manager.finalize()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dashdom", type=Path, required=True)
    parser.add_argument("--hermes", action="store_true")
    parser.add_argument("--langchain", action="store_true")
    parser.add_argument("--development", action="store_true",
                        help="Require development diagnostics for failed Worker and EventSource reads")
    args = parser.parse_args()
    BINARY = str(args.dashdom.resolve(strict=True))
    HERMES, LANGCHAIN, DEVELOPMENT = args.hermes, args.langchain, args.development
    with TemporaryDirectory() as profile:
        os.environ.update(HERMES_HOME=profile, DASHDOM_BINARY=BINARY, DASHDOM_PAGE=TRAIN[0],
                          LANGCHAIN_TRACING_V2="false", LANGSMITH_TRACING="false",
                          LANGCHAIN_TRACING="false", HERMES_OFFLINE="1")
        unittest.main(argv=[sys.argv[0]], verbosity=2)
