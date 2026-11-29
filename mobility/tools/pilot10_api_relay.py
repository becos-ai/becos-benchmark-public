"""Private host-controller Unix socket -> one fixed OpenCode peer API.

No TCP listener, arbitrary target, model transport or upstream API key. Native
OpenCode authentication is forwarded unchanged. This socket is never agent-mounted.
"""
from contextlib import contextmanager
import http.client
from http.server import BaseHTTPRequestHandler
import os
from pathlib import Path
import re
import socketserver
import threading


@contextmanager
def api_relay(path, target, port=4096):
    if not re.fullmatch(r'[a-z0-9][a-z0-9.-]*', target):
        raise ValueError('Invalid fixed API peer')
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('Invalid fixed API port')
    path = Path(path)
    if path.exists() or path.is_symlink():
        raise ValueError('API relay socket exists; refusing reuse')

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def forward(self):
            if not (self.path.startswith('/api/') or self.path == '/openapi.json'):
                self.send_error(404)
                return
            connection = http.client.HTTPConnection(target, port, timeout=16 * 60 * 60)
            sent_headers = False
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 <= length <= 32 * 1024 * 1024:
                    self.send_error(413)
                    return
                data = self.rfile.read(length) if length else None
                headers = {key: value for key, value in self.headers.items()
                           if key.lower() not in {'host', 'connection', 'transfer-encoding', 'accept-encoding'}}
                headers['Accept-Encoding'] = 'identity'
                connection.request(self.command, self.path, data, headers)
                response = connection.getresponse()
                self.send_response(response.status)
                for key, value in response.getheaders():
                    if key.lower() not in {'transfer-encoding', 'connection', 'keep-alive'}:
                        self.send_header(key, value)
                self.send_header('Connection', 'close')
                self.end_headers()
                sent_headers = True
                while chunk := response.read1(65536):
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (OSError, ValueError, http.client.HTTPException):
                if not sent_headers:
                    self.send_error(502, 'Private OpenCode API unavailable')
            finally:
                self.close_connection = True
                connection.close()

        do_GET = do_POST = do_PATCH = do_DELETE = do_PUT = forward

    class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

    server = Server(str(path), Handler)
    os.chmod(path, 0o600)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield str(path)
    finally:
        server.shutdown()
        server.server_close()
        worker.join()
