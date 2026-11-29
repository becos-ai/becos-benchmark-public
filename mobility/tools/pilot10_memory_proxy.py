"""CONNECT-only egress for the becos plugin: dev.becos.ai:443 and nothing else.

Runs in the gateway peer, never in the coding container. TLS stays end-to-end between the plugin
and dev.becos.ai (this proxy never sees tokens or payloads). Production becos.ai hosts and every
other destination are refused. No access log of paths or headers.
"""
from contextlib import contextmanager
import json
from pathlib import Path
import select
import socket
import socketserver
import threading
import time

ALLOWED = ('dev.becos.ai', 443)


def parse_connect(head):
    """Return (host, port) for an allowed CONNECT request line, else None."""
    try:
        line = head.split(b'\r\n', 1)[0].decode('ascii')
        method, target, version = line.split(' ')
        host, port = target.rsplit(':', 1)
        host, port = host.strip('[]').lower().rstrip('.'), int(port)
    except (ValueError, UnicodeDecodeError):
        return None
    if method != 'CONNECT' or not version.startswith('HTTP/1.') or (host, port) != ALLOWED:
        return None
    return host, port


@contextmanager
def memory_proxy(hostname='0.0.0.0', port=3128, journal=None, connect=socket.create_connection, delay_seconds=0):
    """delay_seconds: FREE TESTS ONLY — hold each allowed tunnel before connecting, to simulate a slow backend."""
    stats = {'allowed': 0, 'refused': 0}
    lock = threading.Lock()

    def note(kind):
        with lock:
            stats[kind] += 1
            if journal:
                with Path(journal).open('a') as stream:
                    stream.write(json.dumps({'at': time.time(), 'type': 'memory_proxy_' + kind}) + '\n')

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            client = self.request
            client.settimeout(10)
            head = b''
            try:
                while b'\r\n\r\n' not in head and len(head) < 8192:
                    chunk = client.recv(1024)
                    if not chunk:
                        return
                    head += chunk
            except OSError:
                return
            target = parse_connect(head)
            if not target:
                note('refused')
                client.sendall(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
                return
            try:
                upstream = connect(target, timeout=10)
            except OSError:
                note('refused')
                client.sendall(b'HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\nConnection: close\r\n\r\n')
                return
            if delay_seconds:
                time.sleep(delay_seconds)
            note('allowed')
            client.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            rest = head.split(b'\r\n\r\n', 1)[1]
            client.settimeout(None)
            upstream.settimeout(None)
            with upstream:
                if rest:
                    upstream.sendall(rest)
                sockets = [client, upstream]
                while True:
                    ready, _, _ = select.select(sockets, [], [], 900)
                    if not ready:
                        return
                    for source in ready:
                        data = source.recv(65536)
                        if not data:
                            return
                        (upstream if source is client else client).sendall(data)

    class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
        daemon_threads = True
        allow_reuse_address = True

    server = Server((hostname, port), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield {'url': f'http://{hostname}:{server.server_address[1]}', 'stats': stats}
    finally:
        server.shutdown()
        server.server_close()
        worker.join()
