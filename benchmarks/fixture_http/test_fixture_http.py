"""Check the numeric fixture bind without contacting a DNS resolver."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fixture_http import LoopbackServer

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from check_codex import CodexSite


class FixtureTests(unittest.TestCase):
    def test_codex_site_binds_without_looking_up_the_hostname(self):
        with patch("socket.getfqdn", side_effect=AssertionError), \
                patch("socket.gethostbyaddr", side_effect=AssertionError), \
                patch("socket.getaddrinfo", side_effect=AssertionError), \
                CodexSite() as site:
            self.assertEqual(site.base, f"http://127.0.0.1:{site.server_port}")
            self.assertEqual(site.socket.getsockname(), ("127.0.0.1", site.server_port))
        self.assertEqual(site.fileno(), -1)

    def test_numeric_bind_without_resolver(self):
        with patch("socket.getfqdn", side_effect=AssertionError), \
                patch("socket.gethostbyaddr", side_effect=AssertionError), \
                patch("socket.getaddrinfo", side_effect=AssertionError), \
                LoopbackServer(BaseHTTPRequestHandler) as site:
            self.assertIsInstance(site, ThreadingHTTPServer)
            self.assertEqual(site.server_name, "127.0.0.1")
            self.assertGreater(site.server_port, 0)
            self.assertEqual(site.server_address, (site.server_name, site.server_port))
            self.assertEqual(site.socket.getsockname(), site.server_address)
        self.assertEqual(site.fileno(), -1)

    def test_independent_concurrent_fixtures(self):
        with LoopbackServer(BaseHTTPRequestHandler) as first, LoopbackServer(BaseHTTPRequestHandler) as second:
            self.assertNotEqual(first.server_port, second.server_port)
            self.assertEqual(first.server_name, second.server_name)


if __name__ == "__main__":
    unittest.main()
