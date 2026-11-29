"""Standalone local-only fake upstream + real gateway for OpenCode E2E tests.

No live upstream constructor or API key access exists in this fixture.
"""
from contextlib import contextmanager, nullcontext
import argparse
import io
import http.client
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import signal
import sys
import threading
import re

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pilot10_gateway import Gate, inference_handler, control_handler, local_server, unix_control_server
from pilot10_api_relay import api_relay
from pilot10_memory_proxy import memory_proxy
from pilot10_upstream import _transport


def main(directory, inference_host='127.0.0.1', inference_port=0, control_socket=None, opencode_target=None, real_tasks=False, memory_proxy_port=None, task_ids=None, task_seconds=5400, task_usd='5.00', memory_proxy_delay=0, profile='glm-4.6-novita'):
    directory = Path(directory)
    gate = Gate(journal=directory / 'gateway.jsonl', task_ids=task_ids, seconds=task_seconds, cap=task_usd, profile=profile)
    calls = 0

    @contextmanager
    def fake(body, timeout):
        nonlocal calls
        calls += 1
        messages = body.get('messages', [])
        marker_ids = sorted({f'FAKE_TASK_{n:02}' for n in range(1, 11)
                             if f'FAKE_TASK_{n:02}' in json.dumps(messages)})
        public_ids = sorted(set(re.findall(r'Implement (R\d\d) in the existing workspace', json.dumps(messages))))
        # first10-small step prompts carry no id: count the user turns that are step prompts.
        steps = sum(item.get('role') == 'user' and 'Next feature for the mobility backend' in json.dumps(item)
                    for item in messages)
        if steps and not public_ids:
            public_ids = [f'S{n:02}' for n in range(1, steps + 1)]
        current = public_ids[-1] if public_ids else None
        # Handoff arms: one step per session, so the gate's active window names the step (S03 / S03-handoff).
        window = gate.active['task_id'] if gate.active else None
        if window and window.startswith('S'):
            current = window.split('-')[0]
        handoff_turn = bool(window and window.endswith('-handoff'))
        previous_handoff = f'FAKE_HANDOFF_S{int(current[1:]) - 1:02}' if current and current.startswith('S') and int(current[1:]) > 1 else None
        with (directory / 'fake-upstream.jsonl').open('a') as stream:
            stream.write(json.dumps({'call': calls, 'model': body.get('model'), 'provider': body.get('provider'),
                                     'reasoning': body.get('reasoning'), 'max_tokens': body.get('max_tokens', body.get('max_completion_tokens')),
                                     'window': window, 'handoff_turn': handoff_turn,
                                     'previous_handoff_in_prompt': bool(previous_handoff and previous_handoff in json.dumps(messages)), 'user_messages': sum(item.get('role') == 'user' for item in messages),
                                     'markers': marker_ids, 'public_tasks': public_ids, 'current_task': current,
                                     'hidden_feedback': 'feedback_to_agent' in json.dumps(messages) or 'acceptance/test_r' in json.dumps(messages)}) + '\n')
        usage = {'prompt_tokens': 1000 + 500 * len(marker_ids), 'completion_tokens': 20, 'cost': 0.001,
                 'prompt_tokens_details': {'cached_tokens': 1000},
                 'completion_tokens_details': {'reasoning_tokens': 5}}
        chunks = [{'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': 'done'}, 'finish_reason': None}]},
                  {'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]}, {'choices': [], 'usage': usage}]
        if handoff_turn and messages[-1].get('role') == 'user':
            chunks = [{'choices': [{'index': 0, 'delta': {'role': 'assistant', 'content': f'FAKE_HANDOFF_{current}: state of the work.'}, 'finish_reason': None}]},
                      {'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}]}, {'choices': [], 'usage': usage}]
        elif real_tasks and current and messages[-1].get('role') == 'user':
            n = int(current[1:])
            command = (f"test $(wc -l < .pilot-free-progress) -eq {n-1} && " if n > 1 else '') + f"printf '{current}\\n' >> .pilot-free-progress"
            chunks = [{'choices': [{'index': 0, 'delta': {'role': 'assistant', 'tool_calls': [{
                'index': 0, 'id': f'free-{calls}', 'type': 'function', 'function': {'name': 'shell',
                'arguments': json.dumps({'command': command, 'description': 'Free-test source carryover marker'})}}]}, 'finish_reason': None}]},
                {'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'tool_calls'}]}, {'choices': [], 'usage': usage}]
        content = ''.join('data: ' + json.dumps({'id': f'fake-{calls}', 'object': 'chat.completion.chunk', 'created': 1,
                            'model': gate.profile['model'], 'provider': gate.profile['provider_name'].title(), **chunk}) + '\n\n' for chunk in chunks)
        response = io.BytesIO((content + 'data: [DONE]\n\n').encode())
        response.status = 200
        response.headers = {'Content-Type': 'text/event-stream'}
        yield response

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    class WireUpstream(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            assert self.path == '/api/v1/chat/completions'
            assert self.headers.get('Authorization') == 'Bearer unused-wire-fixture'
            payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            with fake(payload, 30) as response:
                content = response.read()
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)
    try:
        with local_server(WireUpstream) as upstream, local_server(inference_handler(gate, 'fixture-inference',
                _transport('unused-wire-fixture', '127.0.0.1', int(upstream.rsplit(':', 1)[1]), http.client.HTTPConnection)),
                hostname=inference_host, port=inference_port) as inference:
            control_listener = unix_control_server(gate, 'fixture-control', control_socket) if control_socket else local_server(control_handler(gate, 'fixture-control'))
            with control_listener as control:
                relay = api_relay(directory / 'opencode.sock', opencode_target) if opencode_target else nullcontext(None)
                proxy = memory_proxy(port=memory_proxy_port, journal=directory / 'memory-proxy.jsonl', delay_seconds=memory_proxy_delay) if memory_proxy_port else nullcontext(None)
                with relay as api, proxy:
                    print(json.dumps({'inference': inference + '/api/v1', 'control': control, 'api_socket': api}), flush=True)
                    stop.wait()
    finally:
        gate.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory')
    parser.add_argument('inference_host', nargs='?', default='127.0.0.1')
    parser.add_argument('--inference-port', type=int, default=0)
    parser.add_argument('--control-socket')
    parser.add_argument('--opencode-target')
    parser.add_argument('--real-tasks', action='store_true')
    parser.add_argument('--memory-proxy-port', type=int)
    parser.add_argument('--task-ids')
    parser.add_argument('--task-seconds', type=int, default=5400)
    parser.add_argument('--task-usd', default='5.00')
    parser.add_argument('--memory-proxy-delay', type=float, default=0)
    parser.add_argument('--model-profile', default='glm-4.6-novita')
    args = parser.parse_args()
    main(args.directory, args.inference_host, args.inference_port, args.control_socket, args.opencode_target, args.real_tasks,
         args.memory_proxy_port, args.task_ids.split(',') if args.task_ids else None,
         args.task_seconds, args.task_usd, args.memory_proxy_delay, args.model_profile)
