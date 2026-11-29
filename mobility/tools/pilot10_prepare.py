"""Prepare a sealed, host-private first-ten pilot package. Never launch a model.

Separate from export_request --for-run: this is not a full-study freeze waiver.
Only the current task's public files and G00 may eventually reach an agent. The
host-private grader and future task packages must never be mounted into its workspace.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile

from evidence import specification_digest
from export_request import public_files
from generate import ROOT


def sha(data):
    return hashlib.sha256(data).hexdigest()


def protocol(root=ROOT):
    data = json.loads((root / 'pilots/first10/protocol.json').read_text())
    if data['requirements'] != list(range(1, 11)) or data['initial_checkpoint'] != 'G00':
        raise ValueError('First-ten pilot cannot silently change task scope or seed')
    if data['repetitions'] != 1 or data['limits']['task_seconds'] != 5400 or data['limits']['task_usd'] != '5.00':
        raise ValueError('Pilot differs from approved preparation limits')
    if data['paid_runs_authorized'] is not False:
        raise ValueError('Preparation never authorizes paid execution')
    return data


def prepare(output, root=ROOT):
    output = Path(output)
    if output.exists():
        raise ValueError('Output exists; refusing to overwrite evidence or user files')
    policy = protocol(root)
    digest = specification_digest(root)
    gates = json.loads((root / 'evidence/gates.json').read_text())
    for name in ('specification-review', 'api-schema-review'):
        if gates[name]['decision'] != 'approved' or gates[name]['spec_sha256'] != digest:
            raise ValueError('Current source contracts lack matching approval')
    source = root / 'reference/source'
    seed_commit = subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'G00^{commit}'], text=True).strip()
    seed = subprocess.check_output(['git', '-C', str(source), 'archive', seed_commit])
    with tarfile.open(fileobj=io.BytesIO(seed)) as archive:
        for member in archive.getmembers():
            path = Path(member.name)
            if path.is_absolute() or '..' in path.parts or not (member.isfile() or member.isdir()):
                raise ValueError('Unsafe seed archive member')
            if any(part in {'.git', '.venv', 'acceptance', 'evidence', 'requirements'} for part in path.parts):
                raise ValueError('Private/history content in seed archive')
    # Read/validate all inputs before creating the package directory.
    files = {'seed.tar': seed}
    for n in policy['requirements']:
        # public_files projects the active contract; reference/test/dependency
        # material is not available through this allowlisted helper.
        public = public_files(n)
        if set(public) != {'request.md', 'examples.json', 'api-contract.json', 'adapter-contract.json'}:
            raise ValueError('Public export allowlist changed')
        for name, text in public.items():
            files[f'host-only/tasks/R{n:02}/{name}'] = text.encode()
    for name in ['conftest.py', *[f'test_r{n:02}.py' for n in policy['requirements']]]:
        files[f'host-only/grader/acceptance/{name}'] = (root / 'acceptance' / name).read_bytes()
    manifest = {'format': 'mobility-first10-preparation-v1', 'spec_sha256': digest,
                'protocol': policy, 'seed_commit': seed_commit,
                'files': {name: sha(data) for name, data in sorted(files.items())},
                'ready_to_run': False, 'paid_runs_authorized': False,
                'agent_mount_rule': 'Only an extracted seed and the active task public package; never host-only as a whole',
                'validation': {'gold': 'pending', 'driver': 'pending', 'request_budget_gate': 'pending', 'isolation': 'pending'}}
    output.mkdir(parents=True)
    for name, data in files.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


def verify(output):
    output = Path(output)
    manifest = json.loads((output / 'manifest.json').read_text())
    actual = {str(path.relative_to(output)) for path in output.rglob('*') if path.is_file() or path.is_symlink()}
    if actual != set(manifest['files']) | {'manifest.json'}:
        raise ValueError('Unsealed or missing package files')
    for name, digest in manifest['files'].items():
        relative = Path(name)
        path = output / relative
        if relative.is_absolute() or '..' in relative.parts or path.is_symlink() or output.resolve() not in path.resolve().parents:
            raise ValueError('Unsafe package path')
        if sha(path.read_bytes()) != digest:
            raise ValueError('Prepared input changed: ' + name)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    result = verify(args.output) if args.verify else prepare(args.output)
    print(json.dumps({'prepared': str(args.output), 'files': len(result['files']),
                      'seed_commit': result['seed_commit'], 'ready_to_run': result['ready_to_run'],
                      'paid_runs_authorized': result['paid_runs_authorized']}))
