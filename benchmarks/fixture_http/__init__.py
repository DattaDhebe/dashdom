"""Shared HTTP server for local test fixtures."""

from http.server import ThreadingHTTPServer
from socketserver import TCPServer


class LoopbackServer(ThreadingHTTPServer):
    """Serve one fixture on an OS-assigned IPv4 loopback port."""

    def __init__(self, handler):
        super().__init__(("127.0.0.1", 0), handler)

    def server_bind(self):
        # HTTPServer.server_bind calls getfqdn even for a numeric address.
        # Local fixtures only use the bound address and assigned port.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]
