"""Private Unix -> loopback fake API: auth and streamed bytes remain intact."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pilot10_api_relay import api_relay


class RelayTests(unittest.TestCase):
    def test_auth_status_and_sse_are_preserved_on_the_private_socket(self):
        class FakeAPI(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.headers.get('Authorization') != 'Basic fixture':
                    self.send_response(401)
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                body = b'data: first\n\ndata: second\n\n' if self.path == '/api/events' else b'{"healthy":true}'
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Content-Type', 'text/event-stream' if self.path == '/api/events' else 'application/json')
                self.end_headers()
                self.wfile.write(body)
                self.wfile.flush()

        upstream = ThreadingHTTPServer(('127.0.0.1', 0), FakeAPI)
        worker = threading.Thread(target=upstream.serve_forever, daemon=True)
        worker.start()
        try:
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'api.sock'

                def request(endpoint, auth='Basic fixture'):
                    connection = http.client.HTTPConnection('localhost', timeout=3)
                    stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                    stream.settimeout(3)
                    stream.connect(str(path))
                    connection.sock = stream
                    try:
                        connection.request('GET', endpoint, headers={'Authorization': auth})
                        response = connection.getresponse()
                        return response.status, response.read()
                    finally:
                        connection.close()

                with api_relay(path, '127.0.0.1', upstream.server_port):
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    self.assertEqual(request('/api/info'), (200, b'{"healthy":true}'))
                    self.assertEqual(request('/api/info', auth='wrong')[0], 401)
                    self.assertEqual(request('/api/events'), (200, b'data: first\n\ndata: second\n\n'))
                    self.assertEqual(request('/task/begin')[0], 404)
                with self.assertRaises(ValueError):
                    with api_relay(path, '127.0.0.1', upstream.server_port):
                        pass
        finally:
            upstream.shutdown()
            upstream.server_close()
            worker.join()

    def test_target_is_configuration_not_an_arbitrary_request_proxy(self):
        with tempfile.TemporaryDirectory() as directory:
            for target in ('http://outside.example', 'peer/../../escape', ''):
                with self.assertRaises(ValueError):
                    with api_relay(Path(directory) / 'api.sock', target):
                        pass


if __name__ == '__main__':
    unittest.main()
