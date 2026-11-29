"""Phase 1 report (PLAN_prereqs.md P9): solve rate, cost/tokens/time per task and per resolved task,
outcome counts, and the medians that set the Phase 3 budget."""
from __future__ import annotations

import statistics
import json
from collections import Counter, defaultdict

from . import settings, store


def _median(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def _mean(values):
    values = [v for v in values if v is not None]
    return statistics.fmean(values) if values else None


def _fmt(value, digits=2, prefix=""):
    if value is None:
        return "–"
    return f"{prefix}{value:,.{digits}f}" if isinstance(value, float) else f"{prefix}{value:,}"


def tokens_total(r: dict) -> int:
    return sum((r.get(k) or 0) for k in ("tok_input", "tok_cache_read", "tok_cache_write", "tok_output", "tok_reasoning"))


def phasec() -> str:
    """Task-level interrupted-arm comparisons; continuation sessions are not separate trials."""
    rows = store.query("""select r.*, g.resolved from runs r left join grades g on g.run_id=r.run_id
                          where r.phase='c' order by r.run_id""")
    groups = defaultdict(dict)
    out = ["# Phase C — interrupted individual tasks", "",
           "10 main-session steps per session. At each stop both arms write a handoff in the same session; it opens",
           "the next session's prompt. Steps are task steps; handoff turns are listed separately and are included in",
           "USD and tokens. All session costs are summed. End-to-end time includes prebuild, startup, handoff and",
           "ingestion waits. Restart startup is a subset of execution time, not an additional charge.", "",
           "| Exercise | Task | Arm | Outcome | Resolved | Sessions | Splits | Steps | USD | Tokens | Execution min | End-to-end min | Ingest min | Restart startup min | Handoffs (missing/truncated/capped) | Handoff chars (max) | Handoff steps | Handoff USD |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for row in rows:
        meta = json.loads(row.get("summary_json") or "{}")
        exercise = meta.get("exercise", "unknown")
        groups[(exercise, row["instance_id"])][row["arm"]] = row
        out.append(f"| {exercise} | {row['instance_id']} | {row['arm']} | {row['outcome']} | "
                   f"{row['resolved'] if row['resolved'] is not None else 'ungraded'} | {meta.get('sessions', 0)} | "
                   f"{meta.get('splits', 0)} | {row.get('steps', 0)} | {_fmt(row.get('cost_usd'), 4)} | "
                   f"{tokens_total(row)} | {_fmt((row.get('agent_wall_ms') or 0)/60000)} | "
                   f"{_fmt((row.get('wall_ms') or 0)/60000)} | {_fmt(meta.get('ingest_wait_ms', 0)/60000)} | "
                   f"{_fmt(meta.get('restart_startup_ms', 0)/60000)} | "
                   f"{meta.get('handoffs_written', 0)} ({meta.get('handoffs_missing', 0)}/{meta.get('handoffs_truncated', 0)}/"
                   f"{meta.get('handoffs_capped', 0)}) | {meta.get('handoff_max_chars', 0)} | {meta.get('handoff_steps', 0)} | "
                   f"{_fmt(meta.get('handoff_cost_usd', 0), 4)} |")
    backends = sorted({f"{m.get('memory_host', '?')} {m.get('memory_backend', '?')}"
                       for m in (json.loads(r.get("summary_json") or "{}") for r in rows if r["arm"] == "memory")})
    if backends:
        out += [""] + _backend_lines(backends)[:1]
    out += ["", "## Task-matched ratios (memory / interrupted plain)", "",
            "Pairs with missing arms, harness errors or missing grades are excluded, not silently counted as wins.", "",
            "| Exercise | Task | Cost ratio | Token ratio | End-to-end ratio | Resolved difference |",
            "|---|---|---|---|---|---|"]
    for (exercise, instance_id), arms in sorted(groups.items()):
        plain, memory = arms.get("plain"), arms.get("memory")
        if not plain or not memory or any(r["outcome"] == "harness_error" or r["resolved"] is None for r in (plain, memory)):
            out.append(f"| {exercise} | {instance_id} | excluded | – | – | – |")
            continue
        def ratio(a, b):
            return _fmt(a / b, 3) if a is not None and b is not None and b > 0 else "undefined"
        out.append(f"| {exercise} | {instance_id} | {ratio(memory['cost_usd'], plain['cost_usd'])} | "
                   f"{ratio(tokens_total(memory), tokens_total(plain))} | {ratio(memory['wall_ms'], plain['wall_ms'])} | "
                   f"{memory['resolved'] - plain['resolved']} |")
    out += ["", "## Spend and solve rate", "",
            "Harness-error attempts remain in total spend; they are not counted as resolved.", "",
            "| Arm | Attempts | Graded | Resolved | Graded solve rate | Total USD | USD / resolved |",
            "|---|---|---|---|---|---|---|"]
    for arm in ("plain", "memory"):
        selected = [r for r in rows if r["arm"] == arm]
        graded = [r for r in selected if r["resolved"] is not None and r["outcome"] != "harness_error"]
        solved = sum(bool(r["resolved"]) for r in graded)
        spend = sum(r.get("cost_usd") or 0 for r in selected)
        rate = _fmt(solved / len(graded), 3) if graded else "undefined"
        out.append(f"| {arm} | {len(selected)} | {len(graded)} | {solved} | {rate} | {_fmt(spend, 4)} | "
                   f"{_fmt(spend/solved, 4) if solved else 'undefined'} |")
    text = "\n".join(out) + "\n"
    settings.RESULTS.mkdir(parents=True, exist_ok=True)
    (settings.RESULTS / "phasec_report.md").write_text(text)
    return text


def _ratio(a, b):
    return a / b if a is not None and b is not None and b > 0 else None


def _agent_ms(row: dict):
    return (json.loads(row.get("summary_json") or "{}").get("mainTurn") or {}).get("wallMs")


def _b_pairs() -> tuple[dict, list[dict], list[tuple[str, str, str]]]:
    """Frozen A baseline joined to each B task. Returns (freeze, pairs, exclusions)."""
    from . import baseline, run
    freeze = json.loads(baseline.path().read_text()) if baseline.path().exists() else None
    if freeze is None:
        return None, [], []
    a_rows = {r["run_id"]: r for r in store.query(
        "select r.*, g.resolved from runs r left join grades g on g.run_id=r.run_id where r.phase='p1'")}
    b_rows = store.query("select r.*, g.resolved from runs r left join grades g on g.run_id=r.run_id "
                         "where r.phase='b' order by r.run_id")
    pairs, excluded = [], []
    for b in b_rows:
        meta = json.loads(b.get("summary_json") or "{}")
        exercise, iid = meta.get("exercise", "unknown"), b["instance_id"]
        base = freeze["baselines"].get(iid)
        a = a_rows.get(base["run_id"]) if base else None
        if base is None:
            excluded.append((exercise, iid, f"no frozen A baseline ({freeze['missing'].get(iid, 'not a chain task')})"))
        elif a is None or a["resolved"] is None or int(a["resolved"]) != base["resolved"]:
            excluded.append((exercise, iid, "A record changed or regraded after the freeze"))
        elif meta.get("comparison_fingerprint") != freeze["fingerprint"]:
            excluded.append((exercise, iid, "B run used a different configuration"))
        elif b["outcome"] in run.INFRA_OUTCOMES:
            excluded.append((exercise, iid, f"B outcome {b['outcome']} (chain aborted; rerun with a new tenant)"))
        elif b["resolved"] is None:
            excluded.append((exercise, iid, "B run not graded"))
        else:
            pairs.append({"exercise": exercise, "chain": meta.get("chain_id"), "position": b["chain_position"],
                          "backend": f"{meta.get('memory_host', '?')} {meta.get('memory_backend', '?')}",
                          "a": a, "b": b, "recall": meta.get("recall") or {}, "ingest_ms": meta.get("ingestWaitMs", 0),
                          "capture_dropped": meta.get("capture_dropped")})
    return freeze, pairs, excluded


def _b_summary(label: str, pairs: list[dict]) -> str:
    if not pairs:
        return f"| {label} | 0 | – | – | – | – | – | – | – |"
    cost_a = sum(p["a"]["cost_usd"] or 0 for p in pairs)
    cost_b = sum(p["b"]["cost_usd"] or 0 for p in pairs)
    solved_a = sum(int(p["a"]["resolved"]) for p in pairs)
    solved_b = sum(int(p["b"]["resolved"]) for p in pairs)
    med = lambda f: _median([_ratio(f(p["b"]), f(p["a"])) for p in pairs])  # noqa: E731
    return (f"| {label} | {len(pairs)} | {_fmt(med(lambda r: r['cost_usd']), 3)} | {_fmt(_ratio(cost_b, cost_a), 3)} | "
            f"{_fmt(med(tokens_total), 3)} | {_fmt(med(_agent_ms), 3)} | {solved_a} → {solved_b} | "
            f"{_fmt(cost_a / solved_a if solved_a else None, 3, '$')} | {_fmt(cost_b / solved_b if solved_b else None, 3, '$')} |")


def _backend_lines(backends: list[str]) -> list[str]:
    if len(backends) == 1:
        return [f"Memory backend: `{backends[0]}`.", ""]
    listed = ", ".join(f"`{b}`" for b in backends)
    return [f"**Warning: this exercise used {len(backends)} memory backend versions ({listed}); "
            "a deploy happened during the run, so its chains are not comparable with each other.**", ""]


def phaseb() -> str:
    """Memory chains (B) against their frozen plain baselines (A), task by task."""
    freeze, pairs, excluded = _b_pairs()
    out = ["# Phase B — memory chains vs frozen Phase A baselines", ""]
    if freeze is None:
        out.append("Phase A is not frozen (`bench freeze-a`); nothing to compare.")
    else:
        out += [f"A frozen at {freeze.get('frozen_at')} (configuration {freeze['fingerprint'][:12]}). "
                "A and B ran at different times: wall time is the measure most affected by that.",
                "Ratios are memory / plain; < 1 means memory was cheaper or faster. Agent time excludes the "
                "post-session ingestion wait, which is reported separately. Timeouts count as unresolved at full cost.",
                "Position 1 has no predecessor memory and is reported apart from positions >= 2.", ""]
        header = ["| Group | Pairs | Median cost ratio | Total cost ratio | Median token ratio | Median agent-time ratio | "
                  "Resolved A → B | USD/resolved A | USD/resolved B |", "|---|---|---|---|---|---|---|---|---|"]
        for exercise in sorted({p["exercise"] for p in pairs}):
            mine = [p for p in pairs if p["exercise"] == exercise]
            later = [p for p in mine if p["position"] >= 2]
            out += [f"## Exercise {exercise}", ""]
            out += _backend_lines(sorted({p["backend"] for p in mine}))
            out += header
            out.append(_b_summary("all chains, positions >= 2", later))
            out.append(_b_summary("without langchain4j, positions >= 2", [p for p in later if p["chain"] != "langchain4j"]))
            for chain in sorted({p["chain"] for p in mine}):
                note = " (no shared files)" if chain == "langchain4j" else ""
                out.append(_b_summary(f"{chain}{note}, positions >= 2", [p for p in later if p["chain"] == chain]))
            out.append(_b_summary("position 1 (no predecessor memory)", [p for p in mine if p["position"] == 1]))
            out += ["", "| Chain | Pos | Task | A outcome | B outcome | Resolved A/B | USD A | USD B | Cost ratio | "
                    "Token ratio | Agent-time ratio | Recall injections | Recall chars | Ingest s | Other-chain mentions |",
                    "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
            for p in sorted(mine, key=lambda p: (p["chain"] or "", p["position"])):
                a, b, recall = p["a"], p["b"], p["recall"]
                out.append(f"| {p['chain']} | {p['position']} | {b['instance_id']} | {a['outcome']} | {b['outcome']} | "
                           f"{a['resolved']}/{b['resolved']} | {_fmt(a['cost_usd'], 3)} | {_fmt(b['cost_usd'], 3)} | "
                           f"{_fmt(_ratio(b['cost_usd'], a['cost_usd']), 3)} | {_fmt(_ratio(tokens_total(b), tokens_total(a)), 3)} | "
                           f"{_fmt(_ratio(_agent_ms(b), _agent_ms(a)), 3)} | {recall.get('injections', '–')} | "
                           f"{recall.get('chars', '–')} | {_fmt((p['ingest_ms'] or 0) / 1000, 0)} | "
                           f"{', '.join(recall.get('foreign_mentions') or []) or '–'} |")
            out.append("")
        dropped = [p for p in pairs if p["capture_dropped"]]
        out += ["## Memory not captured (plugin step limit)", "",
                "The pinned plugin drops a main session longer than its collector step limit: nothing from that task "
                "was stored, and later tasks in the chain got no memory from it. These tasks are graded and included "
                "above with the agent's own outcome; their ingest time is the gate timeout, not ingestion. The rule "
                "was added during exercise r01 (2026-11-16); chains that aborted on it before then were resumed.", ""]
        out += [f"- {p['exercise']} {p['chain']} pos {p['position']} {p['b']['instance_id']}: "
                f"{p['capture_dropped'].get('main_steps')} main steps > {p['capture_dropped'].get('limit')}"
                f"{' (reclassified after chain abort)' if p['capture_dropped'].get('reclassified_after_abort') else ''}"
                for p in dropped] or ["- none"]
        out += [""]
        out += ["## Excluded", "", "Excluded tasks are listed, never silently dropped or counted as wins.", ""]
        out += [f"- {exercise} {iid}: {why}" for exercise, iid, why in excluded] or ["- none"]
        spend = sum(r.get("cost_usd") or 0 for r in store.query("select cost_usd from runs where phase='b'"))
        out += ["", f"Total Phase B spend, including excluded and aborted attempts: ${spend:.3f}"]
    text = "\n".join(out) + "\n"
    settings.RESULTS.mkdir(parents=True, exist_ok=True)
    (settings.RESULTS / "phaseb_report.md").write_text(text)
    return text


def phase1(write: bool = True) -> str:
    rows = store.query("""select r.*, g.resolved, g.applied from runs r left join grades g on g.run_id = r.run_id
                          where r.phase = 'p1'""")
    by_repo: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_repo[r["repo"]].append(r)
    out = ["# Phase 1 report (no memory)", "",
           f"Model {settings.MODEL['providerID']}/{settings.MODEL['id']} ({settings.MODEL.get('variant')}, "
           f"OpenRouter provider {settings.OPENROUTER_PROVIDER}, {settings.OPENROUTER_QUANTIZATION}); "
           f"pricing in ${settings.PRICING['inputPerM']}/M, cached ${settings.PRICING['cachedPerM']}/M, "
           f"out ${settings.PRICING['outputPerM']}/M.", ""]
    out += ["## Summary by repo", "",
            "| Repo | Runs | Valid | Graded | Resolved | Solve rate | Cost/run | Cost/resolved | Tokens/run (median) | Steps/run (median) | Wall/run (median, s) |",
            "|---|---|---|---|---|---|---|---|---|---|---|"]
    budget_lines = []
    for repo, rs in sorted(by_repo.items()):
        valid = [r for r in rs if r["outcome"] != "harness_error"]
        graded = [r for r in valid if r["resolved"] is not None]
        resolved = [r for r in graded if r["resolved"]]
        cost = sum(r["cost_usd"] or 0 for r in valid)
        out.append(f"| {repo} | {len(rs)} | {len(valid)} | {len(graded)} | {len(resolved)} | "
                   f"{_fmt(len(resolved) / len(graded) * 100 if graded else None, 1)}% | "
                   f"{_fmt(cost / len(valid) if valid else None, 3, '$')} | "
                   f"{_fmt(cost / len(resolved) if resolved else None, 3, '$')} | "
                   f"{_fmt(_median([tokens_total(r) for r in valid]), 0)} | {_fmt(_median([r['steps'] for r in valid]), 1)} | "
                   f"{_fmt(_median([(r['wall_ms'] or 0) / 1000 for r in valid]), 0)} |")
        med_steps = _median([r["steps"] for r in resolved])
        med_tokens = _median([tokens_total(r) for r in resolved])
        if med_steps is not None:
            levels = ", ".join(f"{k}× = {round(med_steps * k)} steps / {round(med_tokens * k):,} tokens" for k in (0.33, 0.5, 1.0))
            budget_lines.append(f"- **{repo}**: median over resolved runs = {_fmt(float(med_steps), 1)} steps, "
                                f"{_fmt(float(med_tokens), 0)} tokens. Sweep levels: {levels}")
    out += ["", "## Outcomes", "", "| Repo | " + " | ".join(
        ["finished", "budget_split", "stalled_idle", "hard_timeout", "execution_failed", "harness_error"]) + " | human input blocked |",
        "|---|---|---|---|---|---|---|---|"]
    for repo, rs in sorted(by_repo.items()):
        c = Counter(r["outcome"] for r in rs)
        blocked = sum(1 for r in rs if (r["human_input_blocked"] or 0) > 0)
        out.append(f"| {repo} | " + " | ".join(str(c.get(k, 0)) for k in
                   ["finished", "budget_split", "stalled_idle", "hard_timeout", "execution_failed", "harness_error"]) + f" | {blocked} |")
    out += ["", "## Tokens and cost (per valid run, mean)", "",
            "| Repo | Input (uncached) | Cached input | Output | Reasoning | Cache-hit rate | Our cost | Host cost | Compactions |",
            "|---|---|---|---|---|---|---|---|---|"]
    for repo, rs in sorted(by_repo.items()):
        valid = [r for r in rs if r["outcome"] != "harness_error"]
        if not valid:
            continue
        cached = sum(r["tok_cache_read"] or 0 for r in valid)
        prompt = sum((r["tok_input"] or 0) + (r["tok_cache_read"] or 0) + (r["tok_cache_write"] or 0) for r in valid)
        out.append(f"| {repo} | {_fmt(_mean([r['tok_input'] for r in valid]), 0)} | {_fmt(_mean([r['tok_cache_read'] for r in valid]), 0)} | "
                   f"{_fmt(_mean([r['tok_output'] for r in valid]), 0)} | {_fmt(_mean([r['tok_reasoning'] for r in valid]), 0)} | "
                   f"{_fmt(cached / prompt * 100 if prompt else None, 1)}% | {_fmt(_mean([r['cost_usd'] for r in valid]), 3, '$')} | "
                   f"{_fmt(_mean([r['host_cost_usd'] for r in valid]), 3, '$')} | {sum(r['compactions'] or 0 for r in valid)} |")
    out += ["", "## Inputs for the Phase 3 budget", ""] + (budget_lines or ["- no resolved runs yet"])
    flagged_note = settings.PROBE_RESULTS
    if flagged_note.exists():
        import json
        flagged = [json.loads(l)["instance_id"] for l in flagged_note.read_text().splitlines() if json.loads(l).get("flagged")]
        out += ["", f"## Contamination probe", "", f"{len(flagged)} flagged task(s): " + (", ".join(flagged) or "none")]
    text = "\n".join(out) + "\n"
    if write:
        settings.RESULTS.mkdir(parents=True, exist_ok=True)
        (settings.RESULTS / "phase1_report.md").write_text(text)
    return text
