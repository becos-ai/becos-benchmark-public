"""Interim grading during an operator pause (first10-small). Host-only; never touches the coding
container. Grades sealed step snapshots on copies in offline grader containers and writes to
<root>/interim-grades/ (the end-of-run grades/ directory is left for the final grading).
Results are never delivered to the coding session.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import secrets
import tarfile

from pilot10_workspace import run_tests, step_info


def grade(root, steps):
    root = Path(root)
    config = json.loads((root / 'workspace.json').read_text())
    if not (root / 'paused.json').exists():
        raise ValueError('Run is not paused; refusing interim grading')
    out_root = root / 'interim-grades'
    run = secrets.token_hex(3)
    results = []
    for step in steps:
        info = step_info(config['package'], step)
        snap = root / 'snapshots' / step
        record = json.loads((snap / 'manifest.json').read_text())
        if hashlib.sha256((snap / 'source.tar').read_bytes()).hexdigest() != record['sha256']:
            raise ValueError('Snapshot changed: ' + step)
        directory = out_root / step
        source = directory / 'source'
        source.mkdir(parents=True, exist_ok=False)
        with tarfile.open(snap / 'source.tar') as bundle:
            bundle.extractall(source, members=[m for m in bundle if PurePosixPath(m.name).parts[0] != '.git'], filter='data')
        result = run_tests(source, Path(config['package']) / 'host-only/grader/acceptance', info['cumulative_tests'],
                           info['phase'], directory / 'run', f"{config['container']}-interim-{run}-{step.lower()}", config['image'])
        passed = set(result['passed_ids'])
        row = {'step': step, 'requirement': info['task'], 'part': f"{info['part']}/{info['parts']}",
               'step_passed': len(passed & set(info['tests'])), 'step_tests': len(info['tests']),
               'cumulative_passed': len(passed), 'cumulative_tests': result['tests'],
               'failed_ids': result['failed_ids'], 'snapshot_sha256': record['sha256'], 'feedback_to_agent': False}
        (directory / 'result.json').write_text(json.dumps(row, indent=2) + '\n')
        results.append(row)
        print(json.dumps(row), flush=True)
    (out_root / 'summary.json').write_text(json.dumps(results, indent=2) + '\n')
    return results


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('--steps', default=','.join(f'S{n:02}' for n in range(1, 11)))
    args = parser.parse_args()
    grade(args.root, args.steps.split(','))
