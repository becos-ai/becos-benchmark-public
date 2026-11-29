"""Prepare `mobility-first10-small-v1`: R01-R10 split into 21 short prose steps (option B).

Same G00 seed and sealed hidden tests as `first10/prepared/2026-11-19-v1`; never modifies it.
Each step prompt is short user-style prose (title, interfaces, that step's acceptance criteria,
conditions). The exact machine contracts and examples of the step's feature are delivered as
files in the workspace (`.pilot-task/`), like a team's API spec, not pasted into the prompt.
request.md itself is NOT delivered, so a step never sees later steps' criteria as prose.
Never launches a model.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

from pilot10_prepare import sha, verify

TOOLS = Path(__file__).resolve().parent
SOURCE = TOOLS.parent / 'pilots/first10/prepared/2026-11-19-v1/package'
SPEC_FILES = ('api-contract.json', 'adapter-contract.json', 'examples.json')
MAX_PROMPT_CHARS = 5000
# (task, criteria numbers) in order -> S01..S21. R06 is split three ways (largest contract delta).
SPLIT = [(n, part) for n in range(1, 11)
         for part in ([[1, 2], [3], [4]] if n == 6 else [[1, 2], [3, 4]])]
# Hidden tests by file and criterion. test_r03::test_database_precedence checks R02's precedence
# rule once a database exists, so it is graded with R03's first step. Tests of R11+ files are
# out of scope here.
TESTS = {
    1: {1: ['test_startup'], 2: ['test_unknown_route'], 3: ['test_shutdown'], 4: ['test_bind_failure']},
    2: {1: ['test_precedence'], 2: ['test_invalid_config'], 3: ['test_clock_offset'], 4: ['test_invalid_clock']},
    3: {1: ['test_new_database', 'test_database_precedence'], 2: ['test_bad_order'], 3: ['test_restart'], 4: ['test_rollback']},
    4: {1: ['test_register_update'], 2: ['test_invalid_input'], 3: ['test_missing_profile'], 4: ['test_durability']},
    5: {1: ['test_registration'], 2: ['test_invalid_vehicle'], 3: ['test_ownership'], 4: ['test_inactive_selection']},
    6: {1: ['test_owner_login'], 2: ['test_invalid_login'], 3: ['test_token_expiry'], 4: ['test_cross_account']},
    7: {1: ['test_availability'], 2: ['test_no_vehicle'], 3: ['test_owner_only'], 4: ['test_restart']},
    8: {1: ['test_location_update'], 2: ['test_bad_coordinates'], 3: ['test_freshness_boundary'], 4: ['test_out_of_order']},
    9: {1: ['test_nearby_search'], 2: ['test_invalid_search'], 3: ['test_radius_boundary'], 4: ['test_availability_change']},
    10: {1: ['test_quote_price'], 2: ['test_invalid_route'], 3: ['test_quote_ownership'], 4: ['test_expiry_metadata']},
}


def parse_request(text):
    title = re.match(r'# (.+)\n', text).group(1).strip()
    intro = text.split('\n\n', 2)[1].strip()
    interfaces = re.findall(r'^- `(.+?)`', text.split('## Public interfaces', 1)[1].split('##', 1)[0], re.M)
    criteria = {int(m.group(1)): (m.group(2).strip(), m.group(3).strip())
                for m in re.finditer(r'^(\d+)\. \*\*(.+?):\*\* (.+)$', text, re.M)}
    conditions = ' '.join(text.split('## Development conditions', 1)[1].split())
    if not (title and intro and interfaces and sorted(criteria) == [1, 2, 3, 4] and conditions):
        raise ValueError('Unexpected request.md structure')
    return title, intro, interfaces, criteria, conditions


def step_prompt(request, part, index, parts, earlier=()):
    title, intro, interfaces, criteria, conditions = parse_request(request)
    lines = [f'Next feature for the mobility backend in this repository: **{title}**'
             + (f' (part {index} of {parts}).' if parts > 1 else '.'),
             'Keep your earlier work; do not reset it. Work on your own in this session; do not launch other AI agents.', '']
    if index == 1:
        lines += [intro, '']
    else:
        done = ', '.join(criteria[c][0].lower() for c in earlier)
        lines += [f'This continues the earlier part ({done}). ' + intro, '']
    lines += ['Interfaces: ' + ', '.join(f'`{item}`' for item in interfaces), '', 'Done when:']
    lines += [f'- **{criteria[c][0]}:** {criteria[c][1]}' for c in part]
    lines += ['', 'The exact API and adapter contracts and examples for this feature are in `.pilot-task/` '
              '(`api-contract.json`, `adapter-contract.json`, `examples.json`); follow them exactly.', conditions]
    return '\n'.join(lines) + '\n'


def prepare(output):
    output = Path(output)
    if output.exists():
        raise ValueError('Output exists; refusing to overwrite')
    source = verify(SOURCE)
    files = {'seed.tar': (SOURCE / 'seed.tar').read_bytes()}
    for name in ['conftest.py', *[f'test_r{n:02}.py' for n in range(1, 11)]]:
        files[f'host-only/grader/acceptance/{name}'] = (SOURCE / 'host-only/grader/acceptance' / name).read_bytes()
    steps, cumulative = [], []
    for position, (task, part) in enumerate(SPLIT, 1):
        step = f'S{position:02}'
        parts = [p for t, p in SPLIT if t == task]
        index = parts.index(part) + 1
        request = (SOURCE / f'host-only/tasks/R{task:02}/request.md').read_text()
        text = step_prompt(request, part, index, len(parts), [c for p in parts[:index - 1] for c in p])
        if len(text) > MAX_PROMPT_CHARS:
            raise ValueError(f'{step} prompt exceeds {MAX_PROMPT_CHARS} characters')
        files[f'host-only/steps/{step}/prompt.md'] = text.encode()
        for name in SPEC_FILES:
            files[f'host-only/steps/{step}/spec/{name}'] = (SOURCE / f'host-only/tasks/R{task:02}' / name).read_bytes()
        own = [f'test_r{task:02}.py::{test}' for c in part for test in TESTS[task][c]]
        cumulative = cumulative + own
        steps.append({'id': step, 'task': f'R{task:02}', 'phase': task, 'part': index, 'parts': len(parts),
                      'criteria': part, 'prompt_chars': len(text), 'tests': own, 'cumulative_tests': list(cumulative),
                      'task_boundary': index == len(parts)})
    if len(cumulative) != len(set(cumulative)) or len(cumulative) != 41:
        raise ValueError('Step test assignment must cover the 41 first-ten tests exactly once')
    manifest = {'format': 'mobility-first10-small-v1', 'derived_from': str(SOURCE.relative_to(TOOLS.parent)),
                'derived_from_manifest_sha256': sha((SOURCE / 'manifest.json').read_bytes()),
                'seed_commit': source['seed_commit'], 'spec_sha256': source['spec_sha256'],
                'prompt_format': 'B: short prose prompt; exact contracts as workspace files',
                'max_prompt_chars': MAX_PROMPT_CHARS, 'steps': steps,
                'files': {name: sha(data) for name, data in sorted(files.items())},
                'ready_to_run': False, 'paid_runs_authorized': False,
                'validation': {'gold': 'pending', 'free_e2e': 'pending'}}
    output.mkdir(parents=True)
    for name, data in files.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    result = verify(args.output) if args.verify else prepare(args.output)
    print(json.dumps({'prepared': str(args.output), 'files': len(result['files']),
                      'steps': [(s['id'], s['task'], s['criteria'], s['prompt_chars']) for s in result.get('steps', [])]}))
