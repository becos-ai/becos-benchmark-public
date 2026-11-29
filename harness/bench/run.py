"""Agent runs: one container per (task, repetition, arm); the driver runs inside it.

Flow per run (PLAN_prereqs.md P4/P7):
  1. start the task image (sleep) on the default network, bundle mounted read-only at /opt/bench,
     run dir at /opt/run;
  2. prepare the repo (base commit, no future history, origin URL);
  3. MultiLang tasks: run the dataset's rebuild commands once (timed separately, same in every arm);
  4. move the container to the internal network (egress only through the allowlist proxy);
  5. run the driver (bun) inside the container -> events.jsonl, summary.json;
  6. extract the agent's patch; remove the container; record a row in results/runs.sqlite.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from . import docker, network, settings, store
from .tasks import load_eval, load_manifest

PROMPT_TEMPLATE = (settings.ROOT / "config" / "prompt.md").read_text()
FORWARD_ENV = [settings.API_KEY_ENV, "HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy", "NO_PROXY", "no_proxy",
               "VONIC_PYTHON"]


@dataclass(frozen=True)
class Arm:
    name: str
    phase: str
    with_becos: bool                      # load the becos plugin at all
    plugin_env: str | None = None         # oc-codecollab.env content (memory arms)
    budget: dict | None = None
    wrapup_prompt: str | None = None
    # Calibration only (bench/synthetic.py): another model, its prices and OpenRouter routing.
    # None everywhere else = settings.MODEL / settings.PRICING / the pinned novita-bf16 routing.
    model: dict | None = None
    pricing: dict | None = None
    provider_routing: dict | None = None


ARMS = {
    # Phase 1: NO becos plugin. Measured 2026-11-13: an installed-but-disabled plugin still registers the
    # becos_status tool (no context), so "disabled" is not a clean baseline. Every becos overhead, tool
    # schemas included, therefore lands on the memory arms.
    "p1-nomem": Arm("nomem", "p1", with_becos=False),
    "c-plain": Arm("plain", "c", with_becos=False, budget={"maxSteps": 10}),
    "c-memory": Arm("memory", "c", with_becos=True, budget={"maxSteps": 10}),
    # Phase B: memory-only chains, otherwise identical to A (no budget, no wrap-up prompt).
    "b-memory": Arm("memory", "b", with_becos=True),
}

# Outcomes caused by the harness, the provider or the OpenCode host, not by the agent's work on the
# task. They are retried in A, invalidate an A baseline, and abort a B chain.
INFRA_OUTCOMES = {"harness_error", "execution_failed"}


def comparison_fingerprint() -> str:
    """Everything that must be identical between an A baseline and its B comparison. The bundle's
    build timestamp is left out; its OpenCode, bun, Python, plugin and harness versions are not."""
    versions = (settings.BUNDLE / "VERSIONS").read_text() if (settings.BUNDLE / "VERSIONS").exists() else ""
    versions = "\n".join(line for line in versions.splitlines() if not line.startswith("built_at:"))
    identity = {"model": settings.MODEL, "provider": settings.OPENROUTER_PROVIDER,
                "quantization": settings.OPENROUTER_QUANTIZATION, "pricing": settings.PRICING,
                "watchdog": settings.WATCHDOG, "cpus": settings.CONTAINER_CPUS, "memory": settings.CONTAINER_MEMORY,
                "prompt": PROMPT_TEMPLATE, "config": opencode_config(False), "bundle": versions}
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def prepare_container(name: str, entry: dict, run_dir: Path) -> tuple[int, int]:
    """Start the task image, prepare the repository, run the dataset's rebuild commands once, clean
    the tracked tree and move the container to the allowlist network. Shared by Phases A, B and C so
    every arm starts from the same state. Returns (prebuild_ms, rebuild exit code).

    Rebuild commands run exactly as grading runs them (newline-joined, no `set -e`): gold validation
    is done with those semantics, so a non-zero exit is recorded, not fatal."""
    eval_data = load_eval(entry["instance_id"])
    docker.pull(entry["docker_image"])
    # Start on the default bridge: preparation and the dataset's rebuild commands may need package
    # registries (mvn/dotnet restore). The container moves to the allowlist network before the agent starts.
    docker.run_detached(name, entry["docker_image"], network="bridge",
                        mounts=[(str(settings.BUNDLE), settings.BENCH_MOUNT, True), (str(run_dir), settings.RUN_MOUNT, False)],
                        env={"VONIC_PYTHON": f"{settings.BENCH_MOUNT}/python/bin/python3"},
                        cpus=settings.CONTAINER_CPUS, memory=settings.CONTAINER_MEMORY)
    origin = f"https://github.com/{entry['repo']}.git"
    prep = docker.exec_(name, "bash", f"{settings.BENCH_MOUNT}/scripts/prepare_repo.sh", settings.REPO_PATH,
                        entry["base_commit"], origin, timeout=1800)
    (run_dir / "prepare.json").write_text(prep.stdout + prep.stderr)
    if prep.code != 0:
        raise RuntimeError(f"prepare_repo failed ({prep.code}): {prep.stderr.strip()[-500:]}")
    prebuild_ms, rebuild_exit = 0, 0
    if eval_data.get("rebuild_cmds"):
        t0 = time.time()
        build = docker.exec_(name, "bash", "-lc", "\n".join(eval_data["rebuild_cmds"]),
                             workdir=settings.REPO_PATH, timeout=3600)
        (run_dir / "prebuild.log").write_text(build.stdout[-200_000:] + build.stderr[-200_000:])
        prebuild_ms, rebuild_exit = int((time.time() - t0) * 1000), build.code
        # The agent must start from a clean tracked tree: build outputs are untracked and excluded already.
        clean = docker.exec_(name, "git", "checkout", "-q", "--", ".", workdir=settings.REPO_PATH)
        if clean.code:
            raise RuntimeError("could not restore tracked files after the rebuild")
    # From here on the agent can reach only the allowlisted hosts, through the proxy.
    docker.docker("network", "disconnect", "bridge", name)
    docker.docker("network", "connect", settings.NETWORK_INTERNAL, name)
    return prebuild_ms, rebuild_exit


def opencode_config(with_becos: bool = False, model: dict | None = None, routing: dict | None = None) -> dict:
    """OpenCode config. Defaults (benchmark model and routing) are part of the A/B comparison
    fingerprint; ``model``/``routing`` are only passed by calibration arms."""
    model = model or settings.MODEL
    permissions = [{"action": "*", "resource": "*", "effect": "allow"}]
    permissions += [{"action": action, "resource": "*", "effect": "deny"} for action in settings.DENIED_ACTIONS]
    config = {
        "model": f"{model['providerID']}/{model['id']}",
        "permissions": permissions,
        "compaction": {"auto": True},
    }
    if model["providerID"] == "openrouter":
        # Passed through to the OpenRouter request body (verified): pin one upstream provider and BF16
        # without fallbacks, and ask OpenRouter to report usage (incl. its billed cost) in every response.
        provider = routing or {"order": [settings.OPENROUTER_PROVIDER], "quantizations": [settings.OPENROUTER_QUANTIZATION],
                               "allow_fallbacks": False}
        config["providers"] = {"openrouter": {"models": {model["id"]: {"settings": {
            "provider": provider,
            "usage": {"include": True},
        }}}}}
    if with_becos:
        config["plugins"] = [{"package": f"{settings.BENCH_MOUNT}/plugin", "options": {}}]
    return config


def render_prompt(entry: dict) -> str:
    return PROMPT_TEMPLATE.format(repo_path=settings.REPO_PATH, repo=entry["repo"],
                                   problem_statement=entry["problem_statement"].strip())


def entry_config(entry: dict, arm: Arm) -> dict:
    """Synthetic-only policy, shared by calibration and every interrupted arm.

    Never add this to settings.DENIED_ACTIONS: that would change frozen r01.
    The hard policy also prevents agent-specific permission rules granting delegation.
    """
    config = opencode_config(arm.with_becos, arm.model, arm.provider_routing)
    if entry.get("dataset") == "becos-synthetic":
        config["permissions"].append({"action": "subagent", "resource": "*", "effect": "deny"})
        config["policies"] = [{"action": "tool.use", "resource": "subagent:*", "effect": "deny"}]
    return config


def session_spec(run_id: str, entry: dict, arm: Arm, session_dir: str) -> dict:
    return {
        "runID": run_id,
        "opencodeBin": f"{settings.BENCH_MOUNT}/bin/opencode",
        "directory": settings.REPO_PATH,
        "stateDir": f"{session_dir}/state",
        "outDir": f"{session_dir}/out",
        "opencodeConfig": entry_config(entry, arm),
        "pluginEnv": arm.plugin_env if arm.with_becos else None,
        "model": arm.model or settings.MODEL,
        "prompt": render_prompt(entry) + (
            "\nWork in this session only. Do not delegate, launch subagents, or start another AI agent via the shell."
            if entry.get("dataset") == "becos-synthetic" else ""),
        "forwardEnv": FORWARD_ENV,
        "env": {"OPENCODE_DISABLE_MODELS_FETCH": "1"},
        "watchdog": settings.WATCHDOG,
        "budget": arm.budget,
        "wrapupPrompt": arm.wrapup_prompt,
        "expectPlugin": "becos.opencode.v2" if arm.with_becos else None,
        "pricing": arm.pricing or settings.PRICING,
    }


def _container_path_env(name: str) -> dict[str, str]:
    """SWE-bench Python images keep the project env in a conda env named testbed: put it first on PATH
    so the agent's shell finds the project's python/pytest (same in every arm)."""
    probe = docker.exec_(name, "bash", "-lc", "ls -d /opt/miniconda3/envs/testbed/bin 2>/dev/null; echo PATH=$PATH")
    lines = probe.stdout.strip().splitlines()
    path = next((l[5:] for l in lines if l.startswith("PATH=")), "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin")
    if lines and lines[0].startswith("/opt/miniconda3/envs/testbed/bin"):
        path = f"/opt/miniconda3/envs/testbed/bin:{path}"
    return {"PATH": path}


def run_one(entry: dict, arm_key: "str | Arm", rep: int, *, keep_container: bool = False, run_id: str | None = None,
            token_env: str | None = None, extra_summary: dict | None = None) -> dict:
    """One fresh container and one session. Memory arms (`token_env` set) also wait, before the host
    stops, for the plugin's own delivery and the server's ingestion (driver capture gate).
    ``arm_key`` is an ``ARMS`` key, or an ``Arm`` (calibration arms are built per model)."""
    from . import memory

    arm = arm_key if isinstance(arm_key, Arm) else ARMS[arm_key]
    if arm.with_becos and not token_env:
        raise ValueError("memory arm requires a token environment variable name")
    run_id = run_id or f"{arm.phase}-{arm.name}-{entry['instance_id']}-r{rep}"
    run_dir = settings.RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    name = f"bench-{run_id}".lower().replace("/", "_")[:120]
    row = {"run_id": run_id, "phase": arm.phase, "arm": arm.name, "instance_id": entry["instance_id"],
           "repo": entry["repo"], "rule": entry["rule"], "chain_position": entry["chain_position"], "rep": rep,
           "started_at": time.time(), "outcome": "harness_error", "notes": ""}
    meta = {"comparison_fingerprint": comparison_fingerprint(), **(extra_summary or {})}
    try:
        docker.remove(name)
        row["prebuild_ms"], meta["rebuild_exit"] = prepare_container(name, entry, run_dir)
        session_dir = f"{settings.RUN_MOUNT}/s1"
        spec = session_spec(run_id, entry, arm, session_dir)
        forwarded = [settings.API_KEY_ENV]
        timeout = (settings.WATCHDOG["hardMs"] + 15 * 60_000) / 1000
        if arm.with_becos:
            forwarded += memory.apply(spec, token_env)
            timeout += memory.GATE_TIMEOUT_MS / 1000
        (run_dir / "spec.json").write_text(json.dumps(spec, indent=2))
        env = {**_container_path_env(name), **network.proxy_env()}
        t0 = time.time()
        drv = docker.exec_(name, f"{settings.BENCH_MOUNT}/bin/bun", f"{settings.BENCH_MOUNT}/driver/src/run-session.ts",
                           f"{settings.RUN_MOUNT}/spec.json", env_from_host=forwarded, env=env,
                           workdir=settings.REPO_PATH, timeout=timeout)
        row["agent_wall_ms"] = int((time.time() - t0) * 1000)
        # Memory arms: never persist raw driver output (an authentication error could echo a token).
        log = "" if arm.with_becos else drv.stdout[-100_000:] + drv.stderr[-100_000:]
        (run_dir / "driver.log").write_text(log)
        summary_path = run_dir / "s1" / "out" / "summary.json"
        if not summary_path.exists():
            detail = "" if arm.with_becos else f": {drv.stderr.strip()[-800:]}"
            raise RuntimeError(f"driver wrote no summary (exit {drv.code}){detail}")
        summary = json.loads(summary_path.read_text())
        outcome = summary.get("outcome")
        if arm.with_becos:
            meta["recall"] = memory.recall_stats(run_dir / "s1", entry["repo"])
            # An over-long main session is dropped by the plugin itself: grade the agent's work and
            # let the chain continue (memory.capture_dropped); every other gate failure stays fatal.
            dropped = memory.capture_dropped(summary)
            if dropped:
                outcome = dropped
                meta["capture_dropped"] = memory.capture_dropped_record(summary, dropped)
            if summary.get("outcome") != "harness_error" and summary.get("captureReceipt", {}).get("status") != "completed":
                raise RuntimeError("memory arm finished without a verified capture/ingestion receipt")
        patch = docker.exec_(name, "bash", f"{settings.BENCH_MOUNT}/scripts/extract_patch.sh", settings.REPO_PATH,
                             entry["base_commit"], timeout=600)
        if patch.code:
            raise RuntimeError("patch extraction failed")
        (run_dir / "model.patch").write_text(patch.stdout)
        m = summary.get("metrics", {})
        t = m.get("tokens", {})
        row.update({
            "outcome": outcome, "steps": m.get("steps"), "failed_steps": m.get("failedSteps"),
            "tok_input": t.get("input"), "tok_cache_read": t.get("cacheRead"), "tok_cache_write": t.get("cacheWrite"),
            "tok_output": t.get("output"), "tok_reasoning": t.get("reasoning"),
            "cost_usd": m.get("costUSD"), "host_cost_usd": m.get("hostCostUSD"), "wall_ms": summary.get("wallMs"),
            "max_prompt_tokens": m.get("maxPromptTokens"), "compactions": m.get("compactions"), "retries": m.get("retries"),
            "human_input_blocked": summary.get("humanInputBlocked"), "budget_hit": summary.get("budgetHit"),
            "patch_bytes": len(patch.stdout.encode()), "notes": "\n".join(summary.get("notes", []))[:4000],
        })
        if "capture_dropped" in meta:
            row["notes"] = ("capture dropped: plugin step limit "
                            f"({meta['capture_dropped']['main_steps']} > {memory.PLUGIN_COLLECTOR_STEP_LIMIT})\n" + row["notes"])[:4000]
        meta = {**{k: v for k, v in summary.items() if k != "metrics"}, **meta}
    except Exception as error:  # recorded, never raised: one bad task must not stop the batch
        row["notes"] = str(error)[:1000] if arm.with_becos else f"{error}\n{traceback.format_exc()[-3000:]}"
        row["outcome"] = "harness_error"
    finally:
        if not keep_container:
            docker.remove(name)
        row["ended_at"] = time.time()
        row["summary_json"] = json.dumps(meta)   # never truncated: reports parse it
        store.upsert("runs", row)
    return row


def run_phase1(reps: int, parallel: int, only: str | None = None, limit: int | None = None, retry_errors: bool = True) -> None:
    if not os.environ.get(settings.API_KEY_ENV):
        raise SystemExit(f"{settings.API_KEY_ENV} is not set")
    if not (settings.BUNDLE / "VERSIONS").exists():
        raise SystemExit(f"bundle not built: {settings.BUNDLE} (run bundle/build.sh)")
    network.up()
    done = {r["run_id"]: r["outcome"] for r in store.query("select run_id, outcome from runs where phase='p1'")}
    jobs = []
    for entry in load_manifest():
        if only and only not in entry["instance_id"] and only != entry["repo"]:
            continue
        for rep in range(1, reps + 1):
            run_id = f"p1-nomem-{entry['instance_id']}-r{rep}"
            previous = done.get(run_id)
            if previous and (previous not in INFRA_OUTCOMES or not retry_errors):
                continue
            jobs.append((entry, rep))
    if limit:
        jobs = jobs[:limit]
    # Interleave repetitions so an early stop still covers many tasks once.
    jobs.sort(key=lambda job: (job[1], job[0]["repo"], job[0]["chain_position"]))
    print(f"phase 1: {len(jobs)} runs, parallel {parallel}")
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        futures = {pool.submit(run_one, entry, "p1-nomem", rep): (entry, rep) for entry, rep in jobs}
        for future in as_completed(futures):
            row = future.result()
            print(f"{row['run_id']}: {row['outcome']} steps={row.get('steps')} cost=${(row.get('cost_usd') or 0):.3f} "
                  f"wall={int((row.get('wall_ms') or 0) / 1000)}s")
