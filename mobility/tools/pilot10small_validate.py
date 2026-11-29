"""Free per-step gold validation for mobility-first10-small-v1. Never launches a model.

For each step S of task RNN: reference GNN must pass every test graded at S (cumulative), and the
predecessor G(NN-1) must fail each of S's own new tests. Runs with the same isolated container
grader as the pilot (network none, read-only source and tests). Retains every observation.
"""
import argparse
from datetime import datetime, timezone
import io
import secrets
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile

from pilot10_prepare import verify
from pilot10_workspace import run_tests

TOOLS = Path(__file__).resolve().parent
REFERENCE = TOOLS.parent / 'reference/source'


def archive(tag, directory):
    data = subprocess.check_output(['git', '-C', str(REFERENCE), 'archive', f'{tag}^{{commit}}'])
    commit = subprocess.check_output(['git', '-C', str(REFERENCE), 'rev-parse', f'{tag}^{{commit}}'], text=True).strip()
    with tarfile.open(fileobj=io.BytesIO(data)) as bundle:
        bundle.extractall(directory, filter='data')
    return commit


def validate(package, report, image):
    package, report = Path(package), Path(report)
    if report.exists():
        raise ValueError('Report exists; refusing to overwrite')
    manifest = verify(package)
    report.mkdir(parents=True)
    results, ok = [], True
    run = secrets.token_hex(3)   # retained graders keep their names; never reuse one
    for step in manifest['steps']:
        n = step['phase']
        row = {'step': step['id'], 'task': step['task']}
        for kind, tag, tests in (('gold', f'G{n:02}', step['cumulative_tests']), ('predecessor', f'G{n - 1:02}', step['tests'])):
            with tempfile.TemporaryDirectory(dir=report) as temporary:
                source = Path(temporary) / 'source'
                source.mkdir()
                commit = archive(tag, source)
                out = report / step['id'] / kind
                result = run_tests(source, package / 'host-only/grader/acceptance', tests, n, out,
                                   f'mobility-small-validate-{run}-{step["id"].lower()}-{kind}', image)
            passed = set(result['passed_ids'])
            good = (len(passed) == len(tests)) if kind == 'gold' else not (passed & set(tests))
            row[kind] = {'tag': tag, 'commit': commit, 'tests': len(tests), 'passed': len(passed),
                         'passing_new_tests': sorted(passed & set(tests)) if kind == 'predecessor' else None, 'ok': good}
            ok &= good
        results.append(row)
        print(json.dumps(row), flush=True)
    summary = {'format': 'mobility-first10-small-gold-v1', 'at': datetime.now(timezone.utc).isoformat(),
               'image': image, 'all_ok': ok, 'steps': results}
    (report / 'gold-validation.json').write_text(json.dumps(summary, indent=2) + '\n')
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path)
    parser.add_argument('report', type=Path)
    parser.add_argument('--image', default='becos-mobility-first10:runtime-v1')
    args = parser.parse_args()
    raise SystemExit(0 if validate(args.package, args.report, args.image)['all_ok'] else 1)
