"""Host-owned per-request gate. No CLI or implicit paid launch.

The inference listener never exposes task-control methods. The orchestrator calls
begin/end directly or through a separate host-loopback control listener. Agent
processes receive only the inference credential, never the upstream API key.
"""
from contextlib import contextmanager
from decimal import Decimal
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socketserver
import threading
import time
import uuid

from pilot10_metrics import RequestBudget, call_usage, task_context

# Pinned model profiles. GLM-4.6/Novita is the original protocol (default); DeepSeek V4.1 Flash on
# CoreWeave fp8 with reasoning effort low was added 2026-11-21 (user), same 204.8k context for comparability.
PROFILES = {
    'glm-4.6-novita': {'model': 'z-ai/glm-4.6', 'provider_name': 'novita', 'reasoning': {'enabled': True},
                       'pin': {'order': ['novita'], 'quantizations': ['bf16'], 'allow_fallbacks': False},
                       'context': 204800, 'output': 131072, 'input_per_m': '0.55', 'cached_per_m': '0.11', 'output_per_m': '2.20'},
    'deepseek-v4.1-flash-coreweave': {'model': 'deepseek/deepseek-v4.1-flash', 'provider_name': 'coreweave', 'reasoning': {'effort': 'low'},
                       'pin': {'order': ['coreweave'], 'quantizations': ['fp8'], 'allow_fallbacks': False},
                       'context': 204800, 'output': 131072, 'input_per_m': '0.13', 'cached_per_m': '0.002', 'output_per_m': '0.65'},
    # 2026-11-22 (user): same model on DeepInfra's standard fp8 endpoint (CoreWeave 429/502 this morning).
    'deepseek-v4.1-flash-deepinfra': {'model': 'deepseek/deepseek-v4.1-flash', 'provider_name': 'deepinfra', 'reasoning': {'effort': 'low'},
                       'pin': {'order': ['deepinfra/fp8'], 'quantizations': ['fp8'], 'allow_fallbacks': False},
                       'context': 204800, 'output': 131072, 'input_per_m': '0.14', 'cached_per_m': '0.0042', 'output_per_m': '0.42'},
}
DEFAULT_PROFILE = 'glm-4.6-novita'
PIN = PROFILES[DEFAULT_PROFILE]['pin']


class GateError(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message


class Gate:
    def __init__(self, *, journal, task_ids=None, clock=time.monotonic, wall_clock=time.time,
                 seconds=5400, cap='5.00', input_price=None, output_price=None, profile=DEFAULT_PROFILE):
        self.profile = PROFILES[profile]
        input_price = input_price or self.profile['input_per_m']
        output_price = output_price or self.profile['output_per_m']
        self.clock, self.wall_clock = clock, wall_clock
        self.task_ids = task_ids or [f'R{n:02}' for n in range(1, 11)]
        self.seconds, self.cap = seconds, cap
        self.input_price, self.output_price = input_price, output_price
        self.active = None
        self.finished = []
        self.calls = []
        self.inflight = None
        self.fatal = None
        self.denial = None
        self.lock = threading.RLock()
        # Refuse reuse after a crash. Never resume a paid attempt automatically.
        self.journal = Path(journal).open('x', encoding='utf-8')
        self.record('gate_created', {'tasks': self.task_ids, 'task_seconds': seconds, 'task_cap_usd': cap})

    def record(self, kind, values):
        self.journal.write(json.dumps({'type': kind, 'at': self.wall_clock(), **values}, sort_keys=True) + '\n')
        self.journal.flush()
        os.fsync(self.journal.fileno())

    def begin(self, task_id):
        with self.lock:
            if self.fatal or self.active or self.inflight or len(self.finished) >= len(self.task_ids):
                raise GateError(409, 'Task boundary is not safe')
            if task_id != self.task_ids[len(self.finished)]:
                raise GateError(409, 'Task order changed')
            self.active = {'task_id': task_id, 'budget': RequestBudget(self.cap),
                           'deadline': self.clock() + self.seconds, 'started': self.wall_clock()}
            self.denial = None
            self.record('task_started', {'task_id': task_id})
            return self.status()

    def status(self):
        with self.lock:
            current = self.active
            rows = [row for row in self.calls if current and row['task_id'] == current['task_id']]
            return {'task_id': current['task_id'] if current else None, 'inflight': bool(self.inflight),
                    'fatal': self.fatal, 'denial': self.denial,
                    'spent_usd': str(current['budget'].spent) if current else None,
                    'reserved_usd': str(sum(current['budget'].reserved.values(), Decimal(0))) if current else None,
                    'context': task_context(rows), 'finished_tasks': len(self.finished)}

    def end(self, task_id):
        with self.lock:
            if self.fatal or self.inflight or not self.active or self.active['task_id'] != task_id:
                raise GateError(409, 'Task cannot close with unsettled work')
            result = self.status()
            result['wall_seconds'] = self.wall_clock() - self.active['started']
            self.record('task_ended', result)
            self.finished.append(result)
            self.active = None
            return result

    def admit(self, body):
        with self.lock:
            if self.fatal:
                raise GateError(503, 'Metering integrity failure')
            if not self.active:
                raise GateError(409, 'No active task')
            if self.inflight:
                raise GateError(409, 'Concurrent inference is not permitted')
            if self.clock() >= self.active['deadline']:
                self.denial = 'time_limit'
                raise GateError(402, 'Task time limit reached')
            if body.get('model') != self.profile['model'] or body.get('provider') != self.profile['pin']:
                raise GateError(422, 'Model or routing differs from pinned protocol')
            reasoning = body.get('reasoning') if isinstance(body.get('reasoning'), dict) else {}
            if any(reasoning.get(k) != v for k, v in self.profile['reasoning'].items()):
                raise GateError(422, 'Pinned reasoning mode is required')
            if body.get('usage', {}).get('include') is not True:
                raise GateError(422, 'Provider billed usage must be requested')
            maximum = body.get('max_completion_tokens', body.get('max_tokens', 131072))
            if type(maximum) is not int or not 1 <= maximum <= self.profile['output']:
                raise GateError(422, 'Unverified output-token limit')
            if 'max_completion_tokens' in body and 'max_tokens' in body and body['max_tokens'] != maximum:
                raise GateError(422, 'Conflicting output-token limits')
            call_id = uuid.uuid4().hex
            budget = self.active['budget']
            if not budget.reserve(call_id, self.profile['context'], maximum, self.input_price, self.output_price):
                self.denial = 'cost_limit'
                raise GateError(402, 'Remaining task budget cannot cover request maximum')
            self.inflight = {'call_id': call_id, 'task_id': self.active['task_id'], 'started_at': self.wall_clock(),
                             'reserved_usd': str(budget.reserved[call_id]), 'max_completion_tokens': maximum}
            # Durable reservation must succeed before forwarding any request.
            try:
                self.record('request_reserved', self.inflight)
            except BaseException:
                self.fatal = 'reservation_journal_failed'
                raise
            return dict(self.inflight)

    def settle(self, call, usage, provider=None):
        with self.lock:
            try:
                if self.inflight != call or self.active['task_id'] != call['task_id']:
                    raise ValueError('Task/call identity mismatch')
                if provider is not None and provider.casefold() != self.profile['provider_name']:
                    raise ValueError('Upstream provider mismatch')
                row = call_usage(call['call_id'], call['task_id'], usage, capacity=self.profile['context'], phase='unclassified')
                if row['context_input_tokens'] > self.profile['context'] or row['completion_tokens'] > call['max_completion_tokens']:
                    raise ValueError('Provider token limit exceeded')
                if not self.active['budget'].settle(call['call_id'], usage.get('cost')):
                    raise ValueError('Billed usage missing')
                row.update(started_at=call['started_at'], ended_at=self.wall_clock(), provider=provider)
                self.record('request_settled', row)
                self.calls.append(row)
                self.inflight = None
            except BaseException:
                self.fail('usage_integrity_failure')
                raise GateError(503, 'Metering integrity failure') from None

    def fail(self, reason, **details):
        # details: error type / phase / byte counts / timings only - never content or credentials.
        with self.lock:
            self.fatal = reason
            self.record('gate_failed', {'reason': reason, **details})

    def close(self):
        self.journal.close()


def inference_handler(gate, credential, forward):
    """forward(body, timeout) -> context manager yielding an HTTP-like response.

    Response headers/status/readline/read are the stdlib HTTPResponse interface.
    Injection allows all tests to use loopback fake upstreams, not paid providers.
    """
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # No raw request paths/credentials/prompts in access logs.

        def error(self, status, message):
            encoded = json.dumps({'error': {'message': message, 'type': 'pilot_gate'}}).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_POST(self):
            if self.path not in ('/v1/chat/completions', '/api/v1/chat/completions'):
                return self.error(404, 'Not found')
            if not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + credential):
                return self.error(401, 'Inference credential required')
            call, sent_headers = None, False
            # Where a failure happens, for diagnosis (no content): which side, bytes, silence.
            diag = {'phase': 'admit', 'upstream_lines': 0, 'client_bytes': 0, 'last_upstream_at': None,
                    'started_at': time.time(), 'saw_finish': False, 'saw_usage': False, 'saw_done': False}
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 32 * 1024 * 1024 or self.headers.get('Content-Encoding', 'identity') not in ('identity', 'none'):
                    raise GateError(422, 'Unsupported request encoding or size')
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise GateError(422, 'Request must be an object')
                call = gate.admit(body)
                timeout = max(0.001, gate.active['deadline'] - gate.clock())
                diag['phase'] = 'upstream_connect'
                with forward(body, timeout) as response:
                    diag['phase'] = 'upstream_status'
                    diag['upstream_status'] = response.status
                    if response.status != 200:
                        raise GateError(503, 'Upstream request failed')
                    streamed = 'text/event-stream' in response.headers.get('Content-Type', '')
                    if not streamed:
                        content = response.read()
                        data = json.loads(content)
                        gate.settle(call, data.get('usage', {}), data.get('provider'))
                        self.send_response(200)
                        self.send_header('Content-Type', 'application/json')
                        self.send_header('Content-Length', str(len(content)))
                        self.end_headers()
                        sent_headers = True
                        self.wfile.write(content)
                        return
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/event-stream')
                    self.send_header('Connection', 'close')
                    self.end_headers()
                    sent_headers = True
                    usage, provider, done = None, None, False
                    diag['phase'] = 'upstream_read'
                    for line in response:
                        diag['upstream_lines'] += 1
                        diag['last_upstream_at'] = time.time()
                        if gate.clock() >= gate.active['deadline']:
                            raise GateError(503, 'Task deadline interrupted request')
                        if line.strip() == b'data: [DONE]':
                            done = True
                            break
                        if line.startswith(b'data: '):
                            data = json.loads(line[6:])
                            if data.get('error'):
                                err = data['error'] if isinstance(data['error'], dict) else {}
                                diag['upstream_error_code'] = err.get('code')
                                raise GateError(503, 'Upstream streaming error')
                            if data.get('usage'):
                                usage = data['usage']
                                diag['saw_usage'] = True
                            if any(c.get('finish_reason') for c in data.get('choices') or [] if isinstance(c, dict)):
                                diag['saw_finish'] = True
                                diag['finish_reason'] = next(c.get('finish_reason') for c in data['choices'] if isinstance(c, dict) and c.get('finish_reason'))
                            provider = data.get('provider', provider)
                        diag['phase'] = 'client_write'
                        self.wfile.write(line)
                        self.wfile.flush()
                        diag['client_bytes'] += len(line)
                        diag['phase'] = 'upstream_read'
                    diag['saw_done'] = done
                    diag['phase'] = 'stream_end'
                    if not done or usage is None:
                        raise GateError(503, 'Incomplete upstream usage stream')
                    diag['phase'] = 'settle'
                    # Do not emit terminal DONE until durable usage settlement.
                    gate.settle(call, usage, provider)
                    self.wfile.write(b'data: [DONE]\n\n')
                    self.wfile.flush()
            except (GateError, ValueError, OSError, TypeError, AttributeError) as error:
                if call and gate.inflight:
                    now = time.time()
                    gate.fail('request_or_stream_failed', error_type=type(error).__name__,
                              error_message=error.message if isinstance(error, GateError) else None,
                              phase=diag['phase'], upstream_status=diag.get('upstream_status'),
                              upstream_lines=diag['upstream_lines'], client_bytes=diag['client_bytes'],
                              seconds_since_last_upstream_line=round(now - diag['last_upstream_at'], 1) if diag['last_upstream_at'] else None,
                              request_seconds=round(now - diag['started_at'], 1), saw_finish=diag['saw_finish'],
                              finish_reason=diag.get('finish_reason'), saw_usage=diag['saw_usage'], saw_done=diag['saw_done'],
                              upstream_error_code=diag.get('upstream_error_code'))
                if not sent_headers:
                    # Preserve pre-request cap denial as ordinary incompletion.
                    self.error(503 if call else error.code if isinstance(error, GateError) else 422,
                               'Request failed' if call else error.message if isinstance(error, GateError) else 'Invalid request')
            finally:
                self.close_connection = True
    return Handler


def control_handler(gate, credential):
    """Bind ONLY on host loopback, never the inference listener/container network."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            status, result = 200, None
            try:
                if not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + credential):
                    raise GateError(401, 'Control credential required')
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 <= length <= 4096:
                    raise GateError(422, 'Invalid control body')
                body = json.loads(self.rfile.read(length) or b'{}')
                if self.path == '/task/begin':
                    result = gate.begin(body['task_id'])
                elif self.path == '/task/end':
                    result = gate.end(body['task_id'])
                elif self.path == '/status':
                    result = gate.status()
                else:
                    raise GateError(404, 'Not found')
            except (GateError, ValueError, KeyError, TypeError) as error:
                status = error.code if isinstance(error, GateError) else 422
                result = {'error': 'Pilot task-control request rejected'}
            encoded = json.dumps(result).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
    return Handler


@contextmanager
def local_server(handler, *, hostname='127.0.0.1', port=0):
    server = ThreadingHTTPServer((hostname, port), handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f'http://{hostname}:{server.server_port}'
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


@contextmanager
def unix_control_server(gate, credential, path):
    """Private control socket shared with the host controller, not the agent.

    Unlike a bridge-to-host TCP listener, inference can stay on the Docker peer
    network. Never bind-mount this socket/directory into the coding container.
    """
    class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

    path = Path(path)
    if path.exists() or path.is_symlink():
        raise ValueError('Control socket exists; refusing reuse')
    server = Server(str(path), control_handler(gate, credential))
    os.chmod(path, 0o600)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield str(path)
    finally:
        server.shutdown()
        server.server_close()
        worker.join()
