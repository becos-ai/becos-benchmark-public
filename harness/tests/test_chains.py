"""Phase B (memory chains vs frozen A baselines) with a fake container and driver.
No Docker, network, model or becos calls."""
import base64
import json

import pytest

from bench import baseline, chains, grade, memory, report, run, settings, store

TENANT = "tenant-sqlglot"


def _token(org_id: str) -> str:
    claims = base64.urlsafe_b64encode(json.dumps({"org_id": org_id}).encode()).decode().rstrip("=")
    return f"header.{claims}.signature"


def _entry(iid, chain_id, repo, position, created):
    return {"instance_id": iid, "repo": repo, "rule": "A", "kind": "chain", "chain_id": chain_id,
            "chain_position": position, "created_at": created, "base_commit": f"base-{iid}",
            "docker_image": "fake", "problem_statement": f"fix {iid}"}


ENTRIES = [
    _entry("tobymao__sqlglot-1", "sqlglot", "tobymao/sqlglot", 1, "2025-10-02"),
    _entry("tobymao__sqlglot-2", "sqlglot", "tobymao/sqlglot", 2, "2025-10-03"),
    _entry("tobymao__sqlglot-3", "sqlglot", "tobymao/sqlglot", 3, "2025-10-04"),
    _entry("langchain4j__langchain4j-1", "langchain4j", "langchain4j/langchain4j", 1, "2025-10-02"),
]


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(settings, "RESULTS", tmp_path / "results")
    bundle = tmp_path / "bundle"
    (bundle / "scripts").mkdir(parents=True)
    (bundle / "scripts" / "capture_gate.py").write_text("")
    (bundle / "VERSIONS").write_text("built_at: 2026-01-01T00:00:00Z\nopencode: fake\nplugin: fake\n")
    monkeypatch.setattr(settings, "BUNDLE", bundle)
    manifest = tmp_path / "benchmark.jsonl"
    manifest.write_text("".join(json.dumps(e) + "\n" for e in ENTRIES))
    monkeypatch.setattr(settings, "MANIFEST", manifest)
    monkeypatch.setenv(settings.API_KEY_ENV, "fake-model-key")
    monkeypatch.setenv("BENCH_TOKEN", _token(TENANT))
    monkeypatch.setenv("VONIC_GATEWAY_URL", "https://dev.becos.ai")
    monkeypatch.setenv("VONIC_BECOS_URL", "https://dev.becos.ai/mcp")
    monkeypatch.setenv("BENCH_MEMORY_BACKEND", "dev-images-1")
    monkeypatch.setattr(run, "_container_path_env", lambda _: {})
    monkeypatch.setattr(run.network, "proxy_env", lambda: {})
    monkeypatch.setattr(chains.network, "up", lambda: None)
    monkeypatch.setattr(run.docker, "remove", lambda name: None)
    state = {"runs": [], "forwarded": [], "outcome": {}, "receipt": True, "recall": {}, "crash": None, "dropped": {}}

    def prepare(name, entry, run_dir):
        return 5, 0

    def execute(name, *cmd, **kwargs):
        if "extract_patch.sh" in " ".join(cmd):
            return run.docker.Result(0, "+patch\n", "")
        run_id = next(r for r in state["runs_pending"] if name.endswith(r.lower()))
        if state["crash"] == run_id:
            raise KeyboardInterrupt()
        spec = json.loads((settings.RUNS / run_id / "spec.json").read_text())
        state["runs"].append((run_id, spec))
        state["forwarded"].append(kwargs.get("env_from_host"))
        s1 = settings.RUNS / run_id / "s1"
        (s1 / "out").mkdir(parents=True, exist_ok=True)
        iid = run_id.split("-", 3)[-1] if run_id.startswith("b-") else run_id[len("p1-nomem-"):-3]
        if iid in state["recall"]:
            log = s1 / "state" / "cache" / "codecollab" / "recall.log"
            log.parent.mkdir(parents=True)
            log.write_text(state["recall"][iid])
        summary = {"outcome": state["outcome"].get(iid, "finished"), "wallMs": 2000, "mainTurn": {"wallMs": 1000},
                   "ingestWaitMs": 300, "metrics": {"steps": 5, "costUSD": 0.5 if run_id.startswith("b-") else 1.0,
                                                    "tokens": {"input": 100}}}
        if spec.get("captureGate") and state["receipt"]:
            summary["captureReceipt"] = {"status": "completed", "event_ids": ["e1"]}
        if iid in state["dropped"]:
            # Shape of a real driver summary when the plugin dropped an over-long main session: the
            # turn ended normally, then the gate timed out (MudBlazor__MudBlazor-13109 in r01).
            steps, end = state["dropped"][iid]
            summary.update(outcome="harness_error", turnEnd=end, mainTurn={"wallMs": 1000, "steps": steps},
                           notes=["harness error: Error: capture/ingestion gate failed; task cannot continue\n    at main"])
            summary.pop("captureReceipt", None)
            summary["metrics"]["steps"] = steps
        (s1 / "out" / "summary.json").write_text(json.dumps(summary))
        return run.docker.Result(0, "", "")

    real_run_one = run.run_one

    def run_one(entry, arm_key, rep, **kwargs):
        rid = kwargs.get("run_id") or f"{run.ARMS[arm_key].phase}-{run.ARMS[arm_key].name}-{entry['instance_id']}-r{rep}"
        state["runs_pending"] = [rid]
        return real_run_one(entry, arm_key, rep, **kwargs)

    monkeypatch.setattr(run, "prepare_container", prepare)
    monkeypatch.setattr(run.docker, "exec_", execute)
    monkeypatch.setattr(run, "run_one", run_one)
    return state


def _phase_a(state, resolved=1, skip=()):
    for entry in ENTRIES:
        if entry["instance_id"] in skip:
            continue
        row = run.run_one(entry, "p1-nomem", 1)
        store.upsert("grades", {"run_id": row["run_id"], "instance_id": entry["instance_id"], "resolved": resolved})


def test_freeze_requires_every_chain_baseline_and_is_immutable(rig):
    _phase_a(rig, skip={"tobymao__sqlglot-3"})
    with pytest.raises(ValueError, match="no A run"):
        baseline.freeze()
    frozen = baseline.freeze(allow_missing=True)
    assert set(frozen["missing"]) == {"tobymao__sqlglot-3"}
    assert baseline.freeze(allow_missing=True)["frozen_at"] == frozen["frozen_at"]   # idempotent
    _phase_a(rig, skip={"tobymao__sqlglot-1", "tobymao__sqlglot-2", "langchain4j__langchain4j-1"})
    with pytest.raises(ValueError, match="already exists"):
        baseline.freeze()


def test_freeze_rejects_infra_and_other_configuration(rig, monkeypatch):
    rig["outcome"]["tobymao__sqlglot-2"] = "execution_failed"
    _phase_a(rig)
    assert "rerun" in baseline.collect()["missing"]["tobymao__sqlglot-2"]
    (settings.BUNDLE / "VERSIONS").write_text("opencode: other\n")
    missing = baseline.collect()["missing"]
    assert len(missing) == 4
    assert all("configuration" in why for iid, why in missing.items() if iid != "tobymao__sqlglot-2")


def test_chain_runs_in_order_with_memory_spec_and_no_credentials_on_disk(rig):
    _phase_a(rig)
    baseline.freeze()
    a_forward = list(run.FORWARD_ENV)
    rows = chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")
    assert [r["instance_id"] for r in rows] == ["tobymao__sqlglot-1", "tobymao__sqlglot-2", "tobymao__sqlglot-3"]
    assert run.FORWARD_ENV == a_forward   # the shared A list is never mutated by memory arms
    for run_id, spec in rig["runs"][-3:]:
        assert run_id.startswith("b-memory-r01-")
        assert spec["secretEnv"] == {"VONIC_BECOS_TOKEN": "BENCH_TOKEN"}
        assert spec["captureGate"] and spec["wrapupPrompt"] is None and spec["budget"] is None
        assert spec["env"]["VONIC_CODECOLLAB_RECALL_INJECT"] == "1"
        # Without an author the plugin never delivers the turn (B.4 trial t02).
        assert spec["env"]["VONIC_AUTHOR_NAME"] == memory.AUTHOR_NAME
        assert _token(TENANT) not in json.dumps(spec)
    assert rig["forwarded"][-1] == [settings.API_KEY_ENV, *memory.MEMORY_ENV, "BENCH_TOKEN"]
    for path in settings.RUNS.rglob("*"):
        if path.is_file():
            assert _token(TENANT) not in path.read_text(errors="replace")
    # Resuming a finished chain does nothing; the tenant stays bound to this chain and exercise.
    assert chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN") == []
    with pytest.raises(ValueError, match="tenant"):
        chains.run_chain("sqlglot", "r02", TENANT, "BENCH_TOKEN")


def test_stop_after_then_continue_in_same_tenant(rig):
    _phase_a(rig)
    baseline.freeze()
    assert len(chains.run_chain("sqlglot", "t01", TENANT, "BENCH_TOKEN", stop_after=2)) == 2
    rest = chains.run_chain("sqlglot", "t01", TENANT, "BENCH_TOKEN")
    assert [r["chain_position"] for r in rest] == [3]


def test_b_refuses_without_freeze_or_with_changed_configuration(rig):
    with pytest.raises(ValueError, match="not frozen"):
        chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")
    _phase_a(rig)
    baseline.freeze()
    (settings.BUNDLE / "VERSIONS").write_text("opencode: upgraded\n")
    with pytest.raises(ValueError, match="changed"):
        chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")


def test_timeout_continues_but_infra_failure_aborts(rig):
    _phase_a(rig)
    baseline.freeze()
    rig["outcome"].update({"tobymao__sqlglot-1": "hard_timeout", "tobymao__sqlglot-2": "execution_failed"})
    rows = chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")
    assert [r["outcome"] for r in rows] == ["hard_timeout", "execution_failed"]   # task 3 never ran
    with pytest.raises(ValueError, match="aborted"):
        chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")


def test_missing_capture_receipt_aborts(rig):
    _phase_a(rig)
    baseline.freeze()
    rig["receipt"] = False
    rows = chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")
    assert len(rows) == 1 and rows[0]["outcome"] == "harness_error"
    assert "receipt" in rows[0]["notes"]


GATE_NOTE = "harness error: Error: capture/ingestion gate failed; task cannot continue\n    at main"


def test_capture_dropped_rule_is_narrow():
    base = {"outcome": "harness_error", "mainTurn": {"steps": 164}, "turnEnd": {"kind": "succeeded"}, "notes": [GATE_NOTE]}
    assert memory.capture_dropped(base) == "finished"
    assert memory.capture_dropped({**base, "turnEnd": "idle"}) == "stalled_idle"
    assert memory.capture_dropped({**base, "turnEnd": "hard"}) == "hard_timeout"
    assert memory.capture_dropped({**base, "mainTurn": {"steps": memory.PLUGIN_COLLECTOR_STEP_LIMIT}}) is None
    assert memory.capture_dropped({**base, "turnEnd": {"kind": "failed"}}) is None        # provider failure stays infra
    assert memory.capture_dropped({**base, "turnEnd": {"kind": "interrupted"}}) is None
    assert memory.capture_dropped({**base, "notes": ["harness error: Error: event stream did not attach"]}) is None
    assert memory.capture_dropped({**base, "notes": [GATE_NOTE, "harness error: second"]}) is None
    assert memory.capture_dropped({**base, "captureReceipt": {"status": "completed"}}) is None
    assert memory.capture_dropped({**base, "outcome": "finished"}) is None


def test_capture_dropped_task_is_graded_and_chain_continues(rig, monkeypatch):
    _phase_a(rig)
    baseline.freeze()
    rig["dropped"]["tobymao__sqlglot-2"] = (164, {"kind": "succeeded"})
    rows = chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")
    assert [r["outcome"] for r in rows] == ["finished", "finished", "finished"]    # task 3 still ran
    meta = json.loads(rows[1]["summary_json"])
    assert meta["capture_dropped"]["main_steps"] == 164 and meta["capture_dropped"]["agent_outcome"] == "finished"
    assert rows[1]["notes"].startswith("capture dropped")
    monkeypatch.setattr(grade, "grade_patch", lambda *args: {"resolved": True, "applied": True,
        "f2p_passed": 1, "f2p_total": 1, "p2p_passed": 1, "p2p_total": 1})
    grade.grade_runs(only="b-memory-r01-", parallel=1)
    assert len(store.query("select * from grades where run_id like 'b-memory-r01-%'")) == 3
    text = report.phaseb()
    assert "r01 sqlglot pos 2 tobymao__sqlglot-2: 164 main steps > 128" in text
    assert "B outcome harness_error" not in text


def test_chain_aborted_on_dropped_session_resumes_in_same_tenant(rig, monkeypatch):
    _phase_a(rig)
    baseline.freeze()
    rig["dropped"]["tobymao__sqlglot-2"] = (164, {"kind": "succeeded"})
    with monkeypatch.context() as old_code:                               # harness code before this fix
        old_code.setattr(memory, "capture_dropped", lambda summary: None)
        rows = chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")
    assert [r["outcome"] for r in rows] == ["finished", "harness_error"]
    assert chains.abort_check("r01", "sqlglot").startswith("sqlglot: eligible: tobymao__sqlglot-2 reclassifies as finished")
    assert chains.abort_check("r01", "langchain4j") == "langchain4j: no chain journal"
    with pytest.raises(ValueError, match="resume-capture-dropped"):
        chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")
    rest = chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN", resume_capture_dropped_abort=True)
    assert [r["instance_id"] for r in rest] == ["tobymao__sqlglot-3"]          # positions 1-2 not rerun
    stored = store.query("select * from runs where run_id='b-memory-r01-tobymao__sqlglot-2'")[0]
    assert stored["outcome"] == "finished"
    assert json.loads(stored["summary_json"])["capture_dropped"]["reclassified_after_abort"] is True
    journal = json.loads((settings.RUNS / "b-r01-sqlglot" / "chain.json").read_text())
    assert journal["aborted"] is None and journal["resumed"][0]["task"] == "tobymao__sqlglot-2"
    assert all(state == "done" for state in journal["tasks"].values())
    with pytest.raises(ValueError, match="did not abort"):
        chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN", resume_capture_dropped_abort=True)


def test_resume_refuses_other_aborts_and_missing_patch(rig, monkeypatch):
    _phase_a(rig)
    baseline.freeze()
    rig["outcome"]["tobymao__sqlglot-2"] = "execution_failed"
    chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")
    assert "NOT eligible" in chains.abort_check("r01", "sqlglot")
    with pytest.raises(ValueError, match="not the plugin step-limit drop"):
        chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN", resume_capture_dropped_abort=True)
    # Eligible abort, but the agent's patch was not saved: it could not be graded, so no resume.
    monkeypatch.setenv("BENCH_TOKEN", _token("tenant-l4j"))
    rig["dropped"]["langchain4j__langchain4j-1"] = (200, {"kind": "succeeded"})
    with monkeypatch.context() as old_code:
        old_code.setattr(memory, "capture_dropped", lambda summary: None)
        chains.run_chain("langchain4j", "r01", "tenant-l4j", "BENCH_TOKEN")
    (settings.RUNS / "b-memory-r01-langchain4j__langchain4j-1" / "model.patch").unlink()
    with pytest.raises(ValueError, match="model.patch is missing"):
        chains.run_chain("langchain4j", "r01", "tenant-l4j", "BENCH_TOKEN", resume_capture_dropped_abort=True)


def test_recall_in_first_task_means_tenant_not_empty(rig):
    _phase_a(rig)
    baseline.freeze()
    rig["recall"]["tobymao__sqlglot-1"] = "2026-01-01T00:00:00  oc/v1  source=x mode=y  inject  42c  prompt='p'  ::  old memory\n"
    rows = chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")
    assert len(rows) == 1
    with pytest.raises(ValueError, match="not empty"):
        chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")


def test_crash_mid_task_is_uncertain_not_replayed(rig):
    _phase_a(rig)
    baseline.freeze()
    rig["crash"] = "b-memory-r01-tobymao__sqlglot-2"
    with pytest.raises(KeyboardInterrupt):
        chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")
    rig["crash"] = None
    with pytest.raises(ValueError, match="uncertain"):
        chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")


def test_chain_order_and_names_are_validated(rig):
    with pytest.raises(ValueError, match="unknown chain"):
        chains.chain_tasks("nope")
    bad = [dict(ENTRIES[0], created_at="2025-12-01"), ENTRIES[1]]
    settings.MANIFEST.write_text("".join(json.dumps(e) + "\n" for e in bad))
    with pytest.raises(ValueError, match="created_at"):
        chains.chain_tasks("sqlglot")


def test_recall_stats_parsing(tmp_path):
    log = tmp_path / "state" / "cache" / "codecollab" / "recall.log"
    log.parent.mkdir(parents=True)
    log.write_text("t  oc/v1  s m  inject  120c  prompt='a'  ::  sqlglot parser fix and the langchain4j client\n"
                   "t  oc/v1  s m  empty\n"
                   "t  oc/v1  s m  inject  30c  prompt='b'  ::  more sqlglot\n")
    stats = memory.recall_stats(tmp_path, "tobymao/sqlglot")
    assert stats == {"log_present": True, "injections": 2, "chars": 150, "foreign_mentions": ["langchain4j"]}
    assert memory.recall_stats(tmp_path / "missing", "tobymao/sqlglot")["log_present"] is False


def test_phaseb_report_pairs_with_frozen_a_and_lists_exclusions(rig):
    _phase_a(rig, skip={"tobymao__sqlglot-3"})
    baseline.freeze(allow_missing=True)
    rows = chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")
    for row in rows[:2]:
        store.upsert("grades", {"run_id": row["run_id"], "instance_id": row["instance_id"], "resolved": 1})
    text = report.phaseb()
    assert "| all chains, positions >= 2 | 1 | 0.500 | 0.500 |" in text
    assert "| position 1 (no predecessor memory) | 1 |" in text
    assert "tobymao__sqlglot-3: no frozen A baseline (no A run)" in text
    # Regrading an A baseline after the freeze excludes the pair instead of silently changing it.
    store.upsert("grades", {"run_id": "p1-nomem-tobymao__sqlglot-2-r1", "instance_id": "tobymao__sqlglot-2", "resolved": 0})
    assert "A record changed or regraded after the freeze" in report.phaseb()


def test_watchdog_outcomes_are_unresolved_in_every_phase(rig, monkeypatch):
    rig["outcome"]["tobymao__sqlglot-1"] = "hard_timeout"
    _phase_a(rig)
    monkeypatch.setattr(grade, "grade_patch", lambda *args: {"resolved": True, "applied": True,
        "f2p_passed": 1, "f2p_total": 1, "p2p_passed": 1, "p2p_total": 1})
    grade.grade_runs(only="p1-nomem-tobymao__sqlglot-1-r1", regrade=True, parallel=1)
    verdict = store.query("select * from grades where run_id='p1-nomem-tobymao__sqlglot-1-r1'")[0]
    assert verdict["resolved"] == 0 and json.loads(verdict["detail"])["patch_tests_resolved"] is True


@pytest.mark.parametrize("url", ["https://becos.ai/mcp", "https://www.becos.ai/mcp", "https://api.becos.ai/mcp",
                                 "https://BECOS.AI./mcp", "https://x.dev.becos.ai/mcp"])
def test_production_hosts_refused(rig, monkeypatch, url):
    monkeypatch.setenv("VONIC_GATEWAY_URL", url.rsplit("/", 1)[0])
    monkeypatch.setenv("VONIC_BECOS_URL", url)
    with pytest.raises(ValueError, match="forbidden"):
        memory.validate_memory("BENCH_TOKEN", TENANT)


def test_dev_host_rules(rig, monkeypatch):
    memory.validate_memory("BENCH_TOKEN", TENANT)            # https://dev.becos.ai is allowed
    monkeypatch.setenv("VONIC_BECOS_URL", "http://dev.becos.ai/mcp")
    monkeypatch.setenv("VONIC_GATEWAY_URL", "http://dev.becos.ai")
    with pytest.raises(ValueError, match="https"):
        memory.validate_memory("BENCH_TOKEN", TENANT)
    monkeypatch.setenv("VONIC_GATEWAY_URL", "https://dev.becos.ai")
    monkeypatch.setenv("VONIC_BECOS_URL", "https://other.example/mcp")
    with pytest.raises(ValueError, match="same backend host"):
        memory.validate_memory("BENCH_TOKEN", TENANT)


def test_backend_label_required_and_change_mid_chain_refused(rig, monkeypatch):
    _phase_a(rig)
    baseline.freeze()
    monkeypatch.delenv("BENCH_MEMORY_BACKEND")
    with pytest.raises(ValueError, match="BENCH_MEMORY_BACKEND"):
        chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")
    monkeypatch.setenv("BENCH_MEMORY_BACKEND", "dev-images-1")
    rows = chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN", stop_after=1)
    assert json.loads(rows[0]["summary_json"])["memory_backend"] == "dev-images-1"
    monkeypatch.setenv("BENCH_MEMORY_BACKEND", "dev-images-2")
    with pytest.raises(ValueError, match="backend changed"):
        chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")


def test_report_warns_when_backends_differ(rig, monkeypatch):
    _phase_a(rig)
    baseline.freeze()
    rows = chains.run_chain("sqlglot", "r01", TENANT, "BENCH_TOKEN")
    monkeypatch.setenv("BENCH_MEMORY_BACKEND", "dev-images-2")
    monkeypatch.setenv("BENCH_TOKEN", _token("tenant-l4j"))
    rows += chains.run_chain("langchain4j", "r01", "tenant-l4j", "BENCH_TOKEN")
    for row in rows:
        store.upsert("grades", {"run_id": row["run_id"], "instance_id": row["instance_id"], "resolved": 1})
    text = report.phaseb()
    assert "used 2 memory backend versions" in text


def test_mint_script_host_rule_matches_harness():
    import ast
    source = (settings.ROOT / "runner" / "mint_bench_token.py").read_text()
    tree = ast.parse(source)
    wanted = {"DEV_HOST", "forbidden_host"}
    namespace = {}
    nodes = [n for n in tree.body if (isinstance(n, ast.Assign) and n.targets[0].id in wanted)
             or (isinstance(n, ast.FunctionDef) and n.name in wanted) or isinstance(n, ast.ImportFrom)
             and n.module == "urllib.parse"]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "mint", "exec"), namespace)
    for url in ["https://becos.ai/x", "https://www.becos.ai", "https://api.becos.ai/codecollab-authorize"]:
        assert namespace["forbidden_host"](url)
    for url in ["https://dev.becos.ai/codecollab-authorize", "", "http://localhost:5173/x"]:
        assert not namespace["forbidden_host"](url)
