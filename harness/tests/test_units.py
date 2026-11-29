"""Unit tests that need no Docker, network or API key."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from bench import grade, network, probe, run, settings

ROOT = Path(__file__).resolve().parent.parent


def test_parse_log_pytest_ra_summary():
    log = """
============================= short test summary info ==============================
PASSED tests/test_a.py::TestA::test_one
FAILED tests/test_a.py::TestA::test_two - AssertionError: boom
SKIPPED [1] tests/test_b.py:10: skipped
ERROR tests/test_c.py::test_err - ValueError
"""
    results = grade.parse_log_pytest(log)
    assert results["tests/test_a.py::TestA::test_one"] == "passed"
    assert results["tests/test_a.py::TestA::test_two"] == "failed"
    assert results["tests/test_c.py::test_err"] == "error"


def test_verdict_requires_all_f2p_and_p2p():
    results = {"a": "passed", "b": "passed", "c": "failed"}
    assert grade.verdict(results, ["a"], ["b"])["resolved"] is True
    assert grade.verdict(results, ["a"], ["b", "c"])["resolved"] is False
    assert grade.verdict(results, ["a", "missing"], [])["resolved"] is False
    assert grade.verdict({"x": "PASS"}, ["x"], [])["resolved"] is True
    assert grade.verdict({}, [], [])["resolved"] is False  # no FAIL_TO_PASS: never counted as resolved


def test_multilang_lists_restricted_to_test_patch():
    record = {
        "dataset": "swe-bench-live-multilang",
        "test_patch": "diff --git a/m/src/test/java/XTest.java b/m/src/test/java/XTest.java\n",
        "FAIL_TO_PASS": ["p.XTest::a", "p.OtherTest::b"],
        "PASS_TO_PASS": ["p.XTest::c", "p.UrlTest::d"],
    }
    f2p, p2p = grade._restrict_to_test_patch(record)
    assert f2p == ["p.XTest::a"] and p2p == ["p.XTest::c"]
    # Non-MultiLang datasets are left untouched.
    record["dataset"] = "swe-rebench"
    assert grade._restrict_to_test_patch(record) == (record["FAIL_TO_PASS"], record["PASS_TO_PASS"])


def test_csharp_lists_restricted_to_test_patch():
    record = {
        "dataset": "swe-bench-live-multilang",
        "test_patch": "diff --git a/src/FormTests.cs b/src/FormTests.cs\n",
        "FAIL_TO_PASS": ["Ns.FormTests.Should_X", "Ns.OtherTests.Should_Y"],
        "PASS_TO_PASS": ["Ns.FormTests.Should_Z"],
    }
    assert grade._restrict_to_test_patch(record) == (["Ns.FormTests.Should_X"], ["Ns.FormTests.Should_Z"])


def test_bare_ids_kept_only_when_the_test_patch_names_them():
    # MudBlazor__MudBlazor-13104 shape: bare C# method names; the patch edits one test in DataGridTests.cs.
    record = {
        "dataset": "swe-bench-live-multilang",
        "test_patch": ("diff --git a/src/DataGridTests.cs b/src/DataGridTests.cs\n"
                       "@@ -2077,6 +2077,8 @@ public void FilterDefinitionEnum()\n+    Operator = FilterOperator.Enum.Empty\n"),
        "FAIL_TO_PASS": ["DebouncedTextFieldFormatChangeRerender", "FilterDefinitionEnum"],
        "PASS_TO_PASS": ["ListDenseInheritance(True,True,9)", "FilterDefinitionEnum(1)", "FilterDefinitionEnumX"],
    }
    assert grade._restrict_to_test_patch(record) == (["FilterDefinitionEnum"], ["FilterDefinitionEnum(1)"])
    # The real 13104 record lists two unrelated tests as F2P: scoping leaves none, so gold
    # validation drops the task instead of grading it on noise.
    record["FAIL_TO_PASS"] = ["DebouncedTextFieldFormatChangeRerender", "DataGridRowDetailInitiallyExpandedServerMultiple"]
    assert grade._restrict_to_test_patch(record)[0] == []


def test_java_test_classes():
    ids = ["p.A::x", "p.A$Inner::y", "p.B::z[1]", "tests/test_p.py::T::t", "Ns.C.M"]
    assert grade._java_test_classes(ids) == ["A", "B"]


def test_multilang_script_selects_only_graded_classes():
    record = {"dataset": "swe-bench-live-multilang", "base_commit": "deadbeef",
              "rebuild_cmds": ["true"], "test_cmds": ["./mvnw test"], "print_cmds": ["true"]}
    script = grade._script(record, [], ["p.McpTest::a"], ["p.McpTest::b"])
    assert "-fae" in script and "-Dtest=McpTest" in script
    assert "-Dsurefire.failIfNoSpecifiedTests=false" in script


def test_grade_script_tolerates_slow_package_downloads():
    # PyPSA__PyPSA-1404: `uv run pytest` rebuilds the project and timed out at uv's 30 s default.
    record = {"dataset": "swe-rebench", "base_commit": "deadbeef",
              "test_cmd": "uv run pytest --no-header -rA --tb=line --color=no -p no:cacheprovider"}
    script = grade._script(record, ["tests/test_x.py"], ["tests/test_x.py::t"], [])
    assert "UV_HTTP_TIMEOUT=600" in script and "PIP_DEFAULT_TIMEOUT=600" in script
    assert script.index("UV_HTTP_TIMEOUT") < script.index("uv run pytest")
    assert "uv run pytest --no-header -rA --tb=line --color=no -p no:cacheprovider tests/test_x.py" in script


def test_maven_fail_at_end():
    assert grade._maven_fail_at_end("cd /testbed && ./mvnw test") == "cd /testbed && ./mvnw -fae test"
    assert grade._maven_fail_at_end("cd /testbed && mvn test -Dx=1") == "cd /testbed && mvn -fae test -Dx=1"
    assert grade._maven_fail_at_end("./mvnw -fae test") == "./mvnw -fae test"


def test_patch_files_and_probe_score():
    patch = "diff --git a/src/x.py b/src/x.py\n--- a/src/x.py\n+++ b/src/x.py\n@@\ndiff --git a/lib/y.py b/lib/y.py\n"
    assert probe.patch_files(patch) == ["src/x.py", "lib/y.py"]
    # Named in the issue -> a hit but not a hidden hit -> not flagged.
    s = probe.score(["src/x.py"], ["src/x.py", "lib/y.py"], "error in src/x.py")
    assert s["hits"] == ["src/x.py"] and s["flagged"] is False
    # Not named anywhere in the issue -> flagged.
    s = probe.score(["./lib/y.py", "nope.py"], ["src/x.py", "lib/y.py"], "something breaks")
    assert s["hidden_hits"] == ["lib/y.py"] and s["flagged"] is True


def test_squid_conf_allows_only_listed_domains():
    conf = network.squid_conf([".openrouter.ai", "172.17.0.1"])
    assert "acl allowed_domains dstdomain .openrouter.ai" in conf and "acl allowed_ips dst 172.17.0.1" in conf
    lines = conf.splitlines()
    assert lines.index("http_access allow allowed_domains") < lines.index("http_access deny all")


def test_session_spec_phase1_shape():
    entry = {"instance_id": "o__r-1", "repo": "o/r", "rule": "A", "chain_position": 1, "problem_statement": "Bug {x} here"}
    spec = run.session_spec("p1-nomem-o__r-1-r1", entry, run.ARMS["p1-nomem"], "/opt/run/s1")
    assert spec["model"] == {"providerID": "openrouter", "id": "z-ai/glm-4.6", "variant": "thinking"}
    routing = spec["opencodeConfig"]["providers"]["openrouter"]["models"]["z-ai/glm-4.6"]["settings"]
    assert routing["provider"]["allow_fallbacks"] is False and routing["provider"]["order"] == ["novita"]
    assert routing["provider"]["quantizations"] == ["bf16"] and routing["usage"] == {"include": True}
    assert "plugins" not in spec["opencodeConfig"] and spec["pluginEnv"] is None and spec["expectPlugin"] is None
    denied = {p["action"] for p in spec["opencodeConfig"]["permissions"] if p["effect"] == "deny"}
    assert {"question", "becos_shared_handoff", "becos_project_switch", "becos_backfill_deliver"} <= denied
    assert spec["budget"] is None
    assert "Bug {x} here" in spec["prompt"]          # braces in issues survive formatting
    assert "OPENROUTER_API_KEY" in spec["forwardEnv"]
    assert "OPENROUTER_API_KEY" not in json.dumps(spec["env"])  # secrets never written into the spec


@pytest.mark.parametrize("name", ["pilot", "testrun", "benchmark"])
def test_manifest_has_no_grading_data(name):
    manifest = ROOT / "tasks" / f"{name}.jsonl"
    if not manifest.exists():
        pytest.skip("manifest not built")
    for line in manifest.read_text().splitlines():
        entry = json.loads(line)
        assert not {"patch", "test_patch", "FAIL_TO_PASS", "PASS_TO_PASS", "hints_text"} & set(entry)


def test_benchmark_selection_is_consistent():
    ids = [i for chain in settings.BENCHMARK_CHAINS for i in chain.instance_ids] + settings.BENCHMARK_INDEPENDENT
    assert len(ids) == len(set(ids))
    assert sum(len(chain.instance_ids) for chain in settings.BENCHMARK_CHAINS) == 37   # 13104 dropped (gold validation)
    manifest = ROOT / "tasks" / "benchmark.jsonl"
    if not manifest.exists():
        pytest.skip("manifest not built")
    entries = [json.loads(line) for line in manifest.read_text().splitlines()]
    assert sorted(e["instance_id"] for e in entries) == sorted(ids)
    for chain in settings.BENCHMARK_CHAINS:
        rows = [e for e in entries if e["chain_id"] == chain.chain_id]
        assert [e["chain_position"] for e in rows] == list(range(1, len(chain.instance_ids) + 1))
        assert [e["created_at"] for e in rows] == sorted(e["created_at"] for e in rows)
    independent = [e for e in entries if e["kind"] == "independent"]
    assert len({e["repo"].lower() for e in independent}) == len(independent)   # one control per repo


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def test_prepare_repo_removes_future_history(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))  # the script writes global git config
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t"); _git(repo, "config", "user.name", "t")
    (repo / "f.txt").write_text("v1\n"); _git(repo, "add", "."); _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD")
    (repo / "f.txt").write_text("v2-the-fix\n"); _git(repo, "commit", "-qam", "future fix")
    future = _git(repo, "rev-parse", "HEAD")
    _git(repo, "tag", "v9"); _git(repo, "branch", "other")
    (repo / "build.out").write_text("prebuilt\n")  # untracked file provided by the image
    out = subprocess.run(["bash", str(ROOT / "runner" / "prepare_repo.sh"), str(repo), base, "https://github.com/o/r.git"],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    report = json.loads(out.stdout)
    assert report["head"] == base and report["commits"] == 1 and report["pre_untracked_hidden"] == 1
    assert subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{future}^{{commit}}"], capture_output=True).returncode != 0
    assert _git(repo, "tag") == "" and _git(repo, "remote", "get-url", "origin") == "https://github.com/o/r.git"
    # The agent's change shows up in the extracted patch; the image's untracked file does not.
    (repo / "f.txt").write_text("agent\n"); (repo / "new.py").write_text("x = 1\n")
    patch = subprocess.run(["bash", str(ROOT / "runner" / "extract_patch.sh"), str(repo), base], capture_output=True, text=True).stdout
    assert "+agent" in patch and "new.py" in patch and "build.out" not in patch
