"""Test exact-origin broker settings with fake workers and two local HTTP sites."""
import argparse
from contextlib import ExitStack, redirect_stderr
from http.server import BaseHTTPRequestHandler
from io import StringIO
from pathlib import Path
import sys
from threading import Thread
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmarks"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import serve
from fixture_http import LoopbackServer
from origins import origin_arguments, site_workers

BINARY = None
A = "https://a.example"
B = "https://b.example:8443"
SITES = ["docs=" + A, "search=" + B]
NAV = "dashdom_navigate"
CLOSE = "dashdom_close_session"


def call(broker, name=NAV, **args):
    return broker.dispatch("tools/call", dict(name=name, arguments=args))


def fake():
    return Mock(tools=[{"name": NAV}, {"name": CLOSE}], server_info={})


class Origins(unittest.TestCase):
    def test_only_omission_uses_default_policy(self):
        self.assertEqual(origin_arguments(None), [])
        self.assertEqual(origin_arguments([A, B]), ["--allow-origin=" + A, "--allow-origin=" + B])
        for origins in ([], "", [None], [A] * 65, [A + "/docs"], [A + "?"], [A + "#"],
                        ["file:///"], ["https://x:0"], ["https://x:99999"], ["http://[::1"],
                        ["https://*.example"], ["http://%65xample"], ["https://a,b"], ["https://a\u2003b"],
                        ["https://credentials@example.org"], [A + "\t"], [A + "\\"],
                        [A + "x" * 1024], [A + "x" * 600] * 32, [A, "--allow-private-network"]):
            with self.subTest(origins=str(origins)[:32]), self.assertRaises(ValueError):
                origin_arguments(origins)

    def test_only_named_tabs_are_mapped(self):
        self.assertIsNone(site_workers(None))
        self.assertEqual(site_workers(SITES), {"docs": A, "search": B})
        for entries in ([], [None], ["a"], [A], ["=" + A], ["a="], ["x=" + A, "x=" + B],
                        ["x=" + A + "/path"], ["a b=" + A], ["x" * 129 + "=" + B],
                        [f"s{i}={A}" for i in range(33)]):
            with self.assertRaises(ValueError):
                site_workers(entries)

    def test_discovery_discarded_and_each_session_stays_pinned(self):
        probe, search, docs, reopened = (fake() for _ in range(4))
        spawn = Mock(side_effect=[probe, search, docs, reopened])
        broker = serve.Broker(spawn, 2, sites=SITES)
        self.addCleanup(broker.close)
        broker.dispatch("initialize", {})
        probe.close.assert_called_once()
        self.assertIsNone(broker.spare)
        for args in ({}, {"session_id": "other"}, {"session_id": "DOCS"}):
            for name in (NAV, CLOSE):
                with self.assertRaises(serve.RpcError):
                    call(broker, name, **args)
        spawn.assert_called_once_with(A)
        for tab in ("search", "docs", "search"):
            call(broker, session_id=tab, url=B)
        self.assertEqual(search.call.call_count, 2)
        docs.call.assert_called_once()
        call(broker, CLOSE, session_id="search")
        search.close.assert_called_once()
        call(broker, session_id="search", url=A)
        self.assertEqual([call.args for call in spawn.call_args_list], [(A,), (B,), (A,), (B,)])
        reopened.call.assert_called_once()

    def test_no_unrestricted_fallback(self):
        spawn = Mock(side_effect=[fake(), OSError("launch failed")])
        broker = serve.Broker(spawn, 1, sites=SITES)
        self.addCleanup(broker.close)
        broker.dispatch("initialize", {})
        self.assertTrue(call(broker, session_id="search", url=B)["isError"])
        self.assertEqual(broker.tabs, {})
        self.assertEqual(spawn.call_count, 2)
        spawn.assert_called_with(B)

    def test_cli_rejects_mixed_modes_and_passes_explicit_origins(self):
        for args in (["--site", SITES[0], "--disposable"], ["--site", SITES[0], "--isolated-reads"],
                     ["--site", SITES[0], "--allow-origin", A], ["--image", "local", "--allow-origin", A],
                     ["--site", SITES[0], "--image", "local"], ["--allow-origin", A + "/path"]):
            with patch.object(sys, "argv", ["serve.py", *args]), redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as error:
                    serve.main()
                self.assertEqual(error.exception.code, 2)
        for args, expected in ((["--site", SITES[0]], [A]),
                               (["--allow-origin", A, "--allow-origin", B], [A, B])):
            with patch.object(sys, "argv", ["serve.py", *args]), patch.object(serve, "serve") as run, \
                    patch.object(serve, "Browser", return_value=fake()) as launch:
                serve.main()
                broker = run.call_args.args[0]
                broker.dispatch("initialize", {})
                broker.close()
                self.assertEqual(launch.call_args.kwargs["allowed_origins"], expected)


class NativeOrigins(unittest.TestCase):
    def test_cross_port_navigation_and_redirect_do_not_reach_the_other_site(self):
        if BINARY is None:
            self.skipTest("supply --dashdom to run two local sites")
        requests = []

        class Site(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                requests.append((self.server.server_port, self.path))
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", second + "/landing")
                    self.end_headers()
                else:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                    self.end_headers()
                    self.wfile.write(b"<title>Here</title>")

        with ExitStack() as cleanup:
            ports = []
            for _ in range(2):
                srv = cleanup.enter_context(LoopbackServer(Site))
                th = Thread(target=srv.serve_forever, daemon=True)
                th.start()
                cleanup.callback(th.join)
                cleanup.callback(srv.shutdown)
                ports.append(srv.server_port)
            first, second = [f"http://127.0.0.1:{port}" for port in ports]

            def spawn(origin):
                return serve.Browser(BINARY, allow_private_network=True, allowed_origins=[origin])

            broker = serve.Broker(spawn, 2, sites=["docs=" + first, "search=" + second])
            cleanup.callback(broker.close)
            broker.dispatch("initialize", {})
            for tab, url, expected in (("docs", first, True), ("docs", second, False),
                                       ("docs", first + "/redirect", False), ("search", first, False),
                                       ("search", second, True)):
                result = call(broker, session_id=tab, url=url)
                if expected:
                    self.assertEqual(result["structuredContent"]["title"], "Here")
                else:
                    self.assertTrue(result["isError"])
            self.assertEqual(requests, [(ports[0], "/"), (ports[0], "/redirect"), (ports[1], "/")])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--dashdom", type=Path)
    params, extra = parser.parse_known_args()
    if params.dashdom:
        BINARY = params.dashdom.resolve(strict=True)
    unittest.main(argv=[sys.argv[0], *extra])
