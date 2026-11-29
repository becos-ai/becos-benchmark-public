"""Freeze the Phase A baselines that Phase B is compared against (docs/PLAN.md §5).

`bench freeze-a` records, for every chain task, which A run is its baseline, its grade, the task's
base commit and the configuration fingerprint those runs used. It is written once, after A has been
run and graded and before any B run, so no baseline can be chosen after seeing B results. Phase B
refuses to start without it, or when the current configuration differs from it.
"""
from __future__ import annotations

import json
import time

from . import run, settings, store
from .tasks import load_manifest

FREEZE_NAME = "phase_a_freeze.json"


def path():
    return settings.RESULTS / FREEZE_NAME


def chain_entries() -> list[dict]:
    return [e for e in load_manifest() if e.get("kind") == "chain"]


def collect() -> dict:
    """Current A state for every chain task: a valid baseline or the reason it is missing."""
    fingerprint = run.comparison_fingerprint()
    rows = {r["run_id"]: r for r in store.query(
        "select r.run_id, r.outcome, r.summary_json, g.resolved from runs r "
        "left join grades g on g.run_id = r.run_id where r.phase = 'p1'")}
    baselines, missing = {}, {}
    for entry in chain_entries():
        run_id = f"p1-nomem-{entry['instance_id']}-r1"
        row = rows.get(run_id)
        if row is None:
            missing[entry["instance_id"]] = "no A run"
        elif row["outcome"] in run.INFRA_OUTCOMES:
            missing[entry["instance_id"]] = f"A outcome {row['outcome']} (rerun it)"
        elif row["resolved"] is None:
            missing[entry["instance_id"]] = "A run not graded"
        elif json.loads(row["summary_json"] or "{}").get("comparison_fingerprint") != fingerprint:
            missing[entry["instance_id"]] = "A run used a different configuration or bundle"
        else:
            baselines[entry["instance_id"]] = {"run_id": run_id, "base_commit": entry["base_commit"],
                                               "chain_id": entry["chain_id"], "outcome": row["outcome"],
                                               "resolved": int(row["resolved"])}
    return {"fingerprint": fingerprint, "baselines": baselines, "missing": missing}


def freeze(allow_missing: bool = False) -> dict:
    state = collect()
    if state["missing"] and not allow_missing:
        lines = "\n".join(f"  {iid}: {why}" for iid, why in sorted(state["missing"].items()))
        raise ValueError(f"{len(state['missing'])} chain tasks have no valid A baseline:\n{lines}\n"
                         "repair them, or pass --allow-missing to freeze them as excluded")
    target = path()
    if target.exists():
        existing = json.loads(target.read_text())
        if {k: existing.get(k) for k in state} == state:
            return existing   # idempotent
        raise ValueError(f"{target} already exists with different content; Phase A is frozen. "
                         "Delete it deliberately only before any B run of this exercise.")
    state["frozen_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    settings.RESULTS.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(state, indent=2))
    return state


def load() -> dict:
    """The freeze, checked against the current configuration (B must not run on a different one)."""
    if not path().exists():
        raise ValueError("Phase A is not frozen: run and grade Phase A, then `bench freeze-a`")
    state = json.loads(path().read_text())
    if state["fingerprint"] != run.comparison_fingerprint():
        raise ValueError("configuration or bundle changed since Phase A was frozen; B would not be comparable")
    return state
