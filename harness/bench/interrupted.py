"""Phase C: two interrupted arms, 10 main-session steps per fresh session.

The container/working tree belongs to the task, not the session. Checkpoint-only resume is allowed;
an unknown in-flight result is never replayed into a used memory tenant. No live calls in tests.

At each budget stop both arms get the same handoff turn in the same session (HANDOFF_PROMPT). Its
reply opens the next session's prompt. Its steps do not count toward the next session's budget or
the task's 60-minute execution allowance; its cost and tokens are included in the task totals and
also reported separately. In the memory arm the capture gate runs after the handoff turn.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import time

from . import docker, network, run, settings, store
from .memory import MEMORY_ENV, validate_memory  # noqa: F401 (re-exported for callers/tests)
from . import memory
from .tasks import load_manifest

STEPS = 10
CONTINUE = "\n\nThe previous session was interrupted. Continue the task from the current working tree."
HANDOFF_PROMPT = (
    "Your work on this task is being interrupted now. Create a handoff for a fresh agent that will continue "
    "this task in the same working tree. Preserve only information necessary to continue this task. Include "
    "objective, current state, decisions and their reasoning, relevant data, constraints, failed approaches "
    "that must not be repeated, open questions, and exact next steps. Remove conversational history, "
    "repetition, obsolete ideas, and explanations a fresh agent can reconstruct. Make it dense and "
    "token-efficient, at most 1,500 tokens. Do not call any tools and do not change any files: write the "
    "handoff from what you already know, as your whole reply.")
HANDOFF_INTRO = "\n\nHandoff written at the end of the previous session:\n\n"
# Fixed size: ~1,500 tokens requested; anything past this many characters is cut before injection.
HANDOFF_MAX_CHARS = 8_000
HANDOFF_TRUNCATED = "\n[handoff truncated]"
# The handoff needs one step; a model that keeps calling tools is stopped after this many.
HANDOFF_MAX_STEPS = 3
WRAPUP_TIMEOUT_S = 15 * 60
HANDOFF_FIELDS = {"handoff_steps": "steps", "handoff_cost_usd": "costUSD", "handoff_wall_ms": "wallMs"}
SUM_FIELDS = {"steps": "steps", "failed_steps": "failedSteps", "cost_usd": "costUSD",
              "host_cost_usd": "hostCostUSD", "compactions": "compactions", "retries": "retries"}
TOKEN_FIELDS = {"tok_input": "input", "tok_cache_read": "cacheRead", "tok_cache_write": "cacheWrite",
                "tok_output": "output", "tok_reasoning": "reasoning"}


def aggregate(summaries: list[dict]) -> dict:
    row = {dest: sum(s.get("metrics", {}).get(src, 0) for s in summaries)
           for dest, src in SUM_FIELDS.items()}
    # Task steps exclude handoff turns (handoff_steps); cost and tokens include them.
    row["steps"] = sum(s.get("mainTurn", {}).get("steps", s.get("metrics", {}).get("steps", 0)) for s in summaries)
    row.update({dest: sum(s.get("metrics", {}).get("tokens", {}).get(src, 0) for s in summaries)
                for dest, src in TOKEN_FIELDS.items()})
    row["max_prompt_tokens"] = max((s.get("metrics", {}).get("maxPromptTokens", 0) for s in summaries), default=0)
    row["human_input_blocked"] = sum(s.get("humanInputBlocked", 0) for s in summaries)
    row["agent_wall_ms"] = sum(s.get("executionMs", 0) for s in summaries)
    return row


def handoff_stats(summaries: list[dict]) -> dict:
    """Handoff turns (written at budget stops) and handoffs injected into continuation sessions."""
    turns = [s.get("handoffTurn") or {} for s in summaries if s.get("outcome") == "budget_split"]
    injected = [s["handoffIn"] for s in summaries if s.get("handoffIn")]
    stats = {dest: sum(t.get(src, 0) for t in turns) for dest, src in HANDOFF_FIELDS.items()}
    stats.update({"handoffs_written": sum(1 for s in summaries if s.get("handoffChars")),
                  "handoff_chars": sum(s.get("handoffChars", 0) for s in summaries),
                  "handoff_max_chars": max((s.get("handoffChars", 0) for s in summaries), default=0),
                  "handoffs_capped": sum(1 for t in turns if t.get("capped")),
                  "handoffs_missing": sum(1 for i in injected if i["chars"] == 0),
                  "handoffs_truncated": sum(1 for i in injected if i["truncated"])})
    return stats


def read_handoff(path) -> tuple[str, dict]:
    """The previous session's handoff, cut to HANDOFF_MAX_CHARS. Missing or empty: no handoff."""
    text = path.read_text(errors="replace").strip() if path.exists() else ""
    truncated = len(text) > HANDOFF_MAX_CHARS
    if truncated:
        text = text[:HANDOFF_MAX_CHARS] + HANDOFF_TRUNCATED
    return text, {"chars": len(text), "truncated": truncated}


def save_checkpoint(path, state: dict) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, indent=2))
    temp.replace(path)


def prepare(name: str, entry: dict, run_dir) -> int:
    """Same container preparation as Phases A and B (run.prepare_container), run once per task."""
    prebuild_ms, _ = run.prepare_container(name, entry, run_dir)
    return prebuild_ms


def run_task(entry: dict, arm_key: str, exercise: str, tenant_id: str | None = None,
             token_env: str | None = None) -> dict:
    arm = run.ARMS[arm_key]
    run_id = f"c-{exercise}-{arm.name}-{entry['instance_id']}"
    # Docker names have a practical size bound; the artifact run ID remains human-readable.
    name = "bench-c-" + hashlib.sha256(run_id.encode()).hexdigest()[:24]
    run_dir = settings.RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    checkpoint = run_dir / "checkpoint.json"
    backend = memory.backend_identity() if arm.with_becos else {}
    identity = {"entry": entry, "arm": arm_key, "exercise": exercise, "tenant_id": tenant_id, "backend": backend,
                "model": settings.MODEL, "pricing": settings.PRICING, "watchdog": settings.WATCHDOG,
                "cpus": settings.CONTAINER_CPUS, "memory": settings.CONTAINER_MEMORY,
                 "prompt": run.render_prompt(entry), "config": run.entry_config(entry, arm),
                "handoff": [CONTINUE, HANDOFF_PROMPT, HANDOFF_INTRO, HANDOFF_MAX_CHARS, HANDOFF_MAX_STEPS],
                "bundle": (settings.BUNDLE / "VERSIONS").read_text(),
                "gateway": os.environ.get("VONIC_GATEWAY_URL") if arm.with_becos else None,
                "becos": os.environ.get("VONIC_BECOS_URL") if arm.with_becos else None}
    fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    if checkpoint.exists():
        state = json.loads(checkpoint.read_text())
        if state["fingerprint"] != fingerprint:
            raise ValueError("cannot resume with changed experiment configuration")
        if state["state"] == "finished":
            return state["row"]
        if state["state"] != "checkpoint" or not docker.exists("container", name):
            raise ValueError("uncertain in-flight task or missing container; use a new exercise and fresh tenant")
    else:
        if docker.exists("container", name):
            raise ValueError("unexpected existing task container")
        state = {"state": "preparing", "fingerprint": fingerprint, "summaries": [],
                 "started_at": time.time(), "prebuild_ms": 0}
        save_checkpoint(checkpoint, state)
    if arm.with_becos:
        if not token_env or not tenant_id:
            raise ValueError("memory arm requires a declared fresh tenant and token variable")
        validate_memory(token_env, tenant_id)
        store.claim_tenant(tenant_id, run_id)
    summaries = state["summaries"]
    outcome = "harness_error"
    note = ""
    try:
        if state["state"] == "preparing":
            state["prebuild_ms"] = prepare(name, entry, run_dir)
            state["state"] = "checkpoint"
            save_checkpoint(checkpoint, state)
        while True:
            remaining = settings.WATCHDOG["hardMs"] - sum(s["executionMs"] for s in summaries)
            if remaining <= 0:
                outcome = "hard_timeout"
                break
            index = len(summaries) + 1
            session_dir = f"{settings.RUN_MOUNT}/s{index}"
            spec = run.session_spec(run_id, entry, arm, session_dir)
            spec["watchdog"] = {**settings.WATCHDOG, "hardMs": remaining}
            handoff_in = None
            if index > 1:
                spec["prompt"] += CONTINUE
                text, handoff_in = read_handoff(run_dir / f"s{index - 1}" / "out" / "handoff.md")
                if text:
                    spec["prompt"] += HANDOFF_INTRO + text
            forwarded = [settings.API_KEY_ENV]
            if arm.with_becos:
                forwarded += memory.apply(spec, token_env)
            # Same handoff turn in both arms, set after memory.apply so nothing overrides it.
            spec["wrapupPrompt"] = HANDOFF_PROMPT
            spec["wrapupMaxSteps"] = HANDOFF_MAX_STEPS
            path = run_dir / f"spec-s{index}.json"
            path.write_text(json.dumps(spec, indent=2))
            # Mark before spawning: after a crash, never assume a missing summary means no memory.
            state["state"] = "running"
            save_checkpoint(checkpoint, state)
            result = docker.exec_(name, f"{settings.BENCH_MOUNT}/bin/bun",
                f"{settings.BENCH_MOUNT}/driver/src/run-session.ts", f"{settings.RUN_MOUNT}/{path.name}",
                env_from_host=forwarded, env={**run._container_path_env(name), **network.proxy_env()},
                workdir=settings.REPO_PATH,
                timeout=remaining / 1000 + WRAPUP_TIMEOUT_S + memory.GATE_TIMEOUT_MS / 1000 + 60)
            # Never persist raw subprocess output: authentication errors may contain credentials.
            summary_path = run_dir / f"s{index}" / "out" / "summary.json"
            if not summary_path.exists():
                raise RuntimeError("driver returned no summary")
            summary = json.loads(summary_path.read_text())
            # The task allowance counts the main turn only; the handoff turn is reported separately.
            summary["executionMs"] = summary.get("mainTurn", {}).get("wallMs", summary.get("wallMs", 0))
            if handoff_in is not None:
                summary["handoffIn"] = handoff_in
            if summary["executionMs"] <= 0:
                raise RuntimeError("invalid session execution accounting")
            summaries.append(summary)
            store.upsert("task_sessions", {"session_key": f"{run_id}-s{index}", "run_id": run_id,
                "session_index": index, "session_id": summary.get("sessionID"), "outcome": summary["outcome"],
                "execution_ms": summary["executionMs"], "ingest_wait_ms": summary.get("ingestWaitMs", 0),
                "summary_json": summary})
            if result.code or summary["outcome"] in {"harness_error", "execution_failed"}:
                raise RuntimeError("driver or capture gate failed")
            if arm.with_becos and summary.get("captureReceipt", {}).get("status") != "completed":
                raise RuntimeError("missing verified capture receipt")
            state["state"] = "checkpoint"
            save_checkpoint(checkpoint, state)
            if summary["outcome"] != "budget_split":
                outcome = summary["outcome"]
                break
        patch = docker.exec_(name, "bash", f"{settings.BENCH_MOUNT}/scripts/extract_patch.sh",
                             settings.REPO_PATH, entry["base_commit"], timeout=600)
        if patch.code:
            raise RuntimeError("final patch extraction failed")
        (run_dir / "model.patch").write_text(patch.stdout)
    except Exception:
        outcome = "harness_error"
        note = "Task failed; retained container/checkpoint for diagnosis. Do not replay uncertain memory; use a fresh exercise/tenant."
    row = {"run_id": run_id, "phase": "c", "arm": arm.name, "instance_id": entry["instance_id"],
           "repo": entry["repo"], "rule": entry["rule"], "chain_position": entry["chain_position"], "rep": 1,
           "outcome": outcome, "started_at": state["started_at"], "ended_at": time.time(),
           "wall_ms": int((time.time() - state["started_at"]) * 1000), "prebuild_ms": state["prebuild_ms"],
           "notes": note, **aggregate(summaries)}
    row["summary_json"] = json.dumps({"exercise": exercise, "tenant_id": tenant_id, "fingerprint": fingerprint, **backend,
        "sessions": len(summaries), "splits": sum(s["outcome"] == "budget_split" for s in summaries),
        "ingest_wait_ms": sum(s.get("ingestWaitMs", 0) for s in summaries),
        "restart_startup_ms": sum(s.get("sessionStartupMs", 0) for s in summaries[1:]),
        "steps_per_session": STEPS, **handoff_stats(summaries)})
    store.upsert("runs", row)
    if outcome != "harness_error":
        state.update(state="finished", row=row)
        save_checkpoint(checkpoint, state)
        docker.remove(name)
    return row


def run_pair(instance_id: str, exercise: str, tenant_id: str, token_env: str) -> list[dict]:
    memory.validate_exercise(exercise)
    entries = [e for e in load_manifest() if e["instance_id"] == instance_id]
    if len(entries) != 1:
        raise ValueError("Phase C requires --only with one exact manifest instance ID")
    if not os.environ.get(settings.API_KEY_ENV):
        raise ValueError(f"{settings.API_KEY_ENV} is not set")
    validate_memory(token_env, tenant_id)
    memory.backend_label()
    memory.require_gate_in_bundle()
    network.up()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run_task, entries[0], key, exercise,
                               tenant_id if key == "c-memory" else None,
                               token_env if key == "c-memory" else None)
                   for key in ("c-plain", "c-memory")]
        return [f.result() for f in futures]
