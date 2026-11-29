"""Phase B: one memory-only chain per invocation (docs/PLAN.md §5).

`bench run phaseb --chain sqlglot --exercise r01 --tenant-id ... --memory-token-env ...` runs the
chain's tasks one at a time in `created_at` order, each in a fresh container and session at its own
base commit, all writing to and recalling from ONE fresh tenant. Each task is compared later with its
frozen Phase A baseline; no plain chain is rerun.

- A timeout, stall or unresolved task does not stop the chain: its full cost counts, the next task runs.
- An infrastructure outcome (run.INFRA_OUTCOMES), a missing capture/ingestion receipt, or recall
  injected into the chain's FIRST task (the tenant was not empty) aborts the chain. Rerun it under a
  new exercise label with a new tenant; the frozen A baselines are reused unchanged.
- Restart resumes after the last confirmed task. A task left "running" by a crash is uncertain (its
  memory may or may not have been ingested), so the chain refuses to continue in that tenant.
- Exception (memory.capture_dropped): the pinned plugin drops a main session longer than its collector
  step limit, so the gate times out although the agent finished. That task is graded with the agent's
  own outcome, flagged `capture_dropped`, and the chain continues: later tasks get exactly the memory
  the product stored. A chain that aborted on such a task under older harness code is continued with
  `--resume-capture-dropped`, which re-checks the stored run and refuses anything else.
- Five chains run concurrently as five invocations, each with its own tenant and token variable.
"""
from __future__ import annotations

import json
import os
import time

from . import baseline, memory, network, run, settings, store
from .tasks import load_manifest

ARM = "b-memory"


def run_id(exercise: str, instance_id: str) -> str:
    return f"b-memory-{exercise}-{instance_id}"


def unit(exercise: str, chain_id: str) -> str:
    """The memory unit a tenant is bound to: one chain within one exercise run."""
    return f"b-{exercise}-{chain_id}"


def chain_tasks(chain_id: str) -> list[dict]:
    entries = sorted((e for e in load_manifest() if e.get("kind") == "chain" and e.get("chain_id") == chain_id),
                     key=lambda e: e["chain_position"])
    if not entries:
        known = sorted({e["chain_id"] for e in load_manifest() if e.get("kind") == "chain"})
        raise ValueError(f"unknown chain {chain_id!r}; known: {', '.join(known)}")
    if [e["chain_position"] for e in entries] != list(range(1, len(entries) + 1)):
        raise ValueError("chain positions are not 1..N; rebuild the manifest")
    if any(a["created_at"] > b["created_at"] for a, b in zip(entries, entries[1:])):
        raise ValueError("chain is not in created_at order; rebuild the manifest")
    return entries


def _save(path, state: dict) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, indent=2))
    temp.replace(path)


def abort_check(exercise: str, chain_id: str) -> str:
    """Read-only: whether this chain's abort qualifies for --resume-capture-dropped, and why."""
    path = settings.RUNS / unit(exercise, chain_id) / "chain.json"
    if not path.exists():
        return f"{chain_id}: no chain journal"
    journal = json.loads(path.read_text())
    if not journal.get("aborted"):
        return f"{chain_id}: not aborted"
    try:
        iid, _, _, outcome = _capture_dropped_abort(journal, exercise)
    except ValueError as error:
        return f"{chain_id}: NOT eligible: {error}"
    return f"{chain_id}: eligible: {iid} reclassifies as {outcome}; resume continues after it in the same tenant"


def _capture_dropped_abort(journal: dict, exercise: str) -> tuple[str, dict, dict, str]:
    running = [iid for iid, state in journal["tasks"].items() if state == "running"]
    if len(running) != 1 or not str(journal.get("aborted") or "").startswith(running[0] + ":"):
        raise ValueError("the chain did not abort on exactly one task; cannot resume it")
    iid = running[0]
    rows = store.query("select * from runs where run_id=?", run_id(exercise, iid))
    if not rows:
        raise ValueError(f"{iid}: no stored run; cannot resume")
    row = rows[0]
    meta = json.loads(row.get("summary_json") or "{}")
    outcome = memory.capture_dropped(meta) if row["outcome"] == "harness_error" else None
    if not outcome:
        raise ValueError(f"{iid}: the abort was not the plugin step-limit drop "
                         f"(outcome {row['outcome']}, main steps {(meta.get('mainTurn') or {}).get('steps')}); "
                         "rerun the chain with a new exercise label and tenant")
    if not (settings.RUNS / row["run_id"] / "model.patch").exists():
        raise ValueError(f"{iid}: model.patch is missing; the task cannot be graded, so it cannot be resumed")
    return iid, row, meta, outcome


def resume_capture_dropped(journal: dict, exercise: str) -> str:
    """Reclassify the task that aborted the chain, if and only if the abort was the plugin dropping an
    over-long main session (memory.capture_dropped on the STORED run). Updates the run row and the
    journal; returns the instance id. Anything else raises: such chains still need a new tenant."""
    iid, row, meta, outcome = _capture_dropped_abort(journal, exercise)
    meta["capture_dropped"] = {**memory.capture_dropped_record(meta, outcome), "reclassified_after_abort": True}
    row["outcome"] = outcome
    row["notes"] = (f"capture dropped: plugin step limit ({meta['capture_dropped']['main_steps']} > "
                    f"{memory.PLUGIN_COLLECTOR_STEP_LIMIT}); reclassified after chain abort\n" + (row.get("notes") or ""))[:4000]
    row["summary_json"] = json.dumps(meta)
    store.upsert("runs", row)
    journal["tasks"][iid] = "done"
    journal.setdefault("resumed", []).append({"task": iid, "aborted": journal["aborted"], "at": time.time(),
                                              "reason": "capture_dropped", "agent_outcome": outcome})
    journal["aborted"] = None
    return iid


def run_chain(chain_id: str, exercise: str, tenant_id: str, token_env: str,
              stop_after: int | None = None, resume_capture_dropped_abort: bool = False) -> list[dict]:
    """Run (or resume) the chain. `stop_after N` stops after position N, e.g. for a two-task trial;
    rerunning the same command without it continues the chain in the same tenant.
    `resume_capture_dropped_abort` continues a chain whose abort was the plugin step-limit drop."""
    memory.validate_exercise(exercise)
    memory.validate_memory(token_env, tenant_id)
    backend = memory.backend_identity()
    if not os.environ.get(settings.API_KEY_ENV):
        raise ValueError(f"{settings.API_KEY_ENV} is not set")
    memory.require_gate_in_bundle()
    frozen = baseline.load()
    entries = chain_tasks(chain_id)
    for entry in entries:
        base = frozen["baselines"].get(entry["instance_id"])
        if base and base["base_commit"] != entry["base_commit"]:
            raise ValueError(f"{entry['instance_id']}: base commit differs from the frozen A baseline")

    key = unit(exercise, chain_id)
    store.claim_tenant(tenant_id, key)   # one tenant per chain per exercise, never reused
    chain_dir = settings.RUNS / key
    chain_dir.mkdir(parents=True, exist_ok=True)
    journal_path = chain_dir / "chain.json"
    if journal_path.exists():
        journal = json.loads(journal_path.read_text())
        if journal["tenant_id"] != tenant_id or journal["fingerprint"] != frozen["fingerprint"]:
            raise ValueError("chain journal belongs to another tenant or configuration")
        if journal.get("backend") != backend:
            raise ValueError(f"memory backend changed mid-chain ({journal.get('backend')} -> {backend}); "
                             "rerun the chain with a new exercise label and tenant")
        if journal.get("aborted"):
            if not resume_capture_dropped_abort:
                raise ValueError(f"chain aborted ({journal['aborted']}); rerun with a new exercise label and tenant "
                                 "(or --resume-capture-dropped if the plugin dropped an over-long session)")
            iid = resume_capture_dropped(journal, exercise)
            _save(journal_path, journal)
            print(f"{run_id(exercise, iid)}: reclassified as capture_dropped; continuing the chain")
        elif resume_capture_dropped_abort:
            raise ValueError("--resume-capture-dropped: this chain did not abort")
        if any(state == "running" for state in journal["tasks"].values()):
            raise ValueError("a task was left running (uncertain memory); rerun with a new exercise label and tenant")
    else:
        if resume_capture_dropped_abort:
            raise ValueError("--resume-capture-dropped: no chain journal for this exercise and chain")
        journal = {"chain_id": chain_id, "exercise": exercise, "tenant_id": tenant_id,
                   "fingerprint": frozen["fingerprint"], "backend": backend, "tasks": {}, "aborted": None}
        _save(journal_path, journal)

    network.up()
    rows = []
    for entry in entries:
        iid = entry["instance_id"]
        if stop_after is not None and entry["chain_position"] > stop_after:
            break
        if journal["tasks"].get(iid) == "done":
            continue
        journal["tasks"][iid] = "running"
        _save(journal_path, journal)   # before the run: a crash leaves the task visibly uncertain
        row = run.run_one(entry, ARM, 1, run_id=run_id(exercise, iid), token_env=token_env,
                          extra_summary={"exercise": exercise, "chain_id": chain_id, "tenant_id": tenant_id, **backend,
                                         "a_baseline": (frozen["baselines"].get(iid) or {}).get("run_id")})
        rows.append(row)
        meta = json.loads(row.get("summary_json") or "{}")
        recall = meta.get("recall") or {}
        reason = None
        if row["outcome"] in run.INFRA_OUTCOMES:
            reason = f"{iid}: {row['outcome']}"
        elif entry["chain_position"] == 1 and recall.get("injections"):
            reason = f"{iid}: recall injected into the first task, so the tenant was not empty"
        if reason:
            journal["aborted"] = reason
            _save(journal_path, journal)
            print(f"chain {chain_id} aborted: {reason}")
            break
        if recall.get("foreign_mentions"):
            print(f"warning: {iid} recall mentions other chains: {', '.join(recall['foreign_mentions'])}")
        journal["tasks"][iid] = "done"
        _save(journal_path, journal)
        dropped = " CAPTURE_DROPPED (plugin step limit; no memory from this task)" if meta.get("capture_dropped") else ""
        print(f"{row['run_id']}: {row['outcome']} steps={row.get('steps')} cost=${(row.get('cost_usd') or 0):.3f} "
              f"recall={recall.get('injections', 0)}x/{recall.get('chars', 0)}c{dropped}")
    return rows
