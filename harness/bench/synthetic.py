"""Synthetic tasks (private repo becos-ai/becos-synthetic-tasks) and their calibration runs.

* ``import_tasks``: read a checkout of the synthetic-tasks repo and write a manifest plus one grading
  record per task (``data/eval``), in the shape the rest of the harness uses. Task texts stay under
  ``data/`` (git-ignored); nothing from the synthetic repo is committed here.
* ``build_images``: build each repo's task image locally and check that its base commit equals the
  one recorded in the tasks (images are never pulled from a registry).
* Calibration: one plain, uninterrupted run per task with a calibration model (a Phase-A-style run),
  to keep tasks that need >= ``STEP_THRESHOLD`` main-session steps and are not CPU-heavy.
  See docs/SYNTHETIC.md and the synthetic repo's PREREGISTRATION.md.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from . import docker, settings, store

DATASET = "becos-synthetic"
INSTANCE_PREFIX = "becos-synthetic__"

# GLM-4.6 measures the selection step count and matches the benchmark model/routing.
# Sonnet 4.6 is an optional reference (high reasoning effort; no "thinking" variant).
# Sonnet prices are below 200k context; OpenRouter host cost is authoritative,
# since the driver's estimate undercounts cache writes (3.75/M).
CALIBRATION_MODELS: dict[str, dict] = {
    "glm-4.6": {
        "model": dict(settings.MODEL),
        "pricing": dict(settings.PRICING),
        "routing": {"order": [settings.OPENROUTER_PROVIDER],
                    "quantizations": [settings.OPENROUTER_QUANTIZATION], "allow_fallbacks": False},
    },
    "sonnet-4.6": {
        "model": {"providerID": "openrouter", "id": "anthropic/claude-sonnet-4.6", "variant": "high"},
        "pricing": {"inputPerM": 3.0, "cachedPerM": 0.30, "outputPerM": 15.0},
        "routing": {"order": ["anthropic"], "allow_fallbacks": False},
    },
}

# Selection rules (PREREGISTRATION.md §4-5). The CPU thresholds are provisional until the
# pre-registration is frozen.
STEP_THRESHOLD = 50
MAX_COMMAND_SECONDS = 300       # shell command elapsed time, NOT all tool/model time
MAX_COMMAND_SHARE = 0.40
EXECUTION_PROTOCOL = "synthetic-single-v2"


def default_manifest() -> Path:
    return settings.DATA / "synthetic" / "manifest.jsonl"


def default_source() -> Path:
    return Path(os.environ.get("BENCH_SYNTHETIC_SRC", settings.ROOT.parent / "becos-synthetic-tasks")).expanduser().resolve()


def _new_files_patch(files: list[Path], directory: str = "tests") -> str:
    """A git patch that adds ``files`` under ``directory`` (the hidden tests)."""
    out = []
    for path in files:
        lines = path.read_text(encoding="utf-8").splitlines()
        name = f"{directory}/{path.name}"
        out.append(f"diff --git a/{name} b/{name}\nnew file mode 100644\n--- /dev/null\n+++ b/{name}\n"
                   f"@@ -0,0 +1,{len(lines)} @@\n" + "".join(f"+{line}\n" for line in lines))
    return "".join(out)


def _source_commit(src: Path) -> str:
    proc = subprocess.run(["git", "-C", str(src), "rev-parse", "HEAD"], capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else "unknown"


def load_tasks(src: Path) -> list[dict]:
    tasks = []
    for meta_path in sorted((src / "tasks").glob("*/task.json")):
        meta = json.loads(meta_path.read_text())
        missing = [k for k in ("id", "repo", "docker_image", "base_commit", "test_cmd", "FAIL_TO_PASS", "PASS_TO_PASS")
                   if not meta.get(k)]
        if missing:
            raise ValueError(f"{meta_path}: missing {', '.join(missing)} (run tools/validate.py --write and "
                             "tools/build_image.sh in the synthetic repo)")
        meta["_dir"] = meta_path.parent
        tasks.append(meta)
    if not tasks:
        raise ValueError(f"no tasks under {src / 'tasks'}")
    return tasks


def import_tasks(src: Path | None = None, out: Path | None = None, only: str | None = None) -> list[dict]:
    """Write the synthetic manifest and grading records. Returns the manifest entries."""
    src = Path(src or default_source())
    out = Path(out or default_manifest())
    commit = _source_commit(src)
    entries = []
    settings.EVAL_DIR.mkdir(parents=True, exist_ok=True)
    for meta in load_tasks(src):
        if only and meta["id"] != only:
            continue
        task_dir: Path = meta["_dir"]
        instance_id = INSTANCE_PREFIX + meta["id"]
        hidden = sorted((task_dir / "tests").glob("test_*.py"))
        entry = {
            "instance_id": instance_id, "dataset": DATASET, "repo": f"becos-synthetic/{meta['repo']}",
            "language": meta.get("language", "python"), "rule": "S", "kind": "synthetic",
            "task_kind": meta.get("kind"), "negative_control": bool(meta.get("negative_control")),
            "chain_id": None, "chain_position": 1, "created_at": meta.get("created_at", "2026-11-18"),
            "docker_image": meta["docker_image"], "base_commit": meta["base_commit"],
            "problem_statement": (task_dir / "issue.md").read_text(encoding="utf-8"),
            "synthetic_id": meta["id"], "source_commit": commit,
        }
        record = {
            "instance_id": instance_id, "dataset": DATASET, "repo": entry["repo"],
            "base_commit": meta["base_commit"], "docker_image": meta["docker_image"], "test_cmd": meta["test_cmd"],
            "test_patch": _new_files_patch(hidden), "patch": (task_dir / "solution.patch").read_text(encoding="utf-8"),
            "FAIL_TO_PASS": meta["FAIL_TO_PASS"], "PASS_TO_PASS": meta["PASS_TO_PASS"], "rebuild_cmds": [],
            "negative_control": entry["negative_control"], "source_commit": commit,
        }
        (settings.EVAL_DIR / f"{instance_id}.json").write_text(json.dumps(record))
        entries.append(entry)
    if not entries:
        raise ValueError(f"no synthetic tasks match {only!r}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(e) + "\n" for e in entries))
    return entries


def build_images(src: Path | None = None, only: str | None = None) -> dict[str, str]:
    """Build every repo's task image from the synthetic checkout; verify the base commits."""
    src = Path(src or default_source())
    tasks = [t for t in load_tasks(src) if not only or t["id"] == only]
    if not tasks:
        raise ValueError(f"no synthetic tasks match {only!r}")
    built: dict[str, str] = {}
    for repo in sorted({t["repo"] for t in tasks}):
        images = {t["docker_image"] for t in tasks if t["repo"] == repo}
        commits = {t["base_commit"] for t in tasks if t["repo"] == repo}
        if len(images) != 1 or len(commits) != 1:
            raise ValueError(f"{repo}: tasks disagree on image or base commit: {images} {commits}")
        image, expected = images.pop(), commits.pop()
        docker.docker("build", "-q", "-f", str(src / "images" / repo / "Dockerfile"), "-t", image, str(src), timeout=3600)
        actual = docker.docker("run", "--rm", image, "git", "-C", settings.REPO_PATH, "rev-parse", "HEAD").stdout.strip()
        if actual != expected:
            raise ValueError(f"{image}: base commit {actual} != {expected} recorded in the tasks "
                             "(repo changed after the tasks were validated?)")
        built[image] = actual
    return built


def calibration_arm(model_key: str):
    from .run import Arm

    if model_key not in CALIBRATION_MODELS:
        raise ValueError(f"unknown calibration model {model_key!r} (known: {', '.join(CALIBRATION_MODELS)})")
    preset = CALIBRATION_MODELS[model_key]
    return Arm(model_key, "cal", with_becos=False, model=preset["model"], pricing=preset["pricing"],
               provider_routing=preset["routing"])


def run_calibration(model_key: str, *, reps: int = 1, parallel: int = 2, only: str | None = None,
                    limit: int | None = None, retry_errors: bool = True) -> list[dict]:
    """Plain, uninterrupted runs of every task in the (synthetic) manifest with a calibration model.
    Resumable like phase1: finished runs are skipped, infrastructure failures retried once."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    from . import network
    from .run import INFRA_OUTCOMES, run_one
    from .tasks import load_manifest

    arm = calibration_arm(model_key)
    if not os.environ.get(settings.API_KEY_ENV):
        raise SystemExit(f"{settings.API_KEY_ENV} is not set")
    if not (settings.BUNDLE / "VERSIONS").exists():
        raise SystemExit(f"bundle not built: {settings.BUNDLE}")
    entries = [e for e in load_manifest() if not only or only in e["instance_id"]]
    if any(e.get("dataset") != DATASET for e in entries):
        raise SystemExit("calibration runs synthetic tasks only: point BENCH_MANIFEST at the synthetic manifest")
    for image in sorted({e["docker_image"] for e in entries}):
        if not docker.image_present(image):
            raise SystemExit(f"task image {image} not built: run `bench synthetic images` first")
    network.up()
    done = {r["run_id"]: r["outcome"] for r in store.query("select run_id, outcome from runs where phase='cal'")}
    jobs = []
    for entry in entries:
        for rep in range(1, reps + 1):
            previous = done.get(f"cal-{arm.name}-{entry['instance_id']}-r{rep}")
            if previous and (previous not in INFRA_OUTCOMES or not retry_errors):
                continue
            jobs.append((entry, rep))
    jobs = jobs[:limit] if limit else jobs
    print(f"calibration ({model_key}): {len(jobs)} runs, parallel {parallel}")
    rows = []
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        futures = [pool.submit(run_one, entry, arm, rep, extra_summary={
            "calibration_model": model_key, "model": arm.model, "negative_control": entry.get("negative_control", False),
            "synthetic_id": entry.get("synthetic_id"), "source_commit": entry.get("source_commit"),
            "execution_protocol": EXECUTION_PROTOCOL})
            for entry, rep in jobs]
        for future in as_completed(futures):
            row = future.result()
            rows.append(row)
            print(f"{row['run_id']}: {row['outcome']} steps={row.get('steps')} cost=${(row.get('cost_usd') or 0):.3f} "
                  f"wall={int((row.get('wall_ms') or 0) / 1000)}s")
    return rows


def tool_durations(events_path: Path, session_id: str | None = None) -> list[tuple[str, float]]:
    """(tool name, seconds) for every main-session tool call in a driver events.jsonl."""
    started: dict[str, float] = {}
    names: dict[str, str] = {}
    out: list[tuple[str, float]] = []
    if not events_path.exists():
        return out
    for line in events_path.read_text(errors="replace").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind, data, created = event.get("type"), event.get("data") or {}, event.get("created")
        if session_id and data.get("sessionID", session_id) != session_id:
            continue
        call_id = data.get("id")
        if not isinstance(call_id, str) or not isinstance(created, (int, float)):
            continue
        name = data.get("name") or data.get("tool")
        if isinstance(name, str):
            names.setdefault(call_id, name)
        if kind == "session.tool.called":
            started[call_id] = created
        elif kind in ("session.tool.success", "session.tool.failed") and call_id in started:
            delta = created - started.pop(call_id)
            out.append((names.get(call_id, "unknown"), delta / 1000 if created > 1e12 else float(delta)))
    return out


def command_timings(events_path: Path, session_id: str | None = None) -> tuple[list[float], float]:
    """Command durations and their union (parallel calls must not double-count wall time).

    Measures shell-tool elapsed execution, not CPU utilisation. Reads, model delegation,
    web calls and other tools are excluded. Background jobs require transcript review.
    """
    if not events_path.exists():
        return [], 0.0
    names, starts, intervals = {}, {}, []
    for line in events_path.read_text(errors="replace").splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        data = event.get("data") or {}
        if session_id and data.get("sessionID", session_id) != session_id:
            continue
        call_id, at = data.get("id"), event.get("created")
        if not isinstance(call_id, str) or not isinstance(at, (int, float)):
            continue
        name = data.get("name") or data.get("tool")
        if isinstance(name, str):
            names[call_id] = name
        at = at / 1000 if at > 1e12 else float(at)
        if event.get("type") == "session.tool.called":
            starts[call_id] = at
        elif event.get("type") in {"session.tool.success", "session.tool.failed"} and call_id in starts:
            start = starts.pop(call_id)
            if names.get(call_id) == "shell":
                intervals.append((start, max(start, at)))
    merged = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return [end - start for start, end in intervals], sum(end - start for start, end in merged)


def calibration_rows() -> list[dict]:
    rows = store.query("""select r.*, g.resolved from runs r left join grades g on g.run_id = r.run_id
                          where r.phase = 'cal' order by r.instance_id, r.run_id""")
    out = []
    for row in rows:
        out_dir = settings.RUNS / row["run_id"] / "s1" / "out"
        summary_path = out_dir / "summary.json"
        session_id = json.loads(summary_path.read_text()).get("sessionID") if summary_path.exists() else None
        events_path = out_dir / "events.jsonl"
        tools = tool_durations(events_path, session_id)
        commands, command_seconds = command_timings(events_path, session_id)
        wall_s = (row.get("agent_wall_ms") or row.get("wall_ms") or 0) / 1000
        meta = json.loads(row.get("summary_json") or "{}")
        longest = ("shell", max(commands, default=0.0))
        control = bool(meta.get("negative_control"))
        selection_model = row["arm"] == "glm-4.6" and meta.get("execution_protocol") == EXECUTION_PROTOCOL
        reasons = []
        if row["outcome"] != "finished":
            reasons.append(f"outcome {row['outcome']}")
        if not control and (row.get("steps") or 0) < STEP_THRESHOLD:
            reasons.append(f"steps < {STEP_THRESHOLD}")
        if longest[1] > MAX_COMMAND_SECONDS:
            reasons.append(f"command {longest[1]:.0f}s > {MAX_COMMAND_SECONDS}s")
        if wall_s and command_seconds / wall_s > MAX_COMMAND_SHARE:
            reasons.append(f"command time {command_seconds / wall_s:.0%} > {MAX_COMMAND_SHARE:.0%}")
        if any(name == "subagent" for name, _ in tools):
            reasons.append("delegation observed; single-agent protocol violated")
        if not events_path.exists():
            reasons.append("missing events; command timing unavailable")
        decision = "control" if control and not reasons else ("keep" if not reasons else "drop")
        if not selection_model:
            decision = "reference"
            reasons = ["other model or historical execution protocol; descriptive only"]
        out.append({"run_id": row["run_id"], "instance_id": row["instance_id"], "outcome": row["outcome"],
                    "resolved": row["resolved"], "steps": row.get("steps") or 0, "cost_usd": row.get("cost_usd") or 0,
                    "host_cost_usd": row.get("host_cost_usd") or 0, "wall_min": wall_s / 60,
                    "tool_calls": len(tools), "longest_tool": longest, "tool_share": command_seconds / wall_s if wall_s else 0,
                    "control": control, "selection_model": selection_model, "decision": decision, "reasons": reasons})
    return out


def calibration_report() -> str:
    rows = calibration_rows()
    out = ["# Synthetic task calibration", "",
           f"Plain, uninterrupted single-agent runs ({EXECUTION_PROTOCOL}). GLM-4.6 only: keep if finished, "
           f">= {STEP_THRESHOLD} main-session steps, no command over {MAX_COMMAND_SECONDS}s, "
           f"command execution <= {MAX_COMMAND_SHARE:.0%} of wall time (not CPU utilisation). "
           "Other models are descriptive reference runs only. Negative controls are exempt from the step rule. "
           "Busywork is judged by reading the transcripts.", "",
           "| Task | Run | Outcome | Resolved | Steps | Driver USD | OpenRouter USD | Wall min | Tool calls | "
           "Longest command | Command share | Decision | Why |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        name, seconds = r["longest_tool"]
        out.append(f"| {r['instance_id'].removeprefix(INSTANCE_PREFIX)} | {r['run_id']} | {r['outcome']} | "
                   f"{'ungraded' if r['resolved'] is None else r['resolved']} | {r['steps']} | {r['cost_usd']:.3f} | "
                   f"{r['host_cost_usd']:.3f} | {r['wall_min']:.1f} | {r['tool_calls']} | {name} {seconds:.0f}s | "
                   f"{r['tool_share']:.0%} | **{r['decision']}** | {'; '.join(r['reasons']) or '-'} |")
    kept = [r for r in rows if r["decision"] == "keep"]
    out += ["", f"Kept {len(kept)} of {sum(r['selection_model'] and not r['control'] for r in rows)} non-control GLM-4.6 runs; "
            f"total spend ${sum(r['cost_usd'] for r in rows):.2f} (driver) / "
             f"${sum(r['host_cost_usd'] for r in rows):.2f} (OpenRouter)."]
    tasks = sorted({r["instance_id"] for r in rows})
    if any(not r["selection_model"] for r in rows):
        out += ["", "## Step counts by task (all repetitions)", "",
                "| Task | GLM-4.6 steps | Reference steps (model: steps) |", "|---|---|---|"]
        for task in tasks:
            task_rows = [r for r in rows if r["instance_id"] == task]
            selection = ", ".join(str(r["steps"]) for r in task_rows if r["selection_model"]) or "-"
            reference = ", ".join(f"{r['run_id']}: {r['steps']}" for r in task_rows if not r["selection_model"]) or "-"
            out.append(f"| {task.removeprefix(INSTANCE_PREFIX)} | {selection} | {reference} |")
    text = "\n".join(out) + "\n"
    settings.RESULTS.mkdir(parents=True, exist_ok=True)
    (settings.RESULTS / "calibration_report.md").write_text(text)
    return text
