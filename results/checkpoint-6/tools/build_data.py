#!/usr/bin/env python3
"""Build the checkpoint-6 data pack from the raw run directories (read-only on the runs).

Usage (from this folder):  python3 tools/build_data.py
Writes data/*.csv, data/stats.json, raw/ (recall injections) and benchmark/ (agent-visible step prompts and
contract files, hidden-test map). Nothing here talks to a network or a model. Rebuilding needs the private
run directories; the archived outputs in this folder are what an analyst should normally use.
"""
import os
import csv, json, math, re, shutil, statistics as S, itertools, time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
# Raw run directories and the prepared task package are not part of this repository; point these at your copies.
RUNS = Path(os.environ.get('MOBILITY_RUNS', 'runs-mobility-first10'))
PKG = Path(os.environ.get('MOBILITY_PACKAGE', 'package'))
STEPS = [f'S{i:02}' for i in range(1, 11)]

# Checkpoint 6: arm-1s and arm-2s side by side in each round, CoreWeave fp8, fresh session per step, no handoff.
ROUNDS = [1, 2, 3, 4, 5, 6, 7, 8, 10, 11]   # the counted rounds; round labels are kept as recorded
COUNTED = ROUNDS
ARMS = {'arm-1s': dict(memory=False, label='fresh session per step, no handoff, no memory'),
        'arm-2s': dict(memory=True, label='fresh session per step, no handoff, becos memory (one fresh tenant per run)')}
run_dir = lambda arm, rnd: f'small-cp6-{arm}-r{rnd}'

def jl(p): return [json.loads(x) for x in open(p) if x.strip()]

def recall_sizes(path):
    """[(kind, chars or 0)] for each primary recall in a step's recall.log."""
    out = []
    if not path.exists(): return out
    for line in open(path, errors='replace'):
        m = re.search(r'mode=primary\s+(inject\s+(\d+)c|empty)\s+prompt=\'(.{0,30})', line)
        if m: out.append(('task', int(m.group(2)) if m.group(2) else 0))
    return out

def build():
    data, raw, bench = HERE / 'data', HERE / 'raw', HERE / 'benchmark'
    for d in (data, raw, bench): d.mkdir(parents=True, exist_ok=True)
    man = json.load(open(PKG / 'manifest.json'))
    run_rows, step_rows, test_rows = [], [], []
    for arm, spec in ARMS.items():
        for rnd in ROUNDS:
            name = run_dir(arm, rnd); R = RUNS / name
            L = json.load(open(R / 'launch.json'))
            assert L['status'] == 'completed' and L['session_per_step'] and L['handoff'] is None, name
            m = L['model']; prov = m['pin']['order'][0].split('/')[0]
            IN, CA, OUT = (float(m[k]) * 1e-6 for k in ('input_per_m', 'cached_per_m', 'output_per_m'))
            rows = jl(R / 'gateway-state/gateway.jsonl')
            st = [r for r in rows if r['type'] == 'request_settled']
            ended = {r['task_id']: r for r in rows if r['type'] == 'task_ended'}
            grades = {s: json.load(open(R / 'grades' / s / 'result.json')) for s in STEPS}
            for s in STEPS:
                calls = [r for r in st if r['task_id'] == s]
                o = json.load(open(R / 'out' / f'{s}.json'))
                capf = R / 'memory' / s / 'capture.json'
                cap = json.load(open(capf)) if capf.exists() else None
                rec = recall_sizes(R / 'memory' / s / 'recall.log')
                g = grades[s]; e = ended[s]
                pt = sum(r['prompt_tokens'] for r in calls); ca = sum(r['cached_tokens_subset'] for r in calls)
                ct = sum(r['completion_tokens'] for r in calls)
                billed = sum(float(r.get('provider_billed_usd') or 0) for r in calls)
                cold_extra = (calls[0]['cached_tokens_subset'] * (IN - CA)) if calls else 0.0
                receipt = (cap or {}).get('receipt') or {}
                step_rows.append(dict(
                    arm=arm, round=rnd, run=name, provider=prov, step=s, requirement=g['requirement'],
                    part=f"{g['part']}/{g['parts']}", outcome=o['outcome'], wall_s=round(e['wall_seconds'], 1),
                    calls=len(calls), agent_steps=o['metrics']['steps'], tool_calls=sum(o['metrics']['toolCalls'].values()),
                    tool_failures=o['metrics']['toolFailures'], compactions=o['metrics']['compactions'], retries=o['metrics']['retries'],
                    ctx_start=e['context']['start'], ctx_peak=e['context']['peak'], ctx_end=e['context']['end'],
                    prompt_tokens=pt, cached_tokens=ca, uncached_tokens=pt - ca, completion_tokens=ct,
                    reasoning_tokens=sum(int(r.get('reasoning_tokens_subset') or 0) for r in calls),
                    billed_usd=round(billed, 6), cold_start_usd=round(billed + cold_extra, 6), no_cache_usd=round(pt * IN + ct * OUT, 6),
                    recall_task_chars=(next((c for k, c in rec if k == 'task'), '') if spec['memory'] else ''),
                    capture_status=receipt.get('status', '') if spec['memory'] else '',
                    capture_event_ids=len(receipt.get('event_ids') or []) if spec['memory'] else '',
                    capture_gate_s=round(cap['ended_at'] - cap['started_at'], 1) if cap and cap.get('ended_at') else '',
                    step_tests=g['step_tests'], step_passed=g['step_passed'], step_correct=int(g['step_passed'] == g['step_tests']),
                    cumulative_tests=g['tests'], cumulative_passed=g['passed'],
                    failed_ids=' '.join(x.split('::')[1] for x in g['failed_ids'])))
                for t in man['steps'][STEPS.index(s)]['cumulative_tests']:
                    test_rows.append(dict(arm=arm, round=rnd, run=name, graded_at=s, test=t.split('::')[1],
                                          passed=int(t not in g['failed_ids'])))
                if spec['memory'] and (R / 'memory' / s / 'recall.log').exists():
                    (raw / 'recall' / name).mkdir(parents=True, exist_ok=True)
                    shutil.copy(R / 'memory' / s / 'recall.log', raw / 'recall' / name / f'{s}-recall.log')
            mine = [r for r in step_rows if r['run'] == name]
            last = grades['S10']
            run_rows.append(dict(
                arm=arm, round=rnd, run=name, provider=prov, memory=int(spec['memory']), handoff=0,
                tenant=L.get('tenant') or '', started_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(L['started_at'])),
                final_tests=last['passed'], final_of=last['tests'],
                first_time_step_tests=sum(r['step_passed'] for r in mine), steps_fully_correct=sum(r['step_correct'] for r in mine),
                s05_migration_unrepaired=int('test_r03.py::test_new_database' in last['failed_ids']),
                time_format_unfixed=int('test_r02.py::test_clock_offset' in last['failed_ids']),
                inactive_selection_failed=int('test_r05.py::test_inactive_selection' in last['failed_ids']),
                failed_at_end=' '.join(x.split('::')[1] for x in last['failed_ids']),
                coding_min=round(sum(r['wall_s'] for r in mine) / 60, 2), calls=sum(r['calls'] for r in mine),
                agent_steps=sum(r['agent_steps'] for r in mine), compactions=sum(r['compactions'] for r in mine),
                peak_context=max(r['ctx_peak'] for r in mine),
                prompt_tokens=sum(r['prompt_tokens'] for r in mine), cached_tokens=sum(r['cached_tokens'] for r in mine),
                completion_tokens=sum(r['completion_tokens'] for r in mine), reasoning_tokens=sum(r['reasoning_tokens'] for r in mine),
                billed_usd=round(sum(r['billed_usd'] for r in mine), 4), cold_start_usd=round(sum(r['cold_start_usd'] for r in mine), 4),
                no_cache_usd=round(sum(r['no_cache_usd'] for r in mine), 4),
                billed_usd_wo_s01=round(sum(r['billed_usd'] for r in mine if r['step'] != 'S01'), 4),
                price_in_out_cached_per_m=f"{m['input_per_m']}/{m['output_per_m']}/{m['cached_per_m']}"))
    for fn, rows in (('runs.csv', run_rows), ('steps.csv', step_rows), ('tests.csv', test_rows)):
        with open(data / fn, 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    for s in man['steps'][:10]:   # agent-visible step prompts and contract files (no hidden test code)
        d = bench / 'steps' / s['id']; d.mkdir(parents=True, exist_ok=True)
        shutil.copy(PKG / 'host-only/steps' / s['id'] / 'prompt.md', d / 'prompt.md')
        for f in (PKG / 'host-only/steps' / s['id'] / 'spec').iterdir(): shutil.copy(f, d / f.name)
    with open(bench / 'hidden_test_map.csv', 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['step', 'requirement', 'part', 'prompt_chars', 'step_tests', 'cumulative_test_count'])
        for s in man['steps'][:10]:
            w.writerow([s['id'], s['task'], f"{s['part']}/{s['parts']}", s['prompt_chars'], ' '.join(t.split('::')[1] for t in s['tests']), len(s['cumulative_tests'])])
    stats = analyse(run_rows, step_rows)
    (data / 'stats.json').write_text(json.dumps(stats, indent=2) + '\n')
    return run_rows, step_rows, stats

# ---------- statistics (no scipy on this machine; standard formulas, same code as checkpoints 1 and 3) ----------
def betainc(a, b, x):
    if x <= 0: return 0.0
    if x >= 1: return 1.0
    lb = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1 - x)
    def cf(a, b, x):
        qab, qap, qam = a + b, a + 1, a - 1; c, d = 1.0, 1 - qab * x / qap
        d = 1 / (d if abs(d) > 1e-30 else 1e-30); h = d
        for m in range(1, 300):
            m2 = 2 * m; aa = m * (b - m) * x / ((qam + m2) * (a + m2))
            d = 1 + aa * d; d = 1 / (d if abs(d) > 1e-30 else 1e-30); c = 1 + aa / c; c = c if abs(c) > 1e-30 else 1e-30; h *= d * c
            aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
            d = 1 + aa * d; d = 1 / (d if abs(d) > 1e-30 else 1e-30); c = 1 + aa / c; c = c if abs(c) > 1e-30 else 1e-30; de = d * c; h *= de
            if abs(de - 1) < 1e-12: break
        return h
    return math.exp(lb) * cf(a, b, x) / a if x < (a + 1) / (a + b + 2) else 1 - math.exp(lb) * cf(b, a, 1 - x) / b

def t_p(t, df): return betainc(df / 2, 0.5, df / (df + t * t))  # two-sided
def t_q(df, p=0.975):
    lo, hi = 0.0, 50.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if 1 - t_p(mid, df) / 2 < p: lo = mid
        else: hi = mid
    return (lo + hi) / 2

def paired(a, b):
    d = [y - x for x, y in zip(a, b)]; n = len(d); m = S.mean(d); sd = S.stdev(d)
    t = m / (sd / math.sqrt(n)) if sd else float('inf'); q = t_q(n - 1)
    # exact two-sided sign-flip (Wilcoxon-type permutation) p on the differences
    obs = abs(sum(d)); cnt = sum(1 for s in itertools.product((1, -1), repeat=n) if abs(sum(x * y for x, y in zip(d, s))) >= obs - 1e-9)
    return dict(diffs=d, mean=m, sd=round(sd, 3), t=round(t, 3), df=n - 1, p_t=round(t_p(t, n - 1), 4) if sd else 0.0,
                ci95=[round(m - q * sd / math.sqrt(n), 2), round(m + q * sd / math.sqrt(n), 2)],
                p_permutation_exact=round(cnt / 2 ** n, 4), dz=round(m / sd, 2) if sd else None)

def welch(a, b):
    ma, mb, va, vb, na, nb = S.mean(a), S.mean(b), S.variance(a), S.variance(b), len(a), len(b)
    se = math.sqrt(va / na + vb / nb); t = (mb - ma) / se
    df = (va / na + vb / nb) ** 2 / ((va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1)); q = t_q(df)
    # exact permutation p over all splits
    pool = a + b; obs = abs(mb - ma); cnt = tot = 0
    for idx in itertools.combinations(range(len(pool)), nb):
        bb = [pool[i] for i in idx]; aa = [pool[i] for i in range(len(pool)) if i not in idx]
        tot += 1; cnt += abs(S.mean(bb) - S.mean(aa)) >= obs - 1e-9
    sp = math.sqrt(((na - 1) * va + (nb - 1) * vb) / (na + nb - 2))
    return dict(mean_a=ma, mean_b=mb, diff=round(mb - ma, 3), t=round(t, 3), df=round(df, 2), p_t=round(t_p(t, df), 4),
                ci95=[round(mb - ma - q * se, 2), round(mb - ma + q * se, 2)], p_permutation_exact=round(cnt / tot, 4), hedges_g=round((mb - ma) / sp, 2))

METRICS = ('final_tests', 'first_time_step_tests', 'steps_fully_correct', 'billed_usd', 'cold_start_usd', 'no_cache_usd',
           'coding_min', 'calls', 'agent_steps', 'prompt_tokens', 'cached_tokens', 'completion_tokens')

def analyse(runs, steps):
    by = lambda arm, k, rs: [r[k] for r in sorted(runs, key=lambda r: r['round']) if r['arm'] == arm and r['round'] in rs]
    out = {'rounds': ROUNDS, 'per_arm': {}, 'paired_effects': {},
           'per_round_final_tests': {}, 'step_correct_runs': {}, 'failed_at_end_runs': {}}
    for arm in ARMS:
        pa = out['per_arm'][arm] = {k: dict(values=by(arm, k, COUNTED), mean=round(S.mean(by(arm, k, COUNTED)), 4),
                                            sd=round(S.stdev(by(arm, k, COUNTED)), 4)) for k in METRICS}
        pa['median_final_tests'] = S.median(by(arm, 'final_tests', COUNTED))
        pa['perfect_21'] = sum(1 for v in by(arm, 'final_tests', COUNTED) if v == 21)
        for k in ('s05_migration_unrepaired', 'time_format_unfixed', 'inactive_selection_failed'): pa[k] = sum(by(arm, k, COUNTED))
        out['per_round_final_tests'][arm] = {str(r): by(arm, 'final_tests', [r])[0] for r in ROUNDS}
        sc = Counter(); fc = Counter()
        for r in steps:
            if r['arm'] == arm: sc[r['step']] += r['step_correct']
        for r in runs:
            if r['arm'] == arm: fc.update(r['failed_at_end'].split())
        out['step_correct_runs'][arm] = {s: sc[s] for s in STEPS}
        out['failed_at_end_runs'][arm] = dict(fc.most_common())
    for k in METRICS[:9]:
        out['paired_effects'][k] = {'memory (arm-2s) minus no memory (arm-1s)': paired(by('arm-1s', k, COUNTED), by('arm-2s', k, COUNTED))}
    d = [b - a for a, b in zip(by('arm-1s', 'final_tests', COUNTED), by('arm-2s', 'final_tests', COUNTED))]
    out['rounds_memory_won_lost_tied'] = [sum(x > 0 for x in d), sum(x < 0 for x in d), sum(x == 0 for x in d)]
    out['welch_final_tests'] = welch(by('arm-1s', 'final_tests', COUNTED), by('arm-2s', 'final_tests', COUNTED))
    return out

if __name__ == '__main__':
    runs, steps, stats = build()
    print(len(runs), 'runs,', len(steps), 'step rows')
    for a, v in stats['per_arm'].items():
        print(a, v['final_tests']['values'], 'mean', v['final_tests']['mean'], 'sd', v['final_tests']['sd'])
    x = stats['paired_effects']['final_tests']['memory (arm-2s) minus no memory (arm-1s)']
    print('final tests', x['diffs'], round(x['mean'], 2), x['ci95'], 't', x['t'], 'p', x['p_t'], 'perm', x['p_permutation_exact'])
