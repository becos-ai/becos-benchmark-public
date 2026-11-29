"""Synthetic tasks: import, calibration arm, grading script/parser, tool timings, report.
No Docker, network or model calls."""
import json
import subprocess
from pathlib import Path

import pytest

from bench import grade, run, settings, store, synthetic


@pytest.fixture
def src(tmp_path, monkeypatch):
    """A minimal checkout of becos-synthetic-tasks with two tasks (one negative control)."""
    monkeypatch.setattr(settings, "DATA", tmp_path / "data")
    monkeypatch.setattr(settings, "EVAL_DIR", tmp_path / "data" / "eval")
    root = tmp_path / "synthetic"
    for task_id, control in (("XX-01", False), ("XX-N1", True)):
        d = root / "tasks" / task_id
        (d / "tests").mkdir(parents=True)
        (d / "issue.md").write_text(f"Issue {task_id}\n")
        (d / "tests" / f"test_hidden_{task_id.lower().replace('-', '')}.py").write_text("def test_x():\n    assert True\n")
        (d / "solution.patch").write_text("--- a/m.py\n+++ b/m.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n")
        (d / "task.json").write_text(json.dumps({
            "id": task_id, "repo": "demo", "kind": "bug", "negative_control": control,
            "docker_image": "becos-synthetic/demo:1", "base_commit": "abc123",
            "test_cmd": "python -m pytest -p no:cacheprovider -rA tests",
            "FAIL_TO_PASS": [f"tests/test_hidden_{task_id.lower().replace('-', '')}.py::test_x"],
            "PASS_TO_PASS": ["tests/test_visible.py::test_v[a b-1]"]}))
    return root


def test_import_writes_manifest_and_grading_records(src, tmp_path):
    entries = synthetic.import_tasks(src)
    assert [e["instance_id"] for e in entries] == ["becos-synthetic__XX-01", "becos-synthetic__XX-N1"]
    entry = entries[0]
    assert entry["dataset"] == "becos-synthetic" and entry["repo"] == "becos-synthetic/demo"
    assert entry["problem_statement"] == "Issue XX-01\n" and entry["chain_position"] == 1 and entry["rule"] == "S"
    assert entries[1]["negative_control"] is True
    manifest = synthetic.default_manifest()
    assert manifest.parent == tmp_path / "data" / "synthetic" and len(manifest.read_text().splitlines()) == 2
    record = json.loads((settings.EVAL_DIR / "becos-synthetic__XX-01.json").read_text())
    assert record["FAIL_TO_PASS"] == ["tests/test_hidden_xx01.py::test_x"] and record["patch"].startswith("--- a/m.py")
    # The test patch adds the hidden test files and applies to a tree without them.
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "t.patch").write_text(record["test_patch"])
    subprocess.run(["git", "apply", "t.patch"], cwd=repo, check=True)
    assert (repo / "tests" / "test_hidden_xx01.py").read_text() == "def test_x():\n    assert True\n"


def test_import_refuses_unvalidated_tasks(src):
    meta = json.loads((src / "tasks" / "XX-01" / "task.json").read_text())
    del meta["FAIL_TO_PASS"]
    (src / "tasks" / "XX-01" / "task.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="FAIL_TO_PASS"):
        synthetic.import_tasks(src)


def test_calibration_arm_uses_its_own_model_without_touching_defaults():
    default_config = run.opencode_config(False)
    arm = synthetic.calibration_arm("sonnet-4.6")
    entry = {"instance_id": "becos-synthetic__XX-01", "repo": "becos-synthetic/demo", "problem_statement": "fix"}
    spec = run.session_spec("cal-x", entry, arm, "/opt/run/s1")
    assert spec["model"]["id"] == "anthropic/claude-sonnet-4.6" and spec["model"]["variant"] == "high"
    assert spec["pricing"] == {"inputPerM": 3.0, "cachedPerM": 0.30, "outputPerM": 15.0}
    assert spec["opencodeConfig"]["model"] == "openrouter/anthropic/claude-sonnet-4.6"
    routing = spec["opencodeConfig"]["providers"]["openrouter"]["models"]["anthropic/claude-sonnet-4.6"]["settings"]["provider"]
    assert routing == {"order": ["anthropic"], "allow_fallbacks": False}
    assert spec["pluginEnv"] is None and spec["budget"] is None and spec["wrapupPrompt"] is None
    # The benchmark arms are unchanged: default model, prices and novita/bf16 pin.
    assert run.opencode_config(False) == default_config
    plain = run.session_spec("p1-x", entry, run.ARMS["p1-nomem"], "/opt/run/s1")
    assert plain["model"] == settings.MODEL and plain["pricing"] == settings.PRICING
    pin = plain["opencodeConfig"]["providers"]["openrouter"]["models"][settings.MODEL["id"]]["settings"]["provider"]
    assert pin["order"] == [settings.OPENROUTER_PROVIDER] and pin["quantizations"] == [settings.OPENROUTER_QUANTIZATION]
    glm = run.session_spec("cal-glm", entry, synthetic.calibration_arm("glm-4.6"), "/opt/run/s1")
    for key in ("model", "pricing", "opencodeConfig"):
        assert glm[key] == plain[key]
    assert set(synthetic.CALIBRATION_MODELS) == {"glm-4.6", "sonnet-4.6"}
    with pytest.raises(ValueError, match="unknown calibration model"):
        synthetic.calibration_arm("sonnet-4.5")
    with pytest.raises(ValueError, match="unknown calibration model"):
        synthetic.calibration_arm("gpt-x")


def test_calibration_cli_defaults_to_glm(monkeypatch):
    from bench import cli

    calls = []
    monkeypatch.setattr(synthetic, "run_calibration", lambda model, **kwargs: calls.append(model))
    assert cli.main(["run", "calibrate"]) == 0
    assert calls == ["glm-4.6"]


def test_synthetic_grading_script_and_parser():
    record = {"dataset": "becos-synthetic", "base_commit": "abc123",
              "test_cmd": "python -m pytest -p no:cacheprovider -rA tests"}
    script = grade._script(record, ["tests/test_hidden_xx01.py"], [], [])
    assert "python -m pytest -p no:cacheprovider -rA tests > /grade/test-output.log" in script
    assert "tests/test_hidden_xx01.py >" not in script and "apply /grade/test.patch" in script
    log = ("PASSED tests/test_visible.py::test_v[a b-1]\n"
           "FAILED tests/test_hidden_xx01.py::test_x[null and false-False] - assert None is False\n"
           "ERROR tests/test_e.py::test_e - RuntimeError\n"
           "SKIPPED [1] tests/test_s.py:3: skip\n")
    results = grade.parse_log_pytest_nodeids(log)
    assert results == {"tests/test_visible.py::test_v[a b-1]": "passed",
                       "tests/test_hidden_xx01.py::test_x[null and false-False]": "failed",
                       "tests/test_e.py::test_e": "error"}
    # SWE-rebench keeps its whitespace-splitting parser (its test lists were made with it).
    assert "tests/test_visible.py::test_v[a" in grade.parse_log_pytest(log)


def _events(path: Path, calls):
    """calls: (id, name, start_ms, end_ms)."""
    lines = []
    for call_id, name, start, end in calls:
        lines.append({"type": "session.tool.input.started", "created": start - 1, "data": {"id": call_id, "name": name}})
        lines.append({"type": "session.tool.called", "created": start, "data": {"id": call_id, "input": {}}})
        lines.append({"type": "session.tool.success", "created": end, "data": {"id": call_id}})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in lines))


def test_tool_durations(tmp_path):
    path = tmp_path / "events.jsonl"
    _events(path, [("c1", "shell", 1_700_000_000_000, 1_700_000_012_500), ("c2", "read", 1_700_000_020_000, 1_700_000_020_100)])
    assert synthetic.tool_durations(path) == [("shell", 12.5), ("read", 0.1)]
    assert synthetic.tool_durations(tmp_path / "missing.jsonl") == []


def test_calibration_report_decisions(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(settings, "RESULTS", tmp_path / "results")
    t0 = 1_700_000_000_000

    def add(run_id, steps, outcome="finished", control=False, calls=(), wall_ms=600_000, resolved=1, arm="glm-4.6"):
        store.upsert("runs", {"run_id": run_id, "phase": "cal", "arm": arm, "instance_id": run_id.split("-r")[0],
                              "outcome": outcome, "steps": steps, "cost_usd": 0.5, "host_cost_usd": 0.6,
                              "wall_ms": wall_ms, "agent_wall_ms": wall_ms,
                              "summary_json": json.dumps({"negative_control": control,
                                                          "execution_protocol": synthetic.EXECUTION_PROTOCOL})})
        store.upsert("grades", {"run_id": run_id, "instance_id": run_id, "resolved": resolved})
        _events(settings.RUNS / run_id / "s1" / "out" / "events.jsonl", calls)

    add("long-r1", 64, calls=[("a", "shell", t0, t0 + 30_000)])
    add("short-r1", 31)
    add("cpu-r1", 80, calls=[("a", "shell", t0, t0 + 400_000)])
    add("timeout-r1", 120, outcome="hard_timeout")
    add("control-r1", 6, control=True)
    add("reference-r1", 70, arm="sonnet-4.6")
    add("legacy-r1", 90, arm="sonnet-4.5")
    rows = {r["run_id"]: r for r in synthetic.calibration_rows()}
    assert rows["long-r1"]["decision"] == "keep"
    assert rows["short-r1"]["decision"] == "drop" and "steps < 50" in rows["short-r1"]["reasons"]
    assert rows["cpu-r1"]["decision"] == "drop" and any("400s" in r for r in rows["cpu-r1"]["reasons"])
    assert rows["timeout-r1"]["decision"] == "drop"
    assert rows["control-r1"]["decision"] == "control"
    assert rows["reference-r1"]["decision"] == rows["legacy-r1"]["decision"] == "reference"
    text = synthetic.calibration_report()
    assert "Kept 1 of 4 non-control GLM-4.6 runs" in text and (settings.RESULTS / "calibration_report.md").exists()
    assert "## Step counts by task" in text and "reference-r1: 70" in text


def test_calibration_refuses_benchmark_manifest(tmp_path, monkeypatch):
    manifest = tmp_path / "m.jsonl"
    manifest.write_text(json.dumps({"instance_id": "a__b-1", "dataset": "swe-rebench", "docker_image": "x"}) + "\n")
    monkeypatch.setattr(settings, "MANIFEST", manifest)
    monkeypatch.setattr(settings, "BUNDLE", tmp_path)
    (tmp_path / "VERSIONS").write_text("x")
    monkeypatch.setenv(settings.API_KEY_ENV, "fake")
    with pytest.raises(SystemExit, match="synthetic tasks only"):
        synthetic.run_calibration("glm-4.6")


@pytest.mark.parametrize("arm_key", ["p1-nomem", "c-plain", "c-memory", "b-memory"])
def test_single_agent_policy_is_synthetic_only(arm_key):
    entry = {"dataset": synthetic.DATASET, "repo": "becos-synthetic/demo", "problem_statement": "fix"}
    arm = run.ARMS[arm_key]
    spec = run.session_spec("synthetic", entry, arm, "/opt/run/s1")
    assert {"action": "subagent", "resource": "*", "effect": "deny"} in spec["opencodeConfig"]["permissions"]
    assert spec["opencodeConfig"]["policies"] == [
        {"action": "tool.use", "resource": "subagent:*", "effect": "deny"}]
    assert "Do not delegate" in spec["prompt"]
    real = {**entry, "dataset": "swe-rebench"}
    assert run.entry_config(real, arm) == run.opencode_config(arm.with_becos)
    assert "Do not delegate" not in run.session_spec("real", real, arm, "/opt/run/s1")["prompt"]


def test_import_only_one_task(src, tmp_path):
    assert [e["synthetic_id"] for e in synthetic.import_tasks(src, only="XX-01")] == ["XX-01"]
    with pytest.raises(ValueError, match="no synthetic tasks match"):
        synthetic.import_tasks(src, only="missing")


def test_command_time_excludes_subagents_and_merges_overlap(tmp_path):
    path = tmp_path / "events.jsonl"
    t0 = 1_700_000_000_000
    _events(path, [("s1", "shell", t0, t0 + 10_000),
                   ("s2", "shell", t0 + 5_000, t0 + 20_000),
                   ("a", "subagent", t0, t0 + 500_000),
                   ("r", "read", t0, t0 + 400_000)])
    durations, total = synthetic.command_timings(path)
    assert durations == [10, 15] and total == 20
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    for event in lines:
        event["data"]["sessionID"] = "child"
    path.write_text("".join(json.dumps(e) + "\n" for e in lines))
    assert synthetic.command_timings(path, "main") == ([], 0)
    assert synthetic.tool_durations(path, "main") == []


def test_historical_glm_run_is_reference(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RUNS", tmp_path)
    store.upsert("runs", {"run_id": "old", "phase": "cal", "arm": "glm-4.6", "instance_id": "old",
                          "outcome": "finished", "steps": 70, "summary_json": "{}"})
    assert synthetic.calibration_rows()[0]["decision"] == "reference"
