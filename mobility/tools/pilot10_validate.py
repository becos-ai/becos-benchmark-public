"""Revalidate G01-G10 against the sealed pilot's exact selected grader inputs.

Retains new observations without rewriting historical RNN/checkpoint suite records.
This is free reference validation, not an experimental model run or pilot freeze.
"""
import argparse
from contextlib import redirect_stdout
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path

from evidence import specification_digest
from generate import ROOT
from pilot10_prepare import verify
from reference_validate import run


def validate(package, report):
    package, report = Path(package), Path(report)
    if report.exists():
        raise ValueError('Report exists; refusing to overwrite observations')
    manifest = verify(package)
    if manifest['spec_sha256'] != specification_digest(ROOT):
        raise ValueError('Specification changed after pilot preparation')
    report.parent.mkdir(parents=True, exist_ok=True)
    result = {'format': 'mobility-first10-gold-revalidation-v1',
              'started_at': datetime.now(timezone.utc).isoformat(),
              'manifest_sha256': hashlib.sha256((package / 'manifest.json').read_bytes()).hexdigest(),
              'seed_commit': manifest['seed_commit'], 'spec_sha256': manifest['spec_sha256'],
              'status': 'running', 'observations': [], 'ready_to_run': False}
    try:
        for n in range(1, 11):
            names = ['conftest.py', *[f'test_r{i:02}.py' for i in range(1, n + 1)]]
            for name in names:
                sealed = package / 'host-only/grader/acceptance' / name
                if sealed.read_bytes() != (ROOT / 'acceptance' / name).read_bytes():
                    raise ValueError('Grader changed after preparation: ' + name)
            output = io.StringIO()
            with redirect_stdout(output):
                code = run(f'G{n:02}', 'gold', f'G{n:02}', names[1:], [])
            observation = json.loads(output.getvalue())
            directory = ROOT / observation['observation']
            record = json.loads((directory / 'record.json').read_text())
            for name in names:
                if (directory / 'tests' / name).read_bytes() != (package / 'host-only/grader/acceptance' / name).read_bytes():
                    raise ValueError('Executed grader differs from sealed pilot inputs: ' + name)
            result['observations'].append(observation)
            print(json.dumps(observation), flush=True)
            if code != 0 or record['status'] != 'passed' or record['spec_sha256'] != result['spec_sha256']:
                raise ValueError('First-ten gold validation failed; stopping without retry')
        verify(package)
        result['status'] = 'passed'
    except BaseException:
        result['status'] = 'failed'
        raise
    finally:
        result['ended_at'] = datetime.now(timezone.utc).isoformat()
        report.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path)
    parser.add_argument('report', type=Path)
    args = parser.parse_args()
    result = validate(args.package, args.report)
    print(json.dumps({'validation': result['status'], 'checkpoints': len(result['observations']), 'ready_to_run': False}))
