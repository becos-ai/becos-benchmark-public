"""Build a fresh isolated pilot image from G00 only; no model execution or secrets.

Does not modify bundle/dist, frozen r01 configuration, existing images or containers.
Retains the build context/log and records the resulting immutable image ID.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

from generate import ROOT
from pilot10_prepare import verify


def build(package, directory, name, opencode, uv):
    package, directory = Path(package), Path(directory)
    if directory.exists():
        raise ValueError('Build directory exists; refusing reuse')
    if not re.fullmatch(r'becos-mobility-first10:[a-z0-9][a-z0-9-]+', name):
        raise ValueError('Pilot image needs its own fresh namespace/tag')
    probe = subprocess.run(['docker', 'image', 'inspect', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if probe.returncode == 0:
        raise ValueError('Image tag already exists; refusing retag/rebuild')
    manifest = verify(package)
    inputs = {'Dockerfile': ROOT / 'pilots/first10/Dockerfile', 'seed.tar': package / 'seed.tar',
              'opencode': Path(opencode).resolve(strict=True), 'uv': Path(uv).resolve(strict=True)}
    directory.mkdir(parents=True)
    context = directory / 'context'
    context.mkdir()
    hashes = {}
    for filename, source in inputs.items():
        target = context / filename
        shutil.copy2(source, target)
        hashes[filename] = hashlib.sha256(target.read_bytes()).hexdigest()
    if hashes['seed.tar'] != manifest['files']['seed.tar']:
        raise ValueError('Seed changed during image preparation')
    with (directory / 'build.log').open('w') as log:
        result = subprocess.run(['docker', 'build', '--platform', 'linux/amd64', '-t', name, str(context)],
                                stdout=log, stderr=subprocess.STDOUT, timeout=3600)
    if result.returncode != 0:
        raise RuntimeError('Isolated pilot image build failed; see retained build.log')
    image_id = subprocess.check_output(['docker', 'image', 'inspect', '--format', '{{.Id}}', name], text=True).strip()
    record = {'name': name, 'image_id': image_id, 'seed_commit': manifest['seed_commit'], 'input_hashes': hashes,
              'paid_calls': 0, 'runtime_isolation_validated': False, 'shared_bundle_modified': False}
    (directory / 'image.json').write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')
    print(json.dumps(record))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package', type=Path)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--name', required=True)
    parser.add_argument('--opencode', type=Path, required=True)
    parser.add_argument('--uv', type=Path, required=True)
    args = parser.parse_args()
    build(args.package, args.directory, args.name, args.opencode, args.uv)
