import socket
import unittest
from http.server import BaseHTTPRequestHandler
from scripts.start_mobile_preview import ensure_port_available
from web_server import ExclusiveHTTPServer


class PreviewPortTests(unittest.TestCase):
    def test_running_server_blocks_second_server_and_preview(self):
        with ExclusiveHTTPServer(('127.0.0.1',0),BaseHTTPRequestHandler) as server:
            with self.assertRaisesRegex(RuntimeError,'already in use'):
                ensure_port_available(server.server_port)
            with self.assertRaises(OSError):
                ExclusiveHTTPServer(('127.0.0.1',server.server_port),BaseHTTPRequestHandler)

    def test_available_port_passes_probe(self):
        ensure_port_available(0)
