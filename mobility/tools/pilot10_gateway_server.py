"""Explicit production gateway entrypoint; never invoked by free tests."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import signal
import threading

from pilot10_api_relay import api_relay
from pilot10_memory_proxy import memory_proxy
from pilot10_gateway import Gate, inference_handler, local_server, unix_control_server
from pilot10_upstream import openrouter_forward


def serve(directory, target, memory_proxy_port=None, task_ids=None, task_seconds=5400, task_usd='5.00', profile='glm-4.6-novita'):
    directory = Path(directory)
    forward = openrouter_forward(os.environ['OPENROUTER_API_KEY'])
    inference = os.environ['PILOT_INFERENCE_CREDENTIAL']
    control = os.environ['PILOT_CONTROL_CREDENTIAL']
    if not inference or not control or inference == control:
        raise ValueError('Separate gateway credentials required')
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    gate = Gate(journal=directory / 'gateway.jsonl', task_ids=task_ids, seconds=task_seconds, cap=task_usd, profile=profile)
    try:
        with ExitStack() as stack:
            stack.enter_context(local_server(inference_handler(gate, inference, forward), hostname='0.0.0.0', port=8080))
            stack.enter_context(unix_control_server(gate, control, directory / 'control.sock'))
            stack.enter_context(api_relay(directory / 'opencode.sock', target))
            if memory_proxy_port:
                stack.enter_context(memory_proxy(port=memory_proxy_port, journal=directory / 'memory-proxy.jsonl'))
            print('gateway-ready', flush=True)
            stop.wait()
    finally:
        gate.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory')
    parser.add_argument('--opencode-target', required=True)
    parser.add_argument('--paid-approved', action='store_true')
    parser.add_argument('--memory-proxy-port', type=int)
    parser.add_argument('--task-ids')
    parser.add_argument('--task-seconds', type=int, default=5400)
    parser.add_argument('--task-usd', default='5.00')
    parser.add_argument('--model-profile', default='glm-4.6-novita')
    args = parser.parse_args()
    if not args.paid_approved:
        parser.error('Separate operator paid-launch approval is required')
    serve(args.directory, args.opencode_target, args.memory_proxy_port,
          args.task_ids.split(',') if args.task_ids else None, args.task_seconds, args.task_usd, args.model_profile)
