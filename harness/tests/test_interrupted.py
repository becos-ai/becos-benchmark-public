"""Phase C orchestration with a fake container/driver. No Docker, networking or model calls."""
import base64
import importlib.util
import json
import sys
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from bench import interrupted as c, run, settings, store, report, grade


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(settings, "RESULTS", tmp_path / "results")
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "VERSIONS").write_text("fake unit-test bundle")
    monkeypatch.setattr(settings, "BUNDLE", bundle)
    monkeypatch.setattr(settings, "WATCHDOG", {**settings.WATCHDOG, "hardMs": 1000})
    monkeypatch.setattr(run, "_container_path_env", lambda _: {})
    monkeypatch.setattr(c.network, "proxy_env", lambda: {})
    state = {"containers": set(), "prepared": 0, "specs": [], "removed": [], "outcomes": ["budget_split", "finished"],
             "handoff": "HANDOFF: next step is X"}
    entry = {"instance_id": "o__r-1", "repo": "o/r", "rule": "A", "chain_position": 1,
             "base_commit": "abc", "docker_image": "fake", "problem_statement": "fix"}

    def prepare(name, entry, path):
        state["prepared"] += 1
        state["containers"].add(name)
        return 5

    def execute(name, *cmd, **kwargs):
        if "extract_patch.sh" in " ".join(cmd):
            return c.docker.Result(0, "+final patch\n", "")
        spec = json.loads(next(settings.RUNS.glob("*/" + cmd[-1].split("/")[-1])).read_text())
        state["specs"].append(spec)
        i = len(state["specs"]) - 1
        outcome = state["outcomes"][min(i, len(state["outcomes"]) - 1)]
        out = settings.RUNS / spec["runID"] / f"s{i+1}" / "out"
        out.mkdir(parents=True)
        split = outcome == "budget_split"
        summary = {"outcome": outcome, "sessionID": f"ses_{i}", "mainTurn": {"wallMs": 100, "steps": 10 if split else 3},
            "wallMs": 150, "ingestWaitMs": 50, "metrics": {"steps": 11 if split else 3,
            "costUSD": 0.1, "tokens": {"input": 100, "output": 10}},
            "captureReceipt": {"status": "completed", "event_ids": [f"ses_{i}:turn"]}}
        if split and spec.get("wrapupPrompt") and state["handoff"] is not None:
            (out / "handoff.md").write_text(state["handoff"])
            summary["handoffChars"] = len(state["handoff"])
            summary["handoffTurn"] = {"steps": 1, "costUSD": 0.01, "wallMs": 20, "capped": False}
        (out / "summary.json").write_text(json.dumps(summary))
        return c.docker.Result(0, "", "")

    monkeypatch.setattr(c, "prepare", prepare)
    monkeypatch.setattr(c.docker, "exists", lambda kind, name: name in state["containers"])
    monkeypatch.setattr(c.docker, "exec_", execute)
    monkeypatch.setattr(c.docker, "remove", lambda name: state["removed"].append(name))
    return entry, state


def test_continuation_preserves_container_and_aggregates(rig):
    entry, state = rig
    row = c.run_task(entry, "c-plain", "unit")
    assert row["outcome"] == "finished"
    assert state["prepared"] == 1 and len(state["removed"]) == 1
    # 10 + 3 task steps; the handoff turn's step is reported separately, its cost stays in the total.
    assert row["steps"] == 13 and row["tok_input"] == 200 and row["cost_usd"] == pytest.approx(0.2)
    meta = json.loads(row["summary_json"])
    assert meta["handoff_steps"] == 1 and meta["handoffs_written"] == 1 and meta["handoffs_missing"] == 0
    assert meta["handoff_cost_usd"] == pytest.approx(0.01)
    assert state["specs"][0]["budget"] == {"maxSteps": 10}
    assert state["specs"][1]["watchdog"]["hardMs"] == 900
    assert state["specs"][0]["stateDir"] != state["specs"][1]["stateDir"]
    assert state["specs"][0]["prompt"] == run.render_prompt(entry)
    assert state["specs"][1]["prompt"] == (run.render_prompt(entry) + c.CONTINUE + c.HANDOFF_INTRO
                                           + "HANDOFF: next step is X")
    for spec in state["specs"]:
        assert spec["wrapupPrompt"] == c.HANDOFF_PROMPT and spec["wrapupMaxSteps"] == c.HANDOFF_MAX_STEPS
    assert len(store.query("select * from task_sessions")) == 2
    assert c.run_task(entry, "c-plain", "unit") == row  # completed runs are idempotent


def test_long_handoff_is_cut_to_fixed_size(rig):
    entry, state = rig
    state["handoff"] = "x" * (c.HANDOFF_MAX_CHARS + 500)
    row = c.run_task(entry, "c-plain", "long")
    prompt = state["specs"][1]["prompt"]
    assert prompt.endswith("x" * c.HANDOFF_MAX_CHARS + c.HANDOFF_TRUNCATED)
    assert json.loads(row["summary_json"])["handoffs_truncated"] == 1


def test_missing_handoff_continues_without_one(rig):
    entry, state = rig
    state["handoff"] = None
    row = c.run_task(entry, "c-plain", "nohandoff")
    assert row["outcome"] == "finished"
    assert state["specs"][1]["prompt"] == run.render_prompt(entry) + c.CONTINUE
    assert json.loads(row["summary_json"])["handoffs_missing"] == 1


def test_handoff_settings_are_part_of_the_resume_fingerprint(rig, monkeypatch):
    entry, state = rig
    state["outcomes"] = ["budget_split", "harness_error"]
    c.run_task(entry, "c-plain", "fp")
    monkeypatch.setattr(c, "HANDOFF_PROMPT", "a different handoff prompt")
    with pytest.raises(ValueError, match="changed experiment configuration"):
        c.run_task(entry, "c-plain", "fp")


def test_task_total_limit_not_reset(rig):
    entry, state = rig
    state["outcomes"] = ["budget_split"]
    row = c.run_task(entry, "c-plain", "unit")
    assert row["outcome"] == "hard_timeout"
    assert len(state["specs"]) == 10  # not the old six-session cap
    assert row["agent_wall_ms"] == 1000


def test_timeout_patch_grade_does_not_turn_timeout_into_success(rig, monkeypatch):
    entry, state = rig
    state["outcomes"] = ["budget_split"]
    row = c.run_task(entry, "c-plain", "grade")
    monkeypatch.setattr(grade, "grade_patch", lambda *args: {"resolved": True, "applied": True,
        "f2p_passed": 1, "f2p_total": 1, "p2p_passed": 1, "p2p_total": 1})
    grade.grade_runs(only=row["run_id"], parallel=1)
    verdict = store.query("select * from grades")[0]
    assert verdict["resolved"] == 0
    assert json.loads(verdict["detail"])["patch_tests_resolved"] is True


def test_resume_only_at_confirmed_checkpoint(rig, monkeypatch):
    entry, state = rig
    real_save = c.save_checkpoint

    def save(path, data):
        real_save(path, data)
        if data["state"] == "checkpoint" and len(data["summaries"]) == 1:
            raise KeyboardInterrupt()

    monkeypatch.setattr(c, "save_checkpoint", save)
    with pytest.raises(KeyboardInterrupt):
        c.run_task(entry, "c-plain", "resume")
    monkeypatch.setattr(c, "save_checkpoint", real_save)
    assert c.run_task(entry, "c-plain", "resume")["outcome"] == "finished"
    assert state["prepared"] == 1


def test_uncertain_inflight_is_not_replayed(rig, monkeypatch):
    entry, _ = rig
    monkeypatch.setattr(c.docker, "exec_", lambda *a, **kw: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        c.run_task(entry, "c-plain", "crash")
    with pytest.raises(ValueError, match="uncertain"):
        c.run_task(entry, "c-plain", "crash")


def test_tenant_is_never_reused(rig):
    store.claim_tenant("tenant-1", "task-1")
    store.claim_tenant("tenant-1", "task-1")
    with pytest.raises(ValueError):
        store.claim_tenant("tenant-1", "task-2")
    with pytest.raises(ValueError):
        store.claim_tenant("tenant-2", "task-1")


def test_memory_credentials_never_in_spec(rig, monkeypatch):
    entry, state = rig
    claims = base64.urlsafe_b64encode(json.dumps({"org_id": "test-tenant"}).encode()).decode().rstrip("=")
    token = "header." + claims + ".signature"
    monkeypatch.setenv("BENCH_TASK_TOKEN", token)
    monkeypatch.setenv("VONIC_GATEWAY_URL", "http://benchmark.local")
    monkeypatch.setenv("VONIC_BECOS_URL", "http://benchmark.local/mcp")
    monkeypatch.setenv("BENCH_MEMORY_BACKEND", "agent@abc123")
    row = c.run_task(entry, "c-memory", "mem", "test-tenant", "BENCH_TASK_TOKEN")
    assert json.loads(row["summary_json"])["memory_backend"] == "agent@abc123"
    assert row["outcome"] == "finished"
    for spec in state["specs"]:
        assert token not in json.dumps(spec)
        assert spec["secretEnv"] == {"VONIC_BECOS_TOKEN": "BENCH_TASK_TOKEN"}
        # The memory arm gets the same handoff turn as the plain arm; the gate runs after it.
        assert spec["captureGate"] and spec["wrapupPrompt"] == c.HANDOFF_PROMPT
        assert spec["env"]["VONIC_AUTHOR_NAME"] == c.memory.AUTHOR_NAME
    assert c.HANDOFF_INTRO + "HANDOFF: next step is X" in state["specs"][1]["prompt"]
    monkeypatch.setenv("VONIC_BECOS_URL", "https://becos.ai/mcp")
    with pytest.raises(ValueError, match="forbidden"):
        c.validate_memory("BENCH_TASK_TOKEN", "test-tenant")


def test_failed_session_preserves_diagnostic_container(rig):
    entry, state = rig
    state["outcomes"] = ["harness_error"]
    assert c.run_task(entry, "c-plain", "bad")["outcome"] == "harness_error"
    assert not state["removed"]
    with pytest.raises(ValueError, match="uncertain"):
        c.run_task(entry, "c-plain", "bad")


def test_report_excludes_ungraded_pairs(rig):
    entry, _ = rig
    c.run_task(entry, "c-plain", "report")
    text = report.phasec()
    assert "excluded" in text and "ungraded" in text


def test_gate_requires_positive_exact_completed_count():
    path = settings.ROOT / "runner" / "capture_gate.py"
    spec = importlib.util.spec_from_file_location("capture_gate", path)
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    assert gate.completed({"completed": 1}, 1)
    assert not gate.completed({}, 1)
    assert not gate.completed({"completed": 1, "processing": 1}, 1)
    assert not gate.completed({"completed": 2}, 1)
    assert not gate.completed({"terminal_failed": 1}, 1)
    assert gate.unwrap({"content": [{"type": "text", "text": '{"ses_x":{"completed":1}}'}]}) == {"ses_x": {"completed": 1}}


def test_gate_waits_for_local_delivery_and_backend_completion(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("gate_unit", settings.ROOT / "runner" / "capture_gate.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    monkeypatch.setattr(sys, "path", list(sys.path))
    (tmp_path / "buffer.json").write_text("{}")
    clock = [0.0]
    loads, calls = [], []

    def load(_):
        loads.append(True)
        return {"session_id": "ses_test", "turns": [{"uploaded": len(loads) > 1, "seq": 0}]}

    def call(*args, **kwargs):
        calls.append(True)
        return {"structuredContent": {"ses_test": {"processing" if len(calls) == 1 else "completed": 1}}}

    monkeypatch.setitem(sys.modules, "capture", SimpleNamespace(_sessions_dir=lambda: str(tmp_path),
        _locked=lambda _: nullcontext(), _load_buffer=load, _event_id=lambda buf, turn: "ses_test:oc:immutable",
        _resolve_becos=lambda: ("fake", "not-logged"), _becos_identity_headers=lambda: {}))
    monkeypatch.setitem(sys.modules, "gbrain_client", SimpleNamespace(call_tool=call))
    monkeypatch.setattr(gate.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(gate.time, "sleep", lambda n: clock.__setitem__(0, clock[0] + n))
    result = gate.wait(str(tmp_path), "ses_test", 5000)
    assert len(loads) >= 3 and len(calls) == 2
    assert result["event_ids"] == ["ses_test:oc:immutable"]
    monkeypatch.setitem(sys.modules, "gbrain_client", SimpleNamespace(call_tool=lambda *a, **kw:
        {"structuredContent": {"ses_test": {}}}))
    with pytest.raises(TimeoutError):
        gate.wait(str(tmp_path), "ses_test", 1000)


def test_gate_waits_for_the_handoff_turn_too(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("gate_turns", settings.ROOT / "runner" / "capture_gate.py")
    gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gate)
    monkeypatch.setattr(sys, "path", list(sys.path))
    (tmp_path / "buffer.json").write_text("{}")
    clock = [0.0]
    turns = [[{"uploaded": True, "seq": 0}]]

    monkeypatch.setitem(sys.modules, "capture", SimpleNamespace(_sessions_dir=lambda: str(tmp_path),
        _locked=lambda _: nullcontext(), _load_buffer=lambda _: {"session_id": "ses_h", "turns": turns[0]},
        _event_id=lambda buf, turn: f"ses_h:{turn['seq']}",
        _resolve_becos=lambda: ("fake", "not-logged"), _becos_identity_headers=lambda: {}))
    monkeypatch.setitem(sys.modules, "gbrain_client", SimpleNamespace(call_tool=lambda *a, **kw:
        {"structuredContent": {"ses_h": {"completed": len(turns[0])}}}))
    monkeypatch.setattr(gate.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(gate.time, "sleep", lambda n: clock.__setitem__(0, clock[0] + n))
    # Main turn ingested, handoff turn not buffered yet: not complete.
    with pytest.raises(TimeoutError):
        gate.wait(str(tmp_path), "ses_h", 2000, min_turns=2)
    turns[0] = [{"uploaded": True, "seq": 0}, {"uploaded": True, "seq": 1}]
    clock[0] = 0.0
    assert gate.wait(str(tmp_path), "ses_h", 2000, min_turns=2)["event_ids"] == ["ses_h:0", "ses_h:1"]
