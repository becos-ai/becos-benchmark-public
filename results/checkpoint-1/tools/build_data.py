#!/usr/bin/env python3
"""Build the checkpoint-1 data pack from the raw run directories (read-only on the runs).

Usage (from this folder's parent):  python3 tools/build_data.py
Writes data/*.csv, data/stats.json, raw/ (handoffs, recall injections) and benchmark/ (agent-visible
step prompts and contract files, hidden-test map). Nothing here talks to a network or a model.
"""
import os
import csv, json, math, re, shutil, statistics as S, itertools
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
# Raw run directories and the prepared task package are not part of this repository; point these at your copies.
RUNS = Path(os.environ.get('MOBILITY_RUNS', 'runs-mobility-first10'))
PKG = Path(os.environ.get('MOBILITY_PACKAGE', 'package'))
STEPS = [f'S{i:02}' for i in range(1, 11)]

ARMS = {
    'arm-1':  dict(memory=False, handoff=False, label='single session, no memory',
                   runs=[(r, f'small-ds-arm-1-2026-11-21-v{r}') for r in range(1, 6)]),
    'arm-2b': dict(memory=True, handoff=False, label='single session + becos memory',
                   runs=[(r, f'small-ds-arm-2b-2026-11-21-v{r}') for r in range(1, 6)]),
    'arm-1h': dict(memory=False, handoff=True, label='fresh session per step + handoff, no memory',
                   runs=[(r, f'small-ho-arm-1h-2026-11-21-v{v}') for r, v in zip(range(1, 6), (1, 2, 3, 4, 9))]),
    'arm-2c': dict(memory=True, handoff=True, label='fresh session per step + handoff + becos memory',
                   runs=[(r, f'small-ho-arm-2c-2026-11-21-v{v}') for r, v in zip(range(1, 6), (1, 2, 3, 4, 9))]),
}

def jl(p): return [json.loads(x) for x in open(p) if x.strip()]

def recall_sizes(path):
    """[(kind, chars or 0)] for each primary recall in a step's recall.log; kind = task|handoff."""
    out = []
    if not path.exists(): return out
    for line in open(path, errors='replace'):
        m = re.search(r'mode=primary\s+(inject\s+(\d+)c|empty)\s+prompt=\'(.{0,30})', line)
        if not m: continue
        kind = 'handoff' if m.group(3).startswith('This session is ending') else 'task'
        out.append((kind, int(m.group(2)) if m.group(2) else 0, line))
    return out

def build():
    data = HERE / 'data'; raw = HERE / 'raw'; bench = HERE / 'benchmark'
    for d in (data, raw, bench): d.mkdir(parents=True, exist_ok=True)
    run_rows, step_rows, test_rows = [], [], []
    for arm, spec in ARMS.items():
        for rnd, name in spec['runs']:
            R = RUNS / name
            L = json.load(open(R / 'launch.json'))
            m = L['model']; prov = m['pin']['order'][0].split('/')[0]
            IN, CA, OUT = (float(m[k]) * 1e-6 for k in ('input_per_m', 'cached_per_m', 'output_per_m'))
            rows = jl(R / 'gateway-state/gateway.jsonl')
            st = [r for r in rows if r['type'] == 'request_settled']
            ended = {r['task_id']: r for r in rows if r['type'] == 'task_ended'}
            grades = {s: json.load(open(R / 'grades' / s / 'result.json')) for s in STEPS}
            run_cold = 0.0
            for s in STEPS:
                calls = [r for r in st if r['task_id'] == s]
                hcalls = [r for r in st if r['task_id'] == s + '-handoff']
                o = json.load(open(R / 'out' / f'{s}.json'))
                ho = json.load(open(R / 'out' / f'{s}-handoff.json')) if (R / 'out' / f'{s}-handoff.json').exists() else None
                cap = json.load(open(R / 'memory' / s / 'capture.json')) if (R / 'memory' / s / 'capture.json').exists() else None
                rec = recall_sizes(R / 'memory' / s / 'recall.log')
                g = grades[s]
                pt = sum(r['prompt_tokens'] for r in calls + hcalls); ca = sum(r['cached_tokens_subset'] for r in calls + hcalls)
                ct = sum(r['completion_tokens'] for r in calls + hcalls)
                billed = sum(float(r.get('provider_billed_usd') or 0) for r in calls + hcalls)
                cold_extra = (calls[0]['cached_tokens_subset'] * (IN - CA)) if calls else 0.0
                run_cold += cold_extra
                e = ended[s]
                step_rows.append(dict(
                    arm=arm, round=rnd, run=name, provider=prov, step=s, requirement=g['requirement'], part=f"{g['part']}/{g['parts']}",
                    outcome=o['outcome'], wall_s=round(e['wall_seconds'], 1),
                    calls=len(calls), agent_steps=o['metrics']['steps'], tool_calls=sum(o['metrics']['toolCalls'].values()),
                    tool_failures=o['metrics']['toolFailures'], compactions=o['metrics']['compactions'], retries=o['metrics']['retries'],
                    ctx_start=e['context']['start'], ctx_peak=e['context']['peak'], ctx_end=e['context']['end'],
                    prompt_tokens=pt, cached_tokens=ca, uncached_tokens=pt - ca, completion_tokens=ct,
                    reasoning_tokens=sum(int(r.get('reasoning_tokens_subset') or 0) for r in calls + hcalls),
                    billed_usd=round(billed, 6), cold_start_usd=round(billed + cold_extra, 6), no_cache_usd=round(pt * IN + ct * OUT, 6),
                    handoff_wall_s=round(ended[s + '-handoff']['wall_seconds'], 1) if s + '-handoff' in ended else '',
                    handoff_usd=round(sum(float(r.get('provider_billed_usd') or 0) for r in hcalls), 6) if hcalls else '',
                    handoff_chars=ho.get('handoffChars', '') if ho else '', handoff_truncated=ho.get('handoffTruncated', '') if ho else '',
                    recall_task_chars=next((c for k, c, _ in rec if k == 'task'), '') if spec['memory'] else '',
                    recall_handoff_chars=next((c for k, c, _ in rec if k == 'handoff'), '') if spec['memory'] and spec['handoff'] else '',
                    capture_status=(cap or {}).get('status', ''), capture_gate_s=round(cap['ended_at'] - cap['started_at'], 1) if cap else '',
                    step_tests=g['step_tests'], step_passed=g['step_passed'], step_correct=int(g['step_passed'] == g['step_tests']),
                    cumulative_tests=g['tests'], cumulative_passed=g['passed'],
                    failed_ids=' '.join(x.split('::')[1] for x in g['failed_ids'])))
                for t in json.load(open(PKG / 'manifest.json'))['steps'][STEPS.index(s)]['cumulative_tests']:
                    test_rows.append(dict(arm=arm, round=rnd, run=name, graded_at=s, test=t, passed=int(t not in g['failed_ids'])))
                # raw text: handoffs and recall injections (agent-visible content only)
                if spec['handoff'] and (R / 'out' / f'{s}-handoff.md').exists():
                    (raw / 'handoffs' / name).mkdir(parents=True, exist_ok=True)
                    shutil.copy(R / 'out' / f'{s}-handoff.md', raw / 'handoffs' / name / f'{s}-handoff.md')
                if spec['memory'] and (R / 'memory' / s / 'recall.log').exists():
                    (raw / 'recall' / name).mkdir(parents=True, exist_ok=True)
                    shutil.copy(R / 'memory' / s / 'recall.log', raw / 'recall' / name / f'{s}-recall.log')
            mine = [r for r in step_rows if r['run'] == name]
            run_rows.append(dict(
                arm=arm, round=rnd, run=name, provider=prov, memory=int(spec['memory']), handoff=int(spec['handoff']),
                tenant=L.get('tenant') or '', started_utc=__import__('time').strftime('%Y-%m-%dT%H:%M:%SZ', __import__('time').gmtime(L['started_at'])),
                final_tests=grades['S10']['passed'], final_of=grades['S10']['tests'],
                first_time_step_tests=sum(r['step_passed'] for r in mine), steps_fully_correct=sum(r['step_correct'] for r in mine),
                s05_migration_unrepaired=int('test_r03.py::test_new_database' in grades['S10']['failed_ids']),
                time_format_unfixed=int('test_r02.py::test_clock_offset' in grades['S10']['failed_ids']),
                failed_at_end=' '.join(x.split('::')[1] for x in grades['S10']['failed_ids']),
                coding_min=round(sum(r['wall_s'] for r in mine) / 60, 2),
                handoff_min=round(sum(float(r['handoff_wall_s'] or 0) for r in mine) / 60, 2),
                calls=sum(r['calls'] for r in mine) + sum(1 for c in st if c['task_id'].endswith('-handoff')),
                compactions=sum(r['compactions'] for r in mine), peak_context=max(r['ctx_peak'] for r in mine),
                prompt_tokens=sum(r['prompt_tokens'] for r in mine), cached_tokens=sum(r['cached_tokens'] for r in mine),
                completion_tokens=sum(r['completion_tokens'] for r in mine), reasoning_tokens=sum(r['reasoning_tokens'] for r in mine),
                billed_usd=round(sum(r['billed_usd'] for r in mine), 4), cold_start_usd=round(sum(r['cold_start_usd'] for r in mine), 4),
                no_cache_usd=round(sum(r['no_cache_usd'] for r in mine), 4),
                billed_usd_wo_s01=round(sum(r['billed_usd'] for r in mine if r['step'] != 'S01'), 4),
                price_in_out_cached_per_m=f"{m['input_per_m']}/{m['output_per_m']}/{m['cached_per_m']}"))
    for fn, rows in (('runs.csv', run_rows), ('steps.csv', step_rows), ('tests.csv', test_rows)):
        with open(data / fn, 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
    # benchmark material visible to the agent, plus the hidden-test-to-step map (names only, no test code)
    man = json.load(open(PKG / 'manifest.json'))
    for s in man['steps'][:10]:
        d = bench / 'steps' / s['id']; d.mkdir(parents=True, exist_ok=True)
        shutil.copy(PKG / 'host-only/steps' / s['id'] / 'prompt.md', d / 'prompt.md')
        for f in (PKG / 'host-only/steps' / s['id'] / 'spec').iterdir(): shutil.copy(f, d / f.name)
    with open(bench / 'hidden_test_map.csv', 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['step', 'requirement', 'part', 'prompt_chars', 'step_tests', 'cumulative_test_count'])
        for s in man['steps'][:10]:
            w.writerow([s['id'], s['task'], f"{s['part']}/{s['parts']}", s['prompt_chars'], ' '.join(t.split('::')[1] for t in s['tests']), len(s['cumulative_tests'])])
    stats = analyse(run_rows)
    (data / 'stats.json').write_text(json.dumps(stats, indent=2) + '\n')
    return run_rows, step_rows, stats

# ---------- statistics (no scipy on this machine; standard formulas) ----------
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

def analyse(runs):
    by = lambda arm, k, rounds=(1, 2, 3, 4, 5): [r[k] for r in sorted(runs, key=lambda r: r['round']) if r['arm'] == arm and r['round'] in rounds]
    out = {'per_arm': {}, 'paired_memory_effect': {}, 'unpaired_handoff_effect': {}, 'factorial_marginal_means': {}, 'sensitivity_coreweave_only': {}}
    metrics = ('final_tests', 'first_time_step_tests', 'steps_fully_correct', 'billed_usd', 'cold_start_usd', 'no_cache_usd', 'coding_min', 'calls', 'prompt_tokens', 'completion_tokens')
    for arm in ARMS:
        out['per_arm'][arm] = {k: dict(values=by(arm, k), mean=round(S.mean(by(arm, k)), 4), sd=round(S.stdev(by(arm, k)), 4)) for k in metrics}
        out['per_arm'][arm]['s05_migration_unrepaired'] = sum(by(arm, 's05_migration_unrepaired'))
        out['per_arm'][arm]['time_format_unfixed'] = sum(by(arm, 'time_format_unfixed'))
        out['per_arm'][arm]['perfect_21'] = sum(1 for v in by(arm, 'final_tests') if v == 21)
    for k in ('final_tests', 'first_time_step_tests', 'billed_usd', 'cold_start_usd', 'coding_min', 'calls'):
        out['paired_memory_effect'][k] = {'arm-2b minus arm-1 (no handoff)': paired(by('arm-1', k), by('arm-2b', k)),
                                          'arm-2c minus arm-1h (with handoff)': paired(by('arm-1h', k), by('arm-2c', k))}
        out['unpaired_handoff_effect'][k] = {'arm-1h vs arm-1 (no memory)': welch(by('arm-1', k), by('arm-1h', k)),
                                             'arm-2c vs arm-2b (with memory)': welch(by('arm-2b', k), by('arm-2c', k))}
    f = {a: S.mean(by(a, 'final_tests')) for a in ARMS}
    out['factorial_marginal_means'] = dict(cells=f, memory_main_effect=round(((f['arm-2b'] - f['arm-1']) + (f['arm-2c'] - f['arm-1h'])) / 2, 3),
        handoff_main_effect=round(((f['arm-1h'] - f['arm-1']) + (f['arm-2c'] - f['arm-2b'])) / 2, 3),
        interaction=round((f['arm-2c'] - f['arm-1h']) - (f['arm-2b'] - f['arm-1']), 3),
        note='Descriptive only: the handoff arms were not run side by side with arm-1/arm-2b, so only within-design memory effects are paired.')
    cw = (1, 2, 3, 4)
    out['sensitivity_coreweave_only'] = {
        'arm-2c minus arm-1h, rounds 1-4': paired(by('arm-1h', 'final_tests', cw), by('arm-2c', 'final_tests', cw)),
        'arm-1h vs arm-1 (CW only)': welch(by('arm-1', 'final_tests'), by('arm-1h', 'final_tests', cw)),
        'arm-2c vs arm-2b (CW only)': welch(by('arm-2b', 'final_tests'), by('arm-2c', 'final_tests', cw))}
    return out

if __name__ == '__main__':
    runs, steps, stats = build()
    print(len(runs), 'runs,', len(steps), 'step rows')
    print(json.dumps(stats['per_arm'], indent=0)[:3000])
    print(json.dumps({k: {kk: {x: vv[x] for x in ('mean', 'ci95', 't', 'p_t', 'p_permutation_exact', 'diffs') if x in vv} for kk, vv in v.items()} for k, v in stats['paired_memory_effect'].items()}, indent=0))
    print(json.dumps({k: {kk: {x: vv[x] for x in ('diff', 'ci95', 'p_t', 'p_permutation_exact', 'hedges_g')} for kk, vv in v.items()} for k, v in stats['unpaired_handoff_effect'].items()}, indent=0))
    print(json.dumps(stats['factorial_marginal_means']), json.dumps(stats['sensitivity_coreweave_only'])[:1500])
