"""Arm-1 orchestration. Default is a free local-wire test, never paid inference.

All containers, volumes, archives and diagnostics are retained. Paid mode requires
separate operator approval; this program does not constitute that approval.
"""
import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tarfile
import time

from pilot10_prepare import verify
from pilot10_workspace import copy_source, docker, grade, prompt

TOOLS = Path(__file__).resolve().parent
SEED_LAYOUT = TOOLS.parent / 'pilots/first10/runtime/2026-11-19-v1/seed-layout.json'
MEMORY_URL = 'https://dev.becos.ai'
# Same split as exercises/r01/phaseb_env.sh: gateway at the host root, becos MCP under /mcp/.
MEMORY_MCP_URL = 'https://dev.becos.ai/mcp/'
MEMORY_ORIGIN = 'https://github.invalid/becos-bench/mobility-first10.git'
SMALL_MEMORY_ORIGIN = 'https://github.invalid/becos-bench/mobility-first10-small.git'
BACKEND_CONTAINERS = ['vonic-dev-gateway-1', 'vonic-dev-vonic-agent-1', 'vonic-dev-becos-memory-shadow-1',
                      'vonic-dev-vonic-ingest-api-1', 'vonic-dev-vonic-ingest-worker-1', 'vonic-dev-becos-connector-1']


def token_tenant(token):
    try:
        payload = token.split('.')[1]
        return json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4))).get('org_id')
    except Exception:
        return None


def bundle_identity(bundle):
    """Pinned plugin bundle: VERSIONS plus digests of the plugin entry and capture gate."""
    bundle = Path(bundle)
    files = ['VERSIONS', 'plugin/package.json', 'plugin/dist/plugin.js', 'scripts/capture_gate.py', 'python/bin/python3']
    for name in files:
        if not (bundle / name).is_file():
            raise ValueError('Incomplete becos bundle: ' + name)
    patch = bundle / 'BENCHMARK_PATCH.md'
    return {'path': str(bundle), 'versions': (bundle / 'VERSIONS').read_text(),
            'benchmark_patch': patch.read_text() if patch.is_file() else None,
            'sha256': {name: hashlib.sha256((bundle / name).read_bytes()).hexdigest() for name in files}}


def backend_identity():
    images = {}
    for container in BACKEND_CONTAINERS:
        images[container] = json.loads(docker('inspect', container).stdout)[0]['Image']
    return {'url': MEMORY_URL, 'images': images}


def verify_seed(actual, seed, image, layout_path=SEED_LAYOUT):
    """Exact sealed source plus exact image-bound editable-install artifacts.

    Nothing is ignored by suffix/glob. This runs before configuration or agent startup.
    """
    layout = json.loads(Path(layout_path).read_text())
    if (layout['image_id'] != image or
            hashlib.sha256(Path(seed).read_bytes()).hexdigest() != layout['seed_archive_sha256']):
        raise ValueError('Runtime seed/image binding differs from recorded layout')
    def contents(path, exclude_git=False):
        with tarfile.open(path) as bundle:
            rows = [(m.name.removeprefix('./'), hashlib.sha256(bundle.extractfile(m).read()).hexdigest())
                    for m in bundle if m.isfile() and not (exclude_git and m.name.removeprefix('./').startswith('.git/'))]
        if len(dict(rows)) != len(rows):
            raise ValueError('Duplicate runtime seed archive member')
        return dict(rows)
    expected = contents(seed)
    generated = layout['generated_files']
    if set(expected) & set(generated):
        raise ValueError('Runtime metadata overlaps sealed seed')
    if contents(actual, True) != {**expected, **generated}:
        raise ValueError('Runtime seed differs from sealed G00 and exact recorded install artifacts')
    return {'seed_files': len(expected), 'generated_files': len(generated),
            'layout_sha256': hashlib.sha256(Path(layout_path).read_bytes()).hexdigest()}


# Handoff arms (user, 2026-11-21). Adapted from Phase C's HANDOFF_PROMPT: the step has finished, so the
# handoff describes the state of the work only, never the next task. Limits as in Phase C.
HANDOFF_PROMPT = (
    "This session is ending. Write a handoff for a fresh agent that will continue work on this codebase in the "
    "same working tree: current state of the code, what was built and verified, decisions and their reasoning, "
    "conventions and constraints, known problems or failing checks, and failed approaches. Do not guess or plan "
    "the next task. Do not call any tools and do not change any files: write the handoff from what you already "
    "know, as your whole reply. Make it dense and token-efficient, at most 1,500 tokens.")
HANDOFF_INTRO = "\n\nHandoff written at the end of the previous session:\n\n"
HANDOFF_MAX_CHARS = 8_000
HANDOFF_MAX_STEPS = 3
HANDOFF_SECONDS = 15 * 60
ARMS = ('arm-1', 'arm-2', 'arm-2b', 'arm-1h', 'arm-2c', 'arm-1s', 'arm-2s')


def release_networks(*names):
    env = {'PATH': os.environ['PATH'], 'HOME': os.environ['HOME']}
    result = {}
    for name in [n for n in names if n]:
        if subprocess.run(['docker', 'network', 'inspect', name], env=env, capture_output=True, timeout=30).returncode:
            result[name] = 'absent'
            continue
        attached = subprocess.run(['docker', 'network', 'inspect', name, '--format', '{{range .Containers}}{{.Name}} {{end}}'],
                                  env=env, capture_output=True, text=True, timeout=30).stdout.split()
        for container in attached:
            subprocess.run(['docker', 'network', 'disconnect', '-f', name, container], env=env, capture_output=True, timeout=30)
        removed = subprocess.run(['docker', 'network', 'rm', name], env=env, capture_output=True, timeout=30).returncode == 0
        result[name] = 'removed' if removed else 'remove_failed'
    return result


def launch(package, root, harness, image, *, paid=False, arm='arm-1', tenant=None, token_env=None, bundle=None,
           last_step=None, recall_timeout_seconds=None, model_profile='glm-4.6-novita'):
    from pilot10_gateway import PROFILES
    profile = PROFILES[model_profile]
    package, root, harness = Path(package).resolve(), Path(root).resolve(), Path(harness).resolve()
    manifest = verify(package)
    # first10-small: 21 steps from the manifest; first10: R01-R10.
    task_ids = [s['id'] for s in manifest['steps']] if manifest.get('format') == 'mobility-first10-small-v1' else [f'R{n:02}' for n in range(1, 11)]
    if last_step:
        # Run (and grade) only the first steps up to and including last_step; the session ends cleanly.
        if last_step not in task_ids or task_ids.index(last_step) < 9:
            raise ValueError('--last-step must name a step from the 10th onward')
        task_ids = task_ids[:task_ids.index(last_step) + 1]
    origin = SMALL_MEMORY_ORIGIN if task_ids[0].startswith('S') else MEMORY_ORIGIN
    # Per-task limits: first10 $5/90 min per task; first10-small $2.50/45 min per step (user, 2026-11-20).
    task_seconds, task_usd = (2700, '2.50') if task_ids[0].startswith('S') else (5400, '5.00')
    if root.exists():
        raise ValueError('Run directory exists; no automatic resume or overwrite')
    if paid and not os.environ.get('OPENROUTER_API_KEY'):
        raise ValueError('User must export OPENROUTER_API_KEY before paid launch')
    # arm-2b (user, 2026-11-20): arm-2 plus VONIC_CODECOLLAB_FORWARD_RECALL_VISIBILITY=0, so the plugin
    # does not tell becos what the model still sees and same-session facts are recalled every step.
    # arm-1h / arm-2c (user, 2026-11-21): a NEW session per step; after S01..S(n-1) a handoff turn in the
    # same session (HANDOFF_PROMPT, no tools, <=3 steps, <=15 min, cut at 8,000 chars) whose reply is appended
    # to the next step's prompt. arm-1h has no memory; arm-2c = arm-2b + handoff (same tenant across steps).
    # arm-1s / arm-2s (user, 2026-11-23): a NEW session per step with NO handoff turn; each session gets only
    # the task prompt. arm-1s has no memory; arm-2s = arm-2b memory settings (one tenant across steps).
    memory = arm in ('arm-2', 'arm-2b', 'arm-2c', 'arm-2s')
    handoff = arm in ('arm-1h', 'arm-2c')
    session_per_step = handoff or arm in ('arm-1s', 'arm-2s')
    if arm not in ARMS:
        raise ValueError('Unknown arm')
    if memory:
        if not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', tenant or ''):
            raise ValueError('arm-2 requires a fresh tenant id')
        if not re.fullmatch(r'[A-Z_][A-Z0-9_]*', token_env or '') or not os.environ.get(token_env):
            raise ValueError('arm-2 requires --token-env naming an exported memory token')
        if token_tenant(os.environ[token_env]) != tenant:
            raise ValueError('Memory token was not minted for the declared tenant')
        if paid and (Path(bundle) / 'TEST_ONLY_SLOW_RECALL.md').exists():
            raise ValueError('Test-only slow-recall bundle cannot be used for a paid run')
        bundle_record = bundle_identity(bundle)
        bundle = Path(bundle).resolve()
    image_info = json.loads(docker('image', 'inspect', image).stdout)[0]
    image = image_info['Id']
    root.mkdir(parents=True, mode=0o700)
    name = 'mobility-first10-' + ({'arm-2': 'arm2-', 'arm-2b': 'arm2b-', 'arm-1h': 'arm1h-', 'arm-2c': 'arm2c-',
                                   'arm-1s': 'arm1s-', 'arm-2s': 'arm2s-'}.get(arm, '')) + ('paid-' if paid else 'wire-free-') + secrets.token_hex(6)
    gateway, network, volume = name + '-gateway', name + '-network', name + '-code'
    credentials = {'password': secrets.token_urlsafe(32),
                   'inference': secrets.token_urlsafe(32) if paid else 'fixture-inference',
                   'control': secrets.token_urlsafe(32) if paid else 'fixture-control'}
    if memory:
        credentials['memoryToken'] = os.environ[token_env]
    memory_env = {'VONIC_GATEWAY_URL': MEMORY_URL, 'VONIC_BECOS_URL': MEMORY_MCP_URL,
                  'VONIC_CODECOLLAB_CLIENT_TAG': 'oc', 'VONIC_CODECOLLAB_RECALL_INJECT': '1',
                  'VONIC_CODECOLLAB_DEBUG': '1', 'VONIC_RECALL_LOGCHARS': '100000', 'VONIC_AUTHOR_NAME': 'bench',
                  'VONIC_PYTHON': '/opt/becos/python/bin/python3',
                  'HTTPS_PROXY': f'http://{name}-gateway:3128', 'https_proxy': f'http://{name}-gateway:3128',
                  'NO_PROXY': f'{name}-gateway,localhost,127.0.0.1', 'no_proxy': f'{name}-gateway,localhost,127.0.0.1'}
    if arm in ('arm-2b', 'arm-2c', 'arm-2s'):
        memory_env['VONIC_CODECOLLAB_FORWARD_RECALL_VISIBILITY'] = '0'
    if recall_timeout_seconds:
        # Benchmark-only (user, 2026-11-20): recall.py HTTP timeout; needs the patched recall60s bundle,
        # whose plugin waits up to 60 s for recall instead of the stock 20/24 s caps.
        if not memory or not (Path(bundle) / 'BENCHMARK_PATCH.md').is_file():
            raise ValueError('--recall-timeout-seconds requires a memory arm and the patched recall60s bundle')
        memory_env['VONIC_RECALL_TIMEOUT'] = str(recall_timeout_seconds)
    config = {'root': str(root), 'package': str(package), 'container': name, 'image': image}
    if memory:
        config['memory'] = {'env': memory_env, 'python': '/opt/becos/python/bin/python3',
                            'gate': '/opt/becos/scripts/capture_gate.py', 'plugin': '/opt/becos/plugin',
                            'gate_timeout_ms': 1200000}
    (root / 'workspace.json').write_text(json.dumps(config, indent=2))
    record = {'mode': 'paid' if paid else 'free-local-wire', 'image': image, 'container': name,
              'model_profile': model_profile, 'model': {k: profile[k] for k in ('model', 'pin', 'reasoning', 'context', 'output',
                                                                               'input_per_m', 'cached_per_m', 'output_per_m')},
              'gateway': gateway, 'network': network, 'volume': volume,
              'seed_commit': manifest['seed_commit'],
              'package_manifest_sha256': hashlib.sha256((package / 'manifest.json').read_bytes()).hexdigest(),
              'started_at': time.time(), 'status': 'starting', 'grades': [], 'arm': arm,
              'package_format': manifest.get('format', 'mobility-first10-preparation-v1'), 'task_ids': task_ids,
              **({'handoff': {'prompt': HANDOFF_PROMPT, 'intro': HANDOFF_INTRO, 'max_chars': HANDOFF_MAX_CHARS,
                              'max_steps': HANDOFF_MAX_STEPS, 'seconds': HANDOFF_SECONDS, 'session_per_step': True}} if handoff else {}),
              **({'session_per_step': True, 'handoff': None} if session_per_step and not handoff else {}),
              'limits': {'task_seconds': task_seconds, 'task_usd': task_usd}}
    if memory:
        record.update(tenant=tenant, token_env=token_env, bundle=bundle_record, memory_backend=backend_identity(),
                      memory_origin_remote=origin, memory_env=memory_env)
    try:
        docker('network', 'create', '--internal', network)
        code, state = root / 'gateway-code', root / 'gateway-state'
        code.mkdir()
        state.mkdir()
        for module in ['pilot10_gateway.py', 'pilot10_metrics.py', 'pilot10_api_relay.py', 'pilot10_upstream.py',
                       'pilot10_memory_proxy.py']:
            shutil.copyfile(TOOLS / module, code / module)
        free_delay = os.environ.get('PILOT_FREE_MEMORY_PROXY_DELAY')
        if free_delay and paid:
            raise ValueError('Memory proxy delay is a free-test fixture only')
        if paid:
            shutil.copyfile(TOOLS / 'pilot10_gateway_server.py', code / 'pilot10_gateway_server.py')
            server = ['python', '/gateway/pilot10_gateway_server.py', '/state', '--opencode-target', name, '--paid-approved']
        else:
            (code / 'tests').mkdir()
            shutil.copyfile(TOOLS / 'tests/pilot10_fake_gate_server.py', code / 'tests/pilot10_fake_gate_server.py')
            server = ['python', '/gateway/tests/pilot10_fake_gate_server.py', '/state', '0.0.0.0',
                      '--inference-port', '8080', '--control-socket', '/state/control.sock', '--opencode-target', name, '--real-tasks']
        # Handoff arms: each handoff turn gets its own metered gate window after its step (S01-handoff, ...).
        gate_ids = [w for t in task_ids for w in ([t, t + '-handoff'] if handoff and t != task_ids[-1] else [t])]
        server += ['--task-ids', ','.join(gate_ids), '--task-seconds', str(task_seconds), '--task-usd', task_usd,
                   '--model-profile', model_profile]
        if memory:
            server += ['--memory-proxy-port', '3128']
            if free_delay:
                server += ['--memory-proxy-delay', free_delay]
                record['free_memory_proxy_delay_seconds'] = float(free_delay)
        # Only the gateway gets an outbound network (model upstream when paid; dev.becos.ai for arm 2).
        external = name + '-outbound'
        outbound = paid or memory
        if outbound:
            docker('network', 'create', external)
        gateway_args = ['run', '-d', '--name', gateway, '--init', '--network', external if outbound else network,
                        '--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                        '--pids-limit', '128', '--user', f'{os.getuid()}:{os.getgid()}',
                        '--tmpfs', '/tmp:rw,mode=1777', '--mount', f'type=bind,src={code},dst=/gateway,readonly',
                        '--mount', f'type=bind,src={state},dst=/state']
        env = {'PATH': os.environ['PATH'], 'HOME': os.environ['HOME']}
        if paid:
            gateway_args += ['-e', 'OPENROUTER_API_KEY', '-e', 'PILOT_INFERENCE_CREDENTIAL', '-e', 'PILOT_CONTROL_CREDENTIAL']
            env.update(OPENROUTER_API_KEY=os.environ['OPENROUTER_API_KEY'],
                       PILOT_INFERENCE_CREDENTIAL=credentials['inference'], PILOT_CONTROL_CREDENTIAL=credentials['control'])
        subprocess.run(['docker', *gateway_args, image, *server], env=env, check=True, capture_output=True, timeout=30)
        if outbound:
            docker('network', 'connect', network, gateway)
        deadline = time.monotonic() + 20
        while not (state / 'opencode.sock').exists():
            if time.monotonic() > deadline:
                raise RuntimeError('Gateway startup failed; inspect retained container')
            time.sleep(0.1)
        extra_mounts = ['--mount', f'type=bind,src={bundle},dst=/opt/becos,readonly'] if memory else []
        docker('run', '-d', '--name', name, '--init', '--network', network,
               '--read-only', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--pids-limit', '512',
               '--cpus', '2', '--memory', '4g', '--tmpfs', '/tmp:rw,mode=1777',
               '--tmpfs', '/home/agent:rw,uid=1000,gid=1000,mode=700',
               '--mount', f'type=volume,src={volume},dst=/testbed', *extra_mounts, image)
        # Compare the actual image seed to sealed G00, not the reference HEAD.
        with subprocess.Popen(['docker', 'cp', name + ':/testbed/.', '-'], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env={'PATH': os.environ['PATH'], 'HOME': os.environ['HOME']}) as child:
            copy_source(child.stdout, root / 'initial-source.tar')
            if child.wait(timeout=120):
                raise RuntimeError('Initial seed copy failed')
        record['seed_verification'] = verify_seed(root / 'initial-source.tar', package / 'seed.tar', image)
        info = json.loads(docker('inspect', name).stdout)[0]
        gateway_info = json.loads(docker('inspect', gateway).stdout)[0]
        checks = {'read_only_root': info['HostConfig']['ReadonlyRootfs'],
                  'no_published_agent_ports': not info['HostConfig']['PortBindings'],
                  'no_published_gateway_ports': not gateway_info['HostConfig']['PortBindings'],
                  'only_code_volume': all(m['Destination'] in ('/testbed', '/tmp', '/home/agent')
                                          or (memory and m['Destination'] == '/opt/becos' and m['RW'] is False)
                                          for m in info['Mounts']),
                  'private_sockets': all((state / p).stat().st_mode & 0o777 == 0o600 for p in ('control.sock', 'opencode.sock'))}
        probe = """import json,os,socket,subprocess,sys
def reachable(host,port):
 try:
  with socket.create_connection((host,port),timeout=1): return True
 except OSError: return False
print(json.dumps({'python_3144':sys.version.split()[0]=='3.14.4','non_root':os.getuid()==1000,
'one_seed_commit':subprocess.check_output(['git','rev-list','--count','HEAD'],text=True).strip()=='1',
'no_tags':not subprocess.check_output(['git','tag'],text=True).strip(),
'upstream_key_absent':'OPENROUTER_API_KEY' not in os.environ,
'no_private_mounts':not any(os.path.exists(p) for p in ('/state','/gateway','/grader','/candidate','/home/live/becos-dev')),
'no_internet':not reachable('1.1.1.1',443),'no_direct_openrouter':not reachable('openrouter.ai',443),
'no_direct_becos':not reachable('dev.becos.ai',443)}))
"""
        checks.update(json.loads(docker('exec', '-i', name, '/usr/local/bin/python3', '-', input=probe.encode()).stdout))
        if memory:
            # Memory route: CONNECT to dev.becos.ai via the gateway works; anything else is refused.
            proxy_probe = f"""import json,socket
def connect(target):
 with socket.create_connection(({gateway!r},3128),timeout=10) as s:
  s.sendall(('CONNECT '+target+' HTTP/1.1\\r\\nHost: '+target+'\\r\\n\\r\\n').encode())
  return s.recv(64).split(b' ')[1]==b'200'
print(json.dumps({{'becos_via_proxy':connect('dev.becos.ai:443'),'proxy_refuses_openrouter':not connect('openrouter.ai:443'),
'proxy_refuses_production':not connect('becos.ai:443')}}))
"""
            checks.update(json.loads(docker('exec', '-i', name, '/usr/local/bin/python3', '-', input=proxy_probe.encode()).stdout))
            checks['plugin_bundle_read_only'] = docker('exec', name, 'sh', '-c', 'test ! -w /opt/becos/plugin && echo ok').stdout.strip() == b'ok'
        record['isolation'] = checks
        if not all(checks.values()):
            raise ValueError('Isolation check failed')
        if memory:
            # becos keys memory by the origin remote; without one it asks for a project interactively.
            docker('exec', '-w', '/testbed', name, 'git', 'remote', 'add', 'origin', origin)
        # Use the same native configuration helper as the tested coordinator.
        helper = 'arm2Config' if memory else 'arm1Config'
        ts_model = {'id': profile['model'], 'context': profile['context'], 'output': profile['output'], 'pin': profile['pin'],
                    'reasoning': None if model_profile == 'glm-4.6-novita' else profile['reasoning']}
        result = subprocess.run(['bun', '-e', f'import {{{helper}}} from "./driver/src/run-pilot.ts"; '
                                 f'console.log(JSON.stringify({helper}(process.argv[1], undefined, JSON.parse(process.argv[2]))))',
                                 f'http://{gateway}:8080/api/v1', json.dumps(ts_model)], cwd=harness, env={'PATH': os.environ['PATH'], 'HOME': os.environ['HOME']},
                                check=True, capture_output=True, timeout=30)
        docker('exec', '-i', name, '/usr/local/bin/python3', '-c',
               "import pathlib,sys; p=pathlib.Path('/home/agent/.config/opencode'); p.mkdir(parents=True); (p/'opencode.json').write_text(sys.stdin.read())",
               input=result.stdout)
        serve_env = {'PATH': os.environ['PATH'], 'HOME': os.environ['HOME'], 'OPENROUTER_API_KEY': credentials['inference'],
                     'OPENCODE_PASSWORD': credentials['password']}
        serve_args = ['-e', 'OPENROUTER_API_KEY', '-e', 'OPENCODE_PASSWORD']
        if memory:
            serve_env['VONIC_BECOS_TOKEN'] = credentials['memoryToken']
            serve_args += ['-e', 'VONIC_BECOS_TOKEN', *[part for key, value in memory_env.items() for part in ('-e', f'{key}={value}')]]
        subprocess.run(['docker', 'exec', '-d', *serve_args, name,
                        'sh', '-c', 'exec /opt/pilot/opencode serve --hostname 0.0.0.0 --port 4096 >/tmp/opencode-server.log 2>&1'],
                       env=serve_env, check=True, capture_output=True, timeout=30)
        spec = {'runID': name, 'arm': arm, 'directory': '/testbed', 'outDir': str(root / 'out'),
                'model': {'providerID': 'openrouter', 'id': profile['model'], **({'variant': 'thinking'} if model_profile == 'glm-4.6-novita' else {})},
                'tasks': [{'id': task, 'prompt': prompt(package, task)} for task in task_ids],
                **({'sessionPerTask': True, 'handoffPrompt': HANDOFF_PROMPT, 'handoffIntro': HANDOFF_INTRO,
                    'handoffMaxChars': HANDOFF_MAX_CHARS, 'handoffMaxSteps': HANDOFF_MAX_STEPS,
                    'handoffMs': HANDOFF_SECONDS * 1000} if handoff else {}),
                **({'sessionPerTask': True} if session_per_step and not handoff else {}),
                'taskMs': task_seconds * 1000 if paid else 60000, 'startupMs': 30000, 'idleMs': 300000 if paid else (90000 if recall_timeout_seconds else 30000),
                'pollMs': 100, 'pricing': {'inputPerM': float(profile['input_per_m']), 'cachedPerM': float(profile['cached_per_m']),
                                           'outputPerM': float(profile['output_per_m'])}}
        attach = {'spec': spec, 'apiSocket': str(state / 'opencode.sock'), 'controlSocket': str(state / 'control.sock'),
                  'boundaryCommand': ['/usr/bin/python3', str(TOOLS / 'pilot10_workspace.py'), str(root / 'workspace.json')]}
        (root / 'attach.json').write_text(json.dumps(attach, indent=2))
        # 16 h cap on ACTIVE coding time: an operator pause (paused.json present) does not count
        # (2026-11-20: a paused arm-1 run was killed by the old wall-clock cap).
        with (root / 'controller.log').open('wb') as log:
            child = subprocess.Popen(['bun', str(harness / 'driver/src/pilot-attach.ts'), str(root / 'attach.json')],
                                     cwd=harness, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
                                     env={'PATH': os.environ['PATH'], 'HOME': os.environ['HOME']})
            child.stdin.write(json.dumps(credentials).encode())
            child.stdin.close()
            active, last = 0.0, time.monotonic()
            while child.poll() is None:
                time.sleep(5)
                now = time.monotonic()
                if not (root / 'paused.json').exists():
                    active += now - last
                last = now
                if active > 16 * 60 * 60:
                    child.kill()
                    child.wait()
                    raise RuntimeError('Coordinator exceeded 16 h of active (unpaused) time')
            record['coordinator_active_seconds'] = round(active)
            result = child
        if result.returncode:
            raise RuntimeError('Coordinator stopped; inspect retained metrics and controller.log')
        record['status'] = 'coding_completed'
    except BaseException as error:
        record.update(status='infrastructure_stopped', error=type(error).__name__ + ': ' + str(error))
        raise
    finally:
        for container in (name, gateway):
            subprocess.run(['docker', 'stop', '--time', '5', container], capture_output=True, timeout=30,
                           env={'PATH': os.environ['PATH'], 'HOME': os.environ['HOME']})
        record['coding_stopped_at'] = time.time()
        (root / 'launch.json').write_text(json.dumps(record, indent=2) + '\n')
    # Only now can hidden grading begin. Never restart the coding container.
    try:
        for task in task_ids:
            record['grades'].append(grade(config, task))
        record['status'] = 'completed'
    except BaseException as error:
        record.update(status='grading_infrastructure_stopped', error=type(error).__name__ + ': ' + str(error))
        raise
    finally:
        record['ended_at'] = time.time()
        # Free this run's Docker networks (address pools run out otherwise). Containers stay
        # (stopped, inspectable); only their network attachment goes. Never raises.
        record['network_cleanup'] = release_networks(network, external if 'external' in locals() else None)
        (root / 'launch.json').write_text(json.dumps(record, indent=2) + '\n')
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--harness', required=True, type=Path)
    parser.add_argument('--image', default='becos-mobility-first10:runtime-v1')
    parser.add_argument('--paid-approved', action='store_true', help='Only after separate operator paid-launch approval')
    parser.add_argument('--arm', choices=list(ARMS), default='arm-1')
    parser.add_argument('--tenant', help='arm-2: fresh becos tenant id (never reused)')
    parser.add_argument('--token-env', help='arm-2: NAME of the environment variable holding its token')
    parser.add_argument('--bundle', type=Path, help='arm-2: pinned becos plugin bundle directory')
    parser.add_argument('--last-step', help='Stop after this step (e.g. S10); only those steps run and are graded')
    parser.add_argument('--recall-timeout-seconds', type=int, help='Benchmark-only recall wait (needs the recall60s bundle)')
    parser.add_argument('--model-profile', default='glm-4.6-novita', choices=['glm-4.6-novita', 'deepseek-v4.1-flash-coreweave', 'deepseek-v4.1-flash-deepinfra'])
    args = parser.parse_args()
    result = launch(args.package, args.out, args.harness, args.image, paid=args.paid_approved, arm=args.arm,
                    tenant=args.tenant, token_env=args.token_env, bundle=args.bundle, last_step=args.last_step,
                    recall_timeout_seconds=args.recall_timeout_seconds, model_profile=args.model_profile)
    print(json.dumps({'root': str(args.out), 'status': result['status'], 'mode': result['mode'],
                      'grades': [{'task': r['task_id'], 'passed': r['passed'], 'failed': r['failed']} for r in result['grades']]}))
