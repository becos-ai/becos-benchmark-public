"""Host-only current-task delivery, sealed snapshots and offline container grading."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import re
import tarfile
import time
import xml.etree.ElementTree as ET

from pilot10_prepare import verify

COUNTS = [4, 8, 13, 17, 21, 25, 29, 33, 37, 41]
PUBLIC = ('request.md', 'examples.json', 'api-contract.json', 'adapter-contract.json')


def docker(*args, **kwargs):
    return subprocess.run(['docker', *args], env={'PATH': os.environ['PATH'], 'HOME': os.environ['HOME']},
                          check=True, capture_output=True, timeout=120, **kwargs)


def phase(task):
    """R01-R10 (first10) or S01-S99 (first10-small step ids); returns the id's number."""
    if not re.fullmatch(r'R(0[1-9]|10)|S\d\d', task or '') or task == 'S00':
        raise ValueError('Invalid pilot task')
    return int(task[1:])


SMALL_FORMAT = 'mobility-first10-small-v1'
SPEC = ('api-contract.json', 'adapter-contract.json', 'examples.json')


def step_info(package, step):
    manifest = verify(package)
    if manifest.get('format') != SMALL_FORMAT:
        return None
    for row in manifest['steps']:
        if row['id'] == step:
            return row
    raise ValueError('Unknown step')


def prompt(package, task):
    phase(task)
    if step_info(package, task):
        # Short prose request; exact contracts are delivered as workspace files.
        return (Path(package) / 'host-only/steps' / task / 'prompt.md').read_text()
    verify(package)
    directory = Path(package) / 'host-only/tasks' / task
    return ('Implement ' + task + ' in the existing workspace. Retain your earlier work; do not reset it. '
            'Work single-agent; do not launch other AI agents. The public inputs follow and are also '
            'available in .pilot-task/.\n\n' + '\n\n'.join(
                f'## {name}\n{(directory / name).read_text()}' for name in PUBLIC))


def wait_if_paused(config, task):
    """Operator pause between tasks: `<root>/pause-before` naming this task holds delivery (the
    session stays alive and idle; the task's time/cost window has not opened). Deleting the file
    resumes. Each pause is recorded in pauses.jsonl."""
    root = Path(config['root'])
    marker = root / 'pause-before'
    if not marker.exists() or marker.read_text().strip() != task:
        return
    started = time.time()
    (root / 'paused.json').write_text(json.dumps({'paused_before': task, 'since': started}) + '\n')
    while marker.exists():
        time.sleep(5)
    with (root / 'pauses.jsonl').open('a') as stream:
        stream.write(json.dumps({'paused_before': task, 'since': started, 'resumed_at': time.time()}) + '\n')
    (root / 'paused.json').unlink(missing_ok=True)


def deliver(config, task):
    phase(task)
    wait_if_paused(config, task)
    verify(config['package'])
    # Fixed destination and basenames; never mount a parent containing later tasks.
    script = """import json,pathlib,sys
p=pathlib.Path('/testbed/.pilot-task')
if p.is_symlink(): raise ValueError('Unsafe task directory')
p.mkdir(exist_ok=True)
for name,text in json.load(sys.stdin).items():
 q=p/name
 if q.is_symlink(): raise ValueError('Unsafe task file')
 q.write_text(text)
"""
    if step_info(config['package'], task):
        directory, names = Path(config['package']) / 'host-only/steps' / task / 'spec', SPEC
    else:
        directory, names = Path(config['package']) / 'host-only/tasks' / task, PUBLIC
    docker('exec', '-i', config['container'], '/usr/local/bin/python3', '-c', script,
           input=json.dumps({name: (directory / name).read_text() for name in names}).encode())


def copy_source(stream, output):
    """Filter docker-cp tar without extracting agent-controlled paths on the host."""
    total = 0
    with tarfile.open(fileobj=stream, mode='r|*') as source, tarfile.open(output, 'x') as dest:
        for member in source:
            name = PurePosixPath(member.name)
            if name.is_absolute() or '..' in name.parts:
                raise ValueError('Unsafe snapshot member')
            if not name.parts or name.parts[0] in {'.venv', '__pycache__', '.pytest_cache'}:
                continue
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError('Snapshot contains a link or special file')
            total += member.size
            if total > 256 * 1024 * 1024:
                raise ValueError('Snapshot exceeds source archive limit')
            info = tarfile.TarInfo(str(name))
            info.size, info.mode = member.size, member.mode & 0o777
            dest.addfile(info, source.extractfile(member))


def snapshot(config, task):
    phase(task)
    directory = Path(config['root']) / 'snapshots' / task
    directory.mkdir(parents=True, exist_ok=False)
    archive = directory / 'source.tar'
    docker('pause', config['container'])
    try:
        with subprocess.Popen(['docker', 'cp', config['container'] + ':/testbed/.', '-'],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env={'PATH': os.environ['PATH'], 'HOME': os.environ['HOME']}) as child:
            try:
                copy_source(child.stdout, archive)
            except BaseException:
                child.kill()
                raise
            if child.wait(timeout=120):
                raise RuntimeError('Snapshot copy failed')
    finally:
        docker('unpause', config['container'])
    archive.chmod(0o400)
    record = {'task_id': task, 'sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
              'bytes': archive.stat().st_size, 'method': 'paused-container-filtered-docker-cp',
              'excluded': ['.venv', '__pycache__', '.pytest_cache']}
    (directory / 'manifest.json').write_text(json.dumps(record, indent=2) + '\n')
    (directory / 'manifest.json').chmod(0o400)
    return record


# Pinned plugin v0.28.12 drops a main execution with more than this many steps
# (src/v2/collector.ts LIMITS.steps); that turn is never captured. Product behaviour, recorded.
PLUGIN_COLLECTOR_STEP_LIMIT = 128
RECALL_LOG = '/home/agent/.cache/codecollab/recall.log'


def capture(config, task):
    """Arm 2 only: wait for capture+ingestion of every turn so far, then save recall logs.

    Runs between tasks, after the task's metering window closed and before the next prompt.
    The token arrives in this process's environment and is passed to docker by NAME only.
    """
    phase(task)
    memory = config['memory']
    if not os.environ.get('VONIC_BECOS_TOKEN'):
        raise ValueError('Memory token missing from capture environment')
    root = Path(config['root'])
    row = json.loads((root / 'out' / f'{task}.json').read_text())
    directory = root / 'memory' / task
    directory.mkdir(parents=True, exist_ok=False)
    state_path = root / 'memory' / 'state.json'
    state = json.loads(state_path.read_text()) if state_path.exists() else {'expected_turns': 0, 'recall_bytes': 0, 'dropped': []}
    # Captured turns are counted per session: handoff arms (arm-2c) open a new session per step.
    if state.get('session_id') not in (None, row['sessionID']):
        state['expected_turns'] = 0
    state['session_id'] = row['sessionID']
    steps = row['metrics']['steps']
    dropped = steps > PLUGIN_COLLECTOR_STEP_LIMIT
    if dropped:
        state['dropped'].append(task)
    else:
        state['expected_turns'] += 1
    # Handoff turn (same session, after the step): also captured before the next step's recall.
    handoff_path = root / 'out' / f'{task}-handoff.json'
    handoff_row = json.loads(handoff_path.read_text()) if handoff_path.exists() else None
    if handoff_row:
        if handoff_row.get('sessionID') != row['sessionID']:
            raise ValueError('Handoff turn ran in a different session')
        state['expected_turns'] += 1
    record = {'task_id': task, 'session_id': row['sessionID'], 'main_steps': steps,
              'handoff_turn': bool(handoff_row), 'handoff_steps': handoff_row['metrics']['steps'] if handoff_row else None,
              'capture_dropped_by_plugin_step_limit': dropped, 'expected_turns': state['expected_turns'],
              'started_at': time.time()}
    env = {'PATH': os.environ['PATH'], 'HOME': os.environ['HOME'], 'VONIC_BECOS_TOKEN': os.environ['VONIC_BECOS_TOKEN']}
    exec_env = [part for name, value in memory['env'].items() for part in ('-e', f'{name}={value}')]
    try:
        if state['expected_turns']:
            result = subprocess.run(['docker', 'exec', '-e', 'VONIC_BECOS_TOKEN', *exec_env, config['container'],
                                     memory['python'], memory['gate'], memory['plugin'], row['sessionID'],
                                     str(memory['gate_timeout_ms']), str(state['expected_turns'])],
                                    env=env, capture_output=True, timeout=memory['gate_timeout_ms'] / 1000 + 60)
            receipt = json.loads(result.stdout or b'{}')
            record.update(gate_exit=result.returncode, receipt=receipt)
            if result.returncode or receipt.get('status') != 'completed':
                raise RuntimeError('Capture/ingestion gate failed')
        else:
            record['receipt'] = {'status': 'skipped_no_captured_turns'}
    except BaseException as error:
        record.update(status='failed', error=type(error).__name__ + ': ' + str(error), ended_at=time.time())
        (directory / 'capture.json').write_text(json.dumps(record, indent=2) + '\n')
        raise
    finally:
        # Recall debugging: the plugin's recall.log (count, size and injected text per prompt).
        log = subprocess.run(['docker', 'exec', config['container'], 'cat', RECALL_LOG],
                             env={'PATH': os.environ['PATH'], 'HOME': os.environ['HOME']}, capture_output=True, timeout=60)
        if log.returncode == 0:
            data = log.stdout
            (directory / 'recall-cumulative.log').write_bytes(data)
            (directory / 'recall.log').write_bytes(data[state['recall_bytes']:])
            record['recall_log_bytes_this_task'] = len(data) - state['recall_bytes']
            state['recall_bytes'] = len(data)
        else:
            record['recall_log_present'] = False
        state_path.write_text(json.dumps(state, indent=2) + '\n')
    record.update(status='completed', ended_at=time.time())
    (directory / 'capture.json').write_text(json.dumps(record, indent=2) + '\n')
    return {'task_id': task, 'status': 'completed'}


def run_tests(source, grader, tests, phase_number, output, name, image):
    """Run exactly `tests` ("test_rNN.py::test_x") against `source` in an offline container.

    Grader execution problems (errors, skips, missing or extra cases, timeouts) raise; ordinary
    assertion failures are results. The coding session never sees any of this.
    """
    source, grader, output = Path(source).resolve(), Path(grader).resolve(), Path(output)
    output.mkdir(parents=True, exist_ok=False)
    tests_dir = output / 'tests'
    tests_dir.mkdir()
    # Later test files import helpers from earlier ones: copy every file up to the newest used,
    # but run only the selected node ids.
    newest = max(int(re.search(r'test_r(\d+)\.py', test).group(1)) for test in tests)
    for file in ['conftest.py', *[f'test_r{i:02}.py' for i in range(1, newest + 1)]]:
        (tests_dir / file).write_bytes((grader / file).read_bytes())
    out = output / 'out'
    out.mkdir(mode=0o777)
    out.chmod(0o777)
    command = ['run', '--name', name, '--network', 'none', '--read-only', '--cap-drop', 'ALL',
               '--security-opt', 'no-new-privileges', '--pids-limit', '128', '--cpus', '2', '--memory', '2g',
               '--tmpfs', '/tmp:rw,mode=1777', '--workdir', '/out',
               '--mount', f'type=bind,src={source},dst=/candidate,readonly',
               '--mount', f'type=bind,src={tests_dir.resolve()},dst=/grader,readonly',
               '--mount', f'type=bind,src={out.resolve()},dst=/out',
               '-e', 'MOBILITY_TEST_SOURCE=/candidate', '-e', 'MOBILITY_TEST_PYTHON=/testbed/.venv/bin/python',
               '-e', f'MOBILITY_TEST_PHASE={phase_number}', '-e', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD=1',
               '-e', 'PYTHONDONTWRITEBYTECODE=1', image,
               '/testbed/.venv/bin/python', '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '-o', 'addopts=',
               '--junitxml=/out/junit.xml', *['/grader/' + test for test in tests]]
    env = {'PATH': os.environ['PATH'], 'HOME': os.environ['HOME']}
    try:
        result = subprocess.run(['docker', *command], env=env, capture_output=True, timeout=600)
    except subprocess.TimeoutExpired:
        subprocess.run(['docker', 'stop', '--time', '5', name], env=env, capture_output=True, timeout=60)
        raise RuntimeError('Isolated grading timed out; container retained') from None
    (output / 'output.log').write_bytes(result.stdout + result.stderr)
    if not (out / 'junit.xml').exists():
        raise RuntimeError('Grader container did not run; see ' + str(output / 'output.log'))
    cases = list(ET.parse(out / 'junit.xml').getroot().iter('testcase'))
    ids = [f"{case.get('classname', '').split('.')[-1]}.py::{case.get('name', '')}" for case in cases]
    skipped = sum(case.find('skipped') is not None for case in cases)
    errors = sum(case.find('error') is not None for case in cases)
    failed = [i for i, case in zip(ids, cases) if case.find('failure') is not None]
    if (result.returncode not in (0, 1) or sorted(ids) != sorted(tests) or skipped or errors
            or bool(result.returncode) != bool(failed)):
        raise ValueError('Grader execution/integrity failure; inspect retained artifacts in ' + str(output))
    return {'tests': len(ids), 'passed_ids': [i for i in ids if i not in failed], 'failed_ids': failed,
            'container': name, 'feedback_to_agent': False}


def classify(junit, code, task):
    cases = list(ET.parse(junit).getroot().iter('testcase'))
    ids = [(case.get('classname', ''), case.get('name', '')) for case in cases]
    skipped = sum(case.find('skipped') is not None for case in cases)
    errors = sum(case.find('error') is not None for case in cases)
    failures = sum(case.find('failure') is not None for case in cases)
    n = phase(task)
    if (code not in (0, 1) or len(cases) != COUNTS[n - 1] or len(set(ids)) != len(ids)
            or skipped or errors or bool(code) != bool(failures)):
        raise ValueError('Grader execution/integrity failure; inspect retained artifacts')
    current = [case for case in cases if case.get('classname', '').split('.')[-1] == f'test_r{n:02}']
    if len(current) != COUNTS[n - 1] - (COUNTS[n - 2] if n > 1 else 0):
        raise ValueError('Current task test coverage is incomplete')
    return {'task_id': task, 'tests': len(cases), 'passed': len(cases) - failures, 'failed': failures,
            'task_correct': all(case.find('failure') is None for case in current),
            'cumulative_correct': failures == 0, 'feedback_to_agent': False}


def grade_step(config, step):
    """first10-small: grade one step's snapshot on every test graded so far (offline, after coding)."""
    info = step_info(config['package'], step)
    info_container = json.loads(docker('inspect', config['container']).stdout)[0]
    if info_container['State']['Running']:
        raise ValueError('Stop coding container before isolated grading')
    snapshot_dir = Path(config['root']) / 'snapshots' / step
    archive = snapshot_dir / 'source.tar'
    record = json.loads((snapshot_dir / 'manifest.json').read_text())
    if hashlib.sha256(archive.read_bytes()).hexdigest() != record['sha256']:
        raise ValueError('Snapshot changed')
    directory = Path(config['root']) / 'grades' / step
    source = directory / 'source'
    source.mkdir(parents=True, exist_ok=False)
    with tarfile.open(archive) as bundle:
        bundle.extractall(source, members=[m for m in bundle if PurePosixPath(m.name).parts[0] != '.git'], filter='data')
    result = run_tests(source, Path(config['package']) / 'host-only/grader/acceptance', info['cumulative_tests'],
                       info['phase'], directory / 'run', config['container'] + '-grade-' + step.lower(), config['image'])
    passed = set(result['passed_ids'])
    summary = {'task_id': step, 'requirement': info['task'], 'part': info['part'], 'parts': info['parts'],
               'task_boundary': info['task_boundary'], 'tests': result['tests'], 'passed': len(passed),
               'failed': len(result['failed_ids']), 'failed_ids': result['failed_ids'],
               'step_tests': len(info['tests']), 'step_passed': len(passed & set(info['tests'])),
               'task_correct': set(info['tests']) <= passed, 'cumulative_correct': not result['failed_ids'],
               'feedback_to_agent': False, 'snapshot_sha256': record['sha256'], 'container': result['container']}
    (directory / 'result.json').write_text(json.dumps(summary, indent=2) + '\n')
    return summary


def grade(config, task):
    if step_info(config['package'], task):
        return grade_step(config, task)
    n = phase(task)
    manifest = verify(config['package'])
    # Grading cannot run while the coding container can observe or affect it.
    info = json.loads(docker('inspect', config['container']).stdout)[0]
    if info['State']['Running']:
        raise ValueError('Stop coding container before isolated grading')
    snapshot_dir = Path(config['root']) / 'snapshots' / task
    archive = snapshot_dir / 'source.tar'
    record = json.loads((snapshot_dir / 'manifest.json').read_text())
    if hashlib.sha256(archive.read_bytes()).hexdigest() != record['sha256']:
        raise ValueError('Snapshot changed')
    directory = Path(config['root']) / 'grades' / task
    source = directory / 'source'
    source.mkdir(parents=True, exist_ok=False)
    with tarfile.open(archive) as bundle:
        # Already sanitized; .git never reaches the grader's source import tree.
        bundle.extractall(source, members=[m for m in bundle if PurePosixPath(m.name).parts[0] != '.git'], filter='data')
    tests = directory / 'tests'
    tests.mkdir()
    names = ['conftest.py', *[f'test_r{i:02}.py' for i in range(1, n + 1)]]
    for name in names:
        (tests / name).write_bytes((Path(config['package']) / 'host-only/grader/acceptance' / name).read_bytes())
    output = directory / 'out'
    output.mkdir(mode=0o777)
    output.chmod(0o777)
    name = config['container'] + '-grade-' + task.lower()
    command = ['run', '--name', name, '--network', 'none', '--read-only', '--cap-drop', 'ALL',
               '--security-opt', 'no-new-privileges', '--pids-limit', '128', '--cpus', '2', '--memory', '2g',
               '--tmpfs', '/tmp:rw,mode=1777', '--workdir', '/out',
               '--mount', f'type=bind,src={source},dst=/candidate,readonly',
               '--mount', f'type=bind,src={tests},dst=/grader,readonly',
               '--mount', f'type=bind,src={output},dst=/out',
               '-e', 'MOBILITY_TEST_SOURCE=/candidate', '-e', 'MOBILITY_TEST_PYTHON=/testbed/.venv/bin/python',
               '-e', f'MOBILITY_TEST_PHASE={n}', '-e', 'PYTEST_DISABLE_PLUGIN_AUTOLOAD=1',
               '-e', 'PYTHONDONTWRITEBYTECODE=1', config['image'],
               '/testbed/.venv/bin/python', '-m', 'pytest', '-q', '-p', 'no:cacheprovider', '-o', 'addopts=',
               '--junitxml=/out/junit.xml', *['/grader/' + name for name in names[1:]]]
    try:
        result = subprocess.run(['docker', *command], env={'PATH': os.environ['PATH'], 'HOME': os.environ['HOME']},
                                capture_output=True, timeout=600)
    except subprocess.TimeoutExpired:
        docker('stop', '--time', '5', name)
        raise RuntimeError('Isolated grading timed out; container retained') from None
    (directory / 'output.log').write_bytes(result.stdout + result.stderr)
    result = classify(output / 'junit.xml', result.returncode, task)
    result.update(snapshot_sha256=record['sha256'], container=name,
                  grader_sha256={name: manifest['files']['host-only/grader/acceptance/' + name] for name in names})
    (directory / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path)
    parser.add_argument('action', choices=['deliver', 'snapshot', 'capture', 'grade'])
    parser.add_argument('task')
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    result = globals()[args.action](config, args.task)
    # Host-only result. The attachment adapter discards boundary stdout.
    if result is not None:
        print(json.dumps(result))
