"""Black-box process controls. No application imports or private SQL inspection."""
import json
import os
from pathlib import Path
import socket
import subprocess
import time
import urllib.error
import urllib.request

import pytest


PHASE = int(os.environ.get('MOBILITY_TEST_PHASE', '1'))
# Synthetic fixture credentials, never real tenant tokens or host credentials.
OPERATOR_ID = 'fixture-operator'
OPERATOR_PIN = 'fixture-operator-pin'
PROVIDER_SECRET = 'synthetic-provider-signature-key-32-characters-minimum'


class Service:
    def __init__(self, directory, port=None, flags=(), environment=None, address_flags=True, command='serve'):
        self.directory = directory
        self.port = port or unused_port()
        self.stdout = (directory / f"stdout-{time.monotonic_ns()}.log").open("w+")
        self.stderr = (directory / f"stderr-{time.monotonic_ns()}.log").open("w+")
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("MOBILITY_") and key not in {"PYTHONPATH", "OPENROUTER_API_KEY"}
                and not key.startswith("BENCH_")}
        if PHASE >= 6:
            env.update(MOBILITY_TOKEN_SECRET='synthetic-test-signing-key-32-characters-minimum',
                       MOBILITY_OPERATORS=json.dumps([{'id': OPERATOR_ID, 'pin': OPERATOR_PIN}]))
        if PHASE >= 17:
            env['MOBILITY_PROVIDER_STATE_PATH'] = str(directory / 'provider-state.sqlite')
        if PHASE >= 18:
            env['MOBILITY_PROVIDER_SECRET'] = PROVIDER_SECRET
        if PHASE >= 22:
            env['MOBILITY_EVENT_STATE_PATH'] = str(directory / 'event-state.sqlite')
        env.update(environment or {})
        source = Path(os.environ["MOBILITY_TEST_SOURCE"]).resolve()
        env["PYTHONPATH"] = str(source)
        address = ["--host", "127.0.0.1", "--port", str(self.port)] if address_flags and command == 'serve' else []
        self.process = subprocess.Popen(
            [os.environ["MOBILITY_TEST_PYTHON"], "-m", "mobility", command, *address, *flags],
            cwd=directory, env=env, stdout=self.stdout, stderr=self.stderr)

    def request(self, path, method='GET', body=None, headers=None, raw_body=None):
        payload = raw_body if raw_body is not None else json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=payload, method=method,
                                         headers={'Content-Type': 'application/json', **(headers or {})})
        try:
            response = urllib.request.urlopen(request, timeout=1)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            return response.status, response.headers.get("Content-Type", ""), json.loads(response.read())

    def wait_ready(self):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                return False
            try:
                if self.request("/health/ready")[0] == 200:
                    return True
            except (OSError, ValueError):
                pass
            time.sleep(0.02)  # Process/port readiness only; never a domain-clock fixture.
        return False

    def owner_headers(self, role, identifier, pin):
        if PHASE < 6:
            return {}
        status, _, token = self.request('/auth/token', 'POST', {'role': role, 'subject_id': identifier, 'pin': pin})
        assert status == 200, 'Owner fixture must authenticate through the public token endpoint'
        return {'Authorization': 'Bearer ' + token['access_token']}

    def output(self, stream):
        stream.flush()
        stream.seek(0)
        return stream.read()

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.stdout.close()
        self.stderr.close()


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def services(tmp_path):
    started = []

    def start(**kwargs):
        service = Service(tmp_path, **kwargs)
        started.append(service)
        return service

    yield start
    for service in reversed(started):
        service.close()
