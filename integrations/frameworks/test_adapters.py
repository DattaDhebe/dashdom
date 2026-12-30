"""Run real reader adapters against local HTTP fixtures, without accounts or model calls.

    python -B test_adapters.py path/to/dashdom [--libs path/to/dependencies]

By default each framework runs in its own process and temporary home. Use
--framework to select a single installed integration.
"""

import argparse
import asyncio
from contextlib import chdir
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
import inspect
import json
import os
from pathlib import Path
import site
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

HERE = Path(__file__).resolve().parent
PACKAGES = {"langchain": "langchain-core", "llamaindex": "llama-index-core",
            "crewai": "crewai", "autogen": "autogen-core"}


def isolate(root):
    # Use no inherited account settings, project .env files or model keys.
    keep = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT",
                                       "LANG", "LC_ALL") if k in os.environ}
    os.environ.clear()
    os.environ.update(keep)
    for key in ("HOME", "USERPROFILE", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME",
                "CREWAI_STORAGE_DIR", "LLAMA_INDEX_CACHE_DIR", "TIKTOKEN_CACHE_DIR", "TEMP", "TMP"):
        os.environ[key] = root
    for key, name in (("LOCALAPPDATA", "Local"), ("APPDATA", "Roaming")):
        path = Path(root) / "AppData" / name
        path.mkdir(parents=True)
        os.environ[key] = str(path)
    os.environ.update(OTEL_SDK_DISABLED="true", CREWAI_TESTING="true", CREWAI_DISABLE_TRACKING="true",
                      CREWAI_DISABLE_TELEMETRY="true", CREWAI_DISABLE_VERSION_CHECK="true",
                      CREWAI_TRACING_ENABLED="false", LANGCHAIN_TRACING_V2="false",
                      LANGSMITH_TRACING="false", PYTHON_DOTENV_DISABLED="1", DO_NOT_TRACK="1",
                      HF_HUB_OFFLINE="1", LITELLM_LOCAL_MODEL_COST_MAP="True")

    # Framework imports and tool calls have no reason to contact outside hosts.
    def offline(event, args):
        if event in ("socket.getaddrinfo", "socket.gethostbyname"):
            host = args[0]
        elif event in ("socket.connect", "socket.sendto") and isinstance(args[1], tuple):
            host = args[1][0]
        else:
            return
        if host not in ("127.0.0.1", "::1", "localhost", None):
            raise OSError("Framework fixture permits only loopback")

    sys.addaudithook(offline)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.journal.append((self.path, self.headers.get("Cookie")))
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", self.server.blocked + "/redirect-target")
            self.end_headers()
            return
        page = b"""<html lang=en><title>Board</title><h1>Train 57</h1>
                   <script>document.querySelector('h1').textContent='Changed';fetch('/js')</script>
                   <input value='secret'><p hidden>hidden</p></html>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Set-Cookie", "fixture=private; Path=/; HttpOnly")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)


@unittest.skipUnless(__name__ == "__main__", "Run test_adapters.py with a source-built DashDOM CLI")
class AdapterTests(unittest.TestCase):
    def test_host_and_framework(self):
        import dashdom_adapters as adapters
        from dashdom import DashDOMError

        for module in ("langchain_core", "llama_index.core", "crewai", "autogen_core"):
            self.assertNotIn(module, sys.modules)
        factory = getattr(adapters, FRAMEWORK + ("_reader" if FRAMEWORK == "llamaindex" else "_tool"))
        with self.assertRaises(TypeError):
            factory()
        for origins in (None, [], "https://example.org", [""], ["https://example.org"] * 65):
            with self.assertRaises(ValueError):
                factory(allow_origins=origins)
        for invalid in (dict(allow_private_network="false"), dict(https_only=1), dict(binary="")):
            with self.assertRaises(ValueError):
                factory(allow_origins=["https://example.org"], **invalid)

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as allowed, \
                ThreadingHTTPServer(("127.0.0.1", 0), Handler) as blocked:
            origin = f"http://127.0.0.1:{allowed.server_port}"
            other = allowed.blocked = f"http://127.0.0.1:{blocked.server_port}"
            origins = [origin]
            adapter = factory(allow_origins=origins, binary=BINARY, https_only=False, allow_private_network=True)
            origins[:] = [other]  # The caller's mutable list cannot change a configured tool.
            invoke = self.runner(adapter)
            servers = (allowed, blocked)
            threads = []
            for server in servers:
                server.journal = []
                thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
                thread.start()
                threads.append(thread)
            try:
                public = factory(allow_origins=[origin], binary=BINARY, https_only=False)
                with self.assertRaises(DashDOMError):
                    self.runner(public)(url=origin + "/private")
                for path in ("/first", "/second"):
                    result = invoke(url=origin + path)
                    self.assertEqual(result["url"], origin + path)
                    self.assertEqual(result["title"], "Board")
                    self.assertEqual(result["status"], 200)
                    self.assertEqual(result["text"], "Train 57")
                    self.assertFalse({"session_id", "controls", "revision"} & result.keys())
                for url in (other + "/direct", origin + "/redirect"):
                    with self.assertRaises(DashDOMError) as exc:
                        invoke(url=url)
                    self.assertIn("code", exc.exception.diagnostic)
                # Some frameworks discard unknown fields, others reject them.
                # Neither behavior can grant another origin or enable scripting.
                with self.assertRaises((TypeError, ValueError, DashDOMError)):
                    invoke(url=other + "/extra", allow_origins=[other], javascript=True)
                self.assertEqual(allowed.journal, [("/first", None), ("/second", None), ("/redirect", None)])
                self.assertEqual(blocked.journal, [])
            finally:
                for server in servers:
                    server.shutdown()
                for thread in threads:
                    thread.join(timeout=5)

    def runner(self, adapter):
        if FRAMEWORK == "llamaindex":
            from llama_index.core.readers.base import BaseReader
            from llama_index.core.schema import Document

            self.assertIsInstance(adapter, BaseReader)
            self.assertEqual(list(inspect.signature(adapter.load_data).parameters), ["url"])

            def load(**fields):
                doc, = adapter.load_data(**fields)
                self.assertIsInstance(doc, Document)
                return dict(doc.metadata, text=doc.text)
            return load

        self.assertEqual(adapter.name, "dashdom_read")
        if FRAMEWORK == "autogen":
            from autogen_core import CancellationToken
            from autogen_core.tools import FunctionTool

            self.assertIsInstance(adapter, FunctionTool)
            self.assertTrue(adapter.schema["strict"])
            schema = adapter.schema["parameters"]

            def run(fields):
                return asyncio.run(adapter.run_json(fields, CancellationToken()))
        else:
            schema = adapter.args_schema.model_json_schema()
            if FRAMEWORK == "langchain":
                from langchain_core.tools import StructuredTool
                self.assertIsInstance(adapter, StructuredTool)
                run = adapter.invoke
            else:
                from crewai.tools import BaseTool
                self.assertIsInstance(adapter, BaseTool)

                def run(fields):
                    return adapter.run(**fields)

        self.assertEqual(list(schema["properties"]), ["url"])
        self.assertEqual(schema["required"], ["url"])
        self.assertFalse(schema["additionalProperties"])
        return lambda **fields: json.loads(run(fields))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sdk = parser.add_mutually_exclusive_group(required=True)
    sdk.add_argument("binary", nargs="?", type=Path)
    sdk.add_argument("--installed", type=Path, help="Test SDK installed under this directory with its own binary")
    parser.add_argument("--framework", choices=PACKAGES)
    parser.add_argument("--libs", type=Path, help="Additional trusted site-packages directory")
    args = parser.parse_args()
    if args.framework is None:
        for name in PACKAGES:
            subprocess.run([sys.executable, "-B", *sys.argv, "--framework", name], check=True, timeout=180)
    else:
        BINARY = args.binary.resolve(strict=True) if args.binary else None
        installation = args.installed.resolve(strict=True) if args.installed else None
        FRAMEWORK = args.framework
        libs = args.libs.resolve(strict=True) if args.libs else None
        with TemporaryDirectory(prefix="dashdom-framework-") as folder, chdir(folder):
            isolate(folder)
            if libs:
                site.addsitedir(str(libs))  # Also load platform-specific .pth files on embedded Python.
            sys.path[:0] = [str(HERE), str(installation or HERE.parent / "clients")]
            if installation:
                import dashdom
                if not Path(dashdom.__file__).resolve().is_relative_to(installation):
                    raise RuntimeError("Wrong Python SDK installation")
            print(PACKAGES[FRAMEWORK], version(PACKAGES[FRAMEWORK]), flush=True)
            unittest.main(argv=[sys.argv[0]])
