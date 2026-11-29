"""Memory egress proxy: only CONNECT dev.becos.ai:443; bytes relayed unchanged. No real network."""
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pilot10_memory_proxy import memory_proxy, parse_connect


class MemoryProxyTests(unittest.TestCase):
    def test_only_dev_becos_https_is_allowed(self):
        self.assertEqual(parse_connect(b'CONNECT dev.becos.ai:443 HTTP/1.1\r\n\r\n'), ('dev.becos.ai', 443))
        for line in (b'CONNECT becos.ai:443 HTTP/1.1', b'CONNECT www.becos.ai:443 HTTP/1.1',
                     b'CONNECT dev.becos.ai:80 HTTP/1.1', b'CONNECT openrouter.ai:443 HTTP/1.1',
                     b'GET http://dev.becos.ai/ HTTP/1.1', b'CONNECT dev.becos.ai.evil.example:443 HTTP/1.1',
                     b'garbage'):
            self.assertIsNone(parse_connect(line + b'\r\n\r\n'), line)

    def test_tunnel_relays_bytes_and_refuses_others(self):
        echo = socket.socket()
        echo.bind(('127.0.0.1', 0))
        echo.listen()

        def serve():
            connection, _ = echo.accept()
            with connection:
                connection.sendall(connection.recv(100).upper())
        threading.Thread(target=serve, daemon=True).start()
        targets = []

        def connect(target, timeout):
            targets.append(target)
            return socket.create_connection(echo.getsockname(), timeout=timeout)

        with tempfile.TemporaryDirectory() as directory:
            journal = Path(directory) / 'proxy.jsonl'
            with memory_proxy('127.0.0.1', 0, journal, connect) as proxy:
                port = int(proxy['url'].rsplit(':', 1)[1])
                with socket.create_connection(('127.0.0.1', port), timeout=5) as client:
                    client.sendall(b'CONNECT dev.becos.ai:443 HTTP/1.1\r\nHost: dev.becos.ai:443\r\n\r\n')
                    self.assertIn(b' 200 ', client.recv(100))
                    client.sendall(b'opaque tls bytes')
                    self.assertEqual(client.recv(100), b'OPAQUE TLS BYTES')
                with socket.create_connection(('127.0.0.1', port), timeout=5) as client:
                    client.sendall(b'CONNECT openrouter.ai:443 HTTP/1.1\r\n\r\n')
                    self.assertIn(b' 403 ', client.recv(100))
                self.assertEqual(proxy['stats'], {'allowed': 1, 'refused': 1})
            self.assertEqual(targets, [('dev.becos.ai', 443)])
            text = journal.read_text()
            self.assertNotIn('opaque', text)
        echo.close()


if __name__ == '__main__':
    unittest.main()
