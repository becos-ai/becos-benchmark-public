"""Real loopback HTTP transport, fake upstream only; no external model calls."""
from contextlib import contextmanager
import io
import http.client
import json
from pathlib import Path
import sys
import socket
import tempfile
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pilot10_gateway import Gate, GateError, PIN, inference_handler, control_handler, local_server, unix_control_server


def request(base, path, body, key='inference-only'):
    try:
        response = urllib.request.urlopen(urllib.request.Request(base + path, data=json.dumps(body).encode(),
            headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'}), timeout=5)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status, response.read()


def body():
    return {'model': 'z-ai/glm-4.6', 'provider': PIN, 'reasoning': {'enabled': True},
            'usage': {'include': True}, 'messages': [{'role': 'user', 'content': 'private-prompt-marker'}],
            'stream': True, 'max_tokens': 1000}


class FakeUpstream:
    def __init__(self, usage=None, incomplete=False):
        self.calls = []
        self.usage = usage or {'prompt_tokens': 3000, 'completion_tokens': 20, 'cost': 0.001,
                              'prompt_tokens_details': {'cached_tokens': 2000}}
        self.incomplete = incomplete

    @contextmanager
    def forward(self, payload, timeout):
        self.calls.append(payload)
        chunks = [{'provider': 'Novita', 'choices': [{'delta': {'content': 'private-response-marker'}}]},
                  {'choices': [], 'usage': self.usage}]
        stream = ''.join('data: ' + json.dumps(chunk) + '\n\n' for chunk in chunks)
        if not self.incomplete:
            stream += 'data: [DONE]\n\n'
        response = io.BytesIO(stream.encode())
        response.status = 200
        response.headers = {'Content-Type': 'text/event-stream'}
        yield response


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.path = Path(self.temporary.name) / 'journal.jsonl'
        self.now = 0
        self.gate = Gate(journal=self.path, task_ids=['R01', 'R02'], clock=lambda: self.now)

    def tearDown(self):
        self.gate.close()
        self.temporary.cleanup()

    def test_stream_is_metered_and_terminal_waits_for_settlement(self):
        fake = FakeUpstream()
        self.gate.begin('R01')
        with local_server(inference_handler(self.gate, 'inference-only', fake.forward)) as url:
            code, output = request(url, '/api/v1/chat/completions', body())
        self.assertEqual(code, 200)
        self.assertIn(b'[DONE]', output)
        self.assertFalse(self.gate.inflight)
        self.assertEqual(self.gate.status()['spent_usd'], '0.001')
        self.assertEqual(self.gate.status()['context']['peak'], 3000)
        self.assertEqual(self.gate.calls[0]['cached_tokens_subset'], 2000)
        self.gate.end('R01')
        self.gate.begin('R02')
        self.assertEqual(self.gate.status()['spent_usd'], '0')
        text = self.path.read_text()
        self.assertNotIn('private-prompt-marker', text)
        self.assertNotIn('private-response-marker', text)
        self.assertNotIn('inference-only', text)

    def test_stream_failure_journal_has_diagnostics_but_no_content(self):
        fake = FakeUpstream(incomplete=True)
        self.gate.begin('R01')
        with local_server(inference_handler(self.gate, 'inference-only', fake.forward)) as url:
            request(url, '/api/v1/chat/completions', body())
        failed = [json.loads(l) for l in self.path.read_text().splitlines() if '"gate_failed"' in l]
        self.assertEqual(len(failed), 1)
        row = failed[0]
        self.assertEqual((row['reason'], row['phase'], row['error_type']), ('request_or_stream_failed', 'stream_end', 'GateError'))
        self.assertEqual(row['error_message'], 'Incomplete upstream usage stream')
        self.assertTrue(row['saw_usage'])
        self.assertFalse(row['saw_done'])
        self.assertGreater(row['upstream_lines'], 0)
        text = self.path.read_text()
        self.assertNotIn('private-prompt-marker', text)
        self.assertNotIn('private-response-marker', text)

    def test_dollar_cap_rejects_before_upstream_call(self):
        fake = FakeUpstream()
        self.gate.begin('R01')
        self.gate.active['budget'].spent = self.gate.active['budget'].cap
        with local_server(inference_handler(self.gate, 'inference-only', fake.forward)) as url:
            code, _ = request(url, '/v1/chat/completions', body())
        self.assertEqual(code, 402)
        self.assertEqual(fake.calls, [])
        self.assertEqual(self.gate.status()['denial'], 'cost_limit')
        self.assertIsNone(self.gate.status()['fatal'])
        self.gate.end('R01')
        self.gate.begin('R02')

    def test_time_cap_rejects_before_upstream_call(self):
        fake = FakeUpstream()
        self.gate.begin('R01')
        self.now = 5400
        with local_server(inference_handler(self.gate, 'inference-only', fake.forward)) as url:
            code, _ = request(url, '/v1/chat/completions', body())
        self.assertEqual(code, 402)
        self.assertFalse(fake.calls)
        self.assertEqual(self.gate.status()['denial'], 'time_limit')

    def test_missing_billing_and_incomplete_stream_stop_and_retain_reservation(self):
        fake = FakeUpstream(usage={'prompt_tokens': 1, 'completion_tokens': 1})
        self.gate.begin('R01')
        with local_server(inference_handler(self.gate, 'inference-only', fake.forward)) as url:
            _, output = request(url, '/v1/chat/completions', body())
        self.assertNotIn(b'[DONE]', output)
        self.assertTrue(self.gate.status()['fatal'])
        self.assertTrue(self.gate.active['budget'].reserved)
        with self.assertRaises(GateError):
            self.gate.end('R01')
        with self.assertRaises(GateError):
            self.gate.begin('R02')

    def test_inference_credentials_cannot_control_task_boundaries(self):
        fake = FakeUpstream()
        with local_server(inference_handler(self.gate, 'inference-only', fake.forward)) as url:
            self.assertEqual(request(url, '/task/begin', {'task_id': 'R01'})[0], 404)
            self.assertEqual(request(url, '/v1/chat/completions', body())[0], 409)
        with local_server(control_handler(self.gate, 'host-control-only')) as url:
            self.assertEqual(request(url, '/task/begin', {'task_id': 'R01'})[0], 401)
            self.assertEqual(request(url, '/task/begin', {'task_id': 'R01'}, key='host-control-only')[0], 200)

    def test_routing_and_thinking_mismatch_never_reach_upstream(self):
        fake = FakeUpstream()
        self.gate.begin('R01')
        with local_server(inference_handler(self.gate, 'inference-only', fake.forward)) as url:
            for change in ({'provider': {'allow_fallbacks': True}}, {'model': 'other'}, {'reasoning': {}}, {'max_tokens': 131073}):
                self.assertEqual(request(url, '/v1/chat/completions', {**body(), **change})[0], 422)
        self.assertFalse(fake.calls)

    def test_task_order_inflight_and_journal_reuse_are_fail_closed(self):
        with self.assertRaises(GateError):
            self.gate.begin('R02')
        self.gate.begin('R01')
        self.gate.admit(body())
        with self.assertRaises(GateError):
            self.gate.end('R01')
        with self.assertRaises(GateError):
            self.gate.admit(body())
        with self.assertRaises(FileExistsError):
            Gate(journal=self.path)

    def test_private_unix_control_socket_enforces_credentials_and_refuses_reuse(self):
        path = Path(self.temporary.name) / 'control.sock'

        def control(key):
            connection = http.client.HTTPConnection('localhost', timeout=3)
            stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            stream.settimeout(3)
            stream.connect(str(path))
            connection.sock = stream
            try:
                connection.request('POST', '/task/begin', json.dumps({'task_id': 'R01'}),
                                   {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
                response = connection.getresponse()
                return response.status, json.loads(response.read())
            finally:
                connection.close()

        with unix_control_server(self.gate, 'host-control-only', path):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(control('inference-only')[0], 401)
            code, result = control('host-control-only')
            self.assertEqual(code, 200)
            self.assertEqual(result['task_id'], 'R01')
        with self.assertRaises(ValueError):
            with unix_control_server(self.gate, 'host-control-only', path):
                pass


if __name__ == '__main__':
    unittest.main()
