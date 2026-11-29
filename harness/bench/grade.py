"""Grading in a FRESH container per run (PLAN_prereqs.md P8). The agent's container is never reused.

Protocol (same as SWE-bench / SWE-bench Live):
  checkout base_commit -> apply model patch -> reset the test patch's files to base -> apply test patch ->
  run the tests -> parse the log -> resolved iff every FAIL_TO_PASS and every PASS_TO_PASS test passes.

SWE-rebench tasks: the row's install_config test_cmd on the test files touched by the test patch,
parsed with our port of SWE-bench's parse_log_pytest.
SWE-bench Live MultiLang tasks: the row's rebuild_cmds, test_cmds and print_cmds; the row's own
log_parser code is executed INSIDE the grading container with the bundled Python, because it is
dataset-supplied code. Grading containers use the default network (rebuild commands may restore
packages); they never run the agent.
"""
from __future__ import annotations

import json
import re
import shlex
import tempfile
import time
from pathlib import Path

from . import docker, settings, store
from .probe import patch_files
from .tasks import load_eval, load_manifest

PASS = {"pass", "passed", "ok", "success", "xfail"}

_PYTEST_STATUSES = ("PASSED", "FAILED", "SKIPPED", "ERROR", "XFAIL", "XPASS")


def parse_log_pytest(log: str) -> dict[str, str]:
    """Port of SWE-bench's parse_log_pytest for `pytest -rA` output: 'STATUS test_id[ - msg]'."""
    results: dict[str, str] = {}
    for line in log.splitlines():
        if not any(line.startswith(s) for s in _PYTEST_STATUSES):
            continue
        if line.startswith("FAILED"):
            line = line.replace(" - ", " ")
        parts = line.split()
        if len(parts) > 1:
            results[parts[1]] = parts[0].lower()
    # Also accept the verbose form 'tests/x.py::T::t PASSED [ 10%]'.
    for match in re.finditer(r"^(\S+::\S+)\s+(PASSED|FAILED|SKIPPED|ERROR|XFAIL|XPASS)\b", log, re.M):
        results.setdefault(match.group(1), match.group(2).lower())
    return results


def parse_log_pytest_nodeids(log: str) -> dict[str, str]:
    """`pytest -rA` summary keeping the whole node id, which may contain spaces in parametrize ids
    (synthetic tasks). SWE-rebench keeps parse_log_pytest: its test lists were made with it."""
    results: dict[str, str] = {}
    for line in log.splitlines():
        for status in _PYTEST_STATUSES:
            if line.startswith(status + " ") and "::" in line:
                node = line[len(status) + 1:]
                if status in ("FAILED", "ERROR"):
                    node = node.split(" - ", 1)[0]
                results[node.strip()] = status.lower()
                break
    return results


def _test_file_name(test_id: str) -> str | None:
    """Map a dataset test id to the basename of the file it lives in.

    pytest: 'tests/test_x.py::Test::t' -> 'test_x.py'
    Java:   'pkg.Class$Inner::t'       -> 'Class.java'
    C#:     'Ns.Class.Method'          -> 'Class.cs'
    """
    t = re.sub(r"\[[^\]]*\]$", "", test_id.strip())
    if "::" in t:
        head = t.split("::", 1)[0]
        if "/" in head or "\\" in head:
            return Path(head).name
        return head.split(".")[-1].split("$")[0] + ".java"
    parts = t.split(".")
    return parts[-2] + ".cs" if len(parts) >= 2 else None


def _restrict_to_test_patch(record: dict) -> tuple[list[str], list[str]]:
    """MultiLang's test lists are noisy: they include tests from other PRs.

    Keep only F2P/P2P tests that live in a file touched by the task's test patch, so grading uses
    the tests the fix is actually about. Other datasets are returned unchanged.
    """
    f2p, p2p = record.get("FAIL_TO_PASS") or [], record.get("PASS_TO_PASS") or []
    if record.get("dataset") != "swe-bench-live-multilang":
        return f2p, p2p
    test_patch = record.get("test_patch") or ""
    files = {Path(p).name for p in patch_files(test_patch)}
    if not files:
        return f2p, p2p

    def keep(test_id: str) -> bool:
        name = _test_file_name(test_id)
        if name is not None:
            return name in files
        # A bare id (e.g. a C# method name with no namespace/class) names no file. Keep it only if
        # the test patch itself mentions that test by name; otherwise it cannot be tied to the
        # task's tests and is treated like the other-PR noise this filter exists to remove.
        method = re.sub(r"\(.*\)$", "", test_id.strip())
        return bool(method) and re.search(rf"(?<![\w]){re.escape(method)}(?![\w])", test_patch) is not None

    return [t for t in f2p if keep(t)], [t for t in p2p if keep(t)]


def _java_test_classes(test_ids: list[str]) -> list[str]:
    """Simple class names of the Java tests in a test list (outer class for nested tests)."""
    classes: list[str] = []
    for test_id in test_ids:
        t = re.sub(r"\[[^\]]*\]$", "", test_id.strip())
        if "::" not in t:
            continue
        head = t.split("::", 1)[0]
        if "/" in head or "\\" in head:  # pytest id, not Java
            continue
        cls = head.split(".")[-1].split("$")[0]
        if cls not in classes:
            classes.append(cls)
    return classes


def _maven_fail_at_end(cmd: str) -> str:
    """Maven stops the reactor at the first failing module, so later modules' tests go missing.

    Add -fae so an unrelated failure (e.g. a network test earlier in the reactor) cannot mask the
    task's own module.
    """
    if "-fae" in cmd or "--fail-at-end" in cmd:
        return cmd
    return re.sub(r"(?<![\w./])((?:\./)?mvnw?)(?=\s)", r"\1 -fae", cmd, count=1)


def verdict(results: dict[str, str], f2p: list[str], p2p: list[str]) -> dict:
    ok = lambda t: str(results.get(t, "missing")).lower() in PASS
    f2p_passed = sum(ok(t) for t in f2p)
    p2p_passed = sum(ok(t) for t in p2p)
    return {"resolved": bool(f2p) and f2p_passed == len(f2p) and p2p_passed == len(p2p),
            "f2p_passed": f2p_passed, "f2p_total": len(f2p), "p2p_passed": p2p_passed, "p2p_total": len(p2p),
            "f2p_failing": [t for t in f2p if not ok(t)][:50], "p2p_failing": [t for t in p2p if not ok(t)][:50]}


# Grading may download packages: `uv run` re-syncs the project and rebuilds it in an isolated build
# environment (PyPSA__PyPSA-1404). uv's default 30 s HTTP timeout fails on a slow link, so gold
# validation would fail for network reasons. Raise the timeouts and retries; the dataset's own
# commands are unchanged.
_NET_ENV = """export UV_HTTP_TIMEOUT=600 UV_HTTP_RETRIES=10
export PIP_DEFAULT_TIMEOUT=600 PIP_RETRIES=10
"""

_APPLY = r"""
apply() {  # apply <patchfile>: git apply, then --reject-free 3way, then GNU patch with fuzz
  [ -s "$1" ] || return 0
  git apply --verbose "$1" && return 0
  git apply --verbose --3way "$1" && return 0
  patch --batch --fuzz=5 -p1 -i "$1" && return 0
  return 1
}
"""


def _script(record: dict, test_files: list[str], f2p: list[str], p2p: list[str]) -> str:
    repo = settings.REPO_PATH
    base = record["base_commit"]
    files = " ".join(shlex.quote(f) for f in test_files)
    head = f"""set -u
{_NET_ENV}cd {repo}
git config --global --add safe.directory {repo} >/dev/null 2>&1 || true
git checkout -q -f {base}
{_APPLY}
if apply /grade/model.patch; then echo APPLIED_MODEL=1; else echo APPLIED_MODEL=0; exit 0; fi
{f"git checkout -q {base} -- {files} 2>/dev/null || true" if files else ""}
if apply /grade/test.patch; then echo APPLIED_TEST=1; else echo APPLIED_TEST=0; exit 0; fi
"""
    if record["dataset"] == "becos-synthetic":
        # The task's own command runs the whole suite: hidden tests (added by test.patch) and the
        # visible ones (PASS_TO_PASS) live in the same tests/ directory.
        return head + f"""
{record['test_cmd']} > /grade/test-output.log 2>&1
echo TESTS_EXIT=$?
"""
    if record["dataset"] == "swe-rebench":
        tests = [f for f in test_files if f.endswith(".py")]
        # Some rows' test_cmd already names the test files; only append when it does not.
        if any(t in record["test_cmd"] for t in tests):
            tests = []
        return head + f"""
[ -f /opt/miniconda3/bin/activate ] && source /opt/miniconda3/bin/activate testbed 2>/dev/null || true
{record['test_cmd']} {" ".join(shlex.quote(t) for t in tests)} > /grade/test-output.log 2>&1
echo TESTS_EXIT=$?
"""
    rebuild = "\n".join(record.get("rebuild_cmds") or [])
    test = "\n".join(record.get("test_cmds") or [])
    if record["dataset"] == "swe-bench-live-multilang":
        test = _maven_fail_at_end(test)
        classes = _java_test_classes(f2p + p2p)
        if classes and re.search(r"(?:^|[\s;&|])(?:\./)?mvnw?\s", test):
            # Run only the classes we grade. Running the whole reactor lets unrelated tests (e.g.
            # a network test) fail and make Maven skip dependent modules, leaving stale reports.
            test += f" -Dtest={','.join(classes)} -DfailIfNoTests=false -Dsurefire.failIfNoSpecifiedTests=false"
    show = "\n".join(record.get("print_cmds") or [])
    return head + f"""
( {rebuild} ) > /grade/rebuild.log 2>&1; echo REBUILD_EXIT=$?
( {test} ) > /grade/test-run.log 2>&1; echo TESTS_EXIT=$?
( {show} ) > /grade/test-output.log 2>&1
cat > /grade/parse.py <<'PYEOF'
import json, sys
src = open('/grade/parser.py').read()
ns = {{}}
exec(src, ns)
log = open('/grade/test-output.log', errors='replace').read()
print(json.dumps(ns['parser'](log)))
PYEOF
{settings.BENCH_MOUNT}/python/bin/python3 /grade/parse.py > /grade/results.json 2>/grade/parse.err; echo PARSE_EXIT=$?
"""


def grade_patch(instance_id: str, patch: str, label: str, timeout: float = 5400) -> dict:
    """Grade one patch for one task. Returns the verdict plus apply/exit details."""
    record = load_eval(instance_id)
    f2p, p2p = _restrict_to_test_patch(record)
    test_files = patch_files(record["test_patch"])
    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix=f"grade-{label}-") as tmp:
        d = Path(tmp)
        (d / "model.patch").write_text(patch if patch.endswith("\n") or not patch else patch + "\n")
        (d / "test.patch").write_text(record["test_patch"])
        if record.get("log_parser_code"):
            (d / "parser.py").write_text(record["log_parser_code"])
        (d / "grade.sh").write_text(_script(record, test_files, f2p, p2p))
        name = f"bench-grade-{instance_id}-{label}".lower().replace("/", "_")[:120]
        docker.remove(name)
        docker.pull(record["docker_image"])
        try:
            docker.docker("run", "-d", "--name", name, "--platform", docker.PLATFORM, "--init", "--network", "bridge",
                          "--entrypoint", "sleep", "--cpus", settings.CONTAINER_CPUS, "--memory", settings.CONTAINER_MEMORY,
                          "-v", f"{settings.BUNDLE}:{settings.BENCH_MOUNT}:ro", "-v", f"{d}:/grade",
                          record["docker_image"], "infinity")
            out = docker.exec_(name, "bash", "/grade/grade.sh", timeout=timeout)
        finally:
            docker.remove(name)
        markers = dict(re.findall(r"^(APPLIED_MODEL|APPLIED_TEST|TESTS_EXIT|REBUILD_EXIT|PARSE_EXIT)=(\d+)$", out.stdout, re.M))
        log = (d / "test-output.log").read_text(errors="replace") if (d / "test-output.log").exists() else ""
        if record["dataset"] == "swe-rebench":
            results = parse_log_pytest(log)
        elif record["dataset"] == "becos-synthetic":
            results = parse_log_pytest_nodeids(log)
        else:
            try:
                results = json.loads((d / "results.json").read_text())
            except Exception:
                results = {}
        applied = markers.get("APPLIED_MODEL") == "1" and markers.get("APPLIED_TEST") == "1"
        v = verdict(results if applied else {}, f2p, p2p)
        v.update({"applied": applied, "markers": markers, "parsed_tests": len(results),
                  "f2p_selected": len(f2p), "p2p_selected": len(p2p),
                  "grade_ms": int((time.time() - t0) * 1000), "log_tail": log[-3000:]})
        return v


def grade_runs(only: str | None = None, regrade: bool = False, parallel: int = 2) -> None:
    from concurrent.futures import ThreadPoolExecutor

    graded = {r["run_id"] for r in store.query("select run_id from grades")}
    runs = store.query("select run_id, instance_id, outcome, phase from runs where outcome != 'harness_error'")
    todo = [r for r in runs if (regrade or r["run_id"] not in graded) and (not only or only in r["run_id"])]
    print(f"grading {len(todo)} runs")

    def one(r):
        patch_path = settings.RUNS / r["run_id"] / "model.patch"
        patch = patch_path.read_text() if patch_path.exists() else ""
        if not patch.strip():
            v = {"resolved": False, "applied": False, "f2p_passed": 0, "f2p_total": 0, "p2p_passed": 0, "p2p_total": 0,
                 "grade_ms": 0, "note": "empty patch"}
        else:
            v = grade_patch(r["instance_id"], patch, r["run_id"][-40:])
        if r["outcome"] in {"hard_timeout", "stalled_idle"}:
            # Every phase: a task stopped by the watchdog is unresolved at full cost (docs/PLAN.md).
            # The patch's test verdict is kept for diagnosis only.
            v["patch_tests_resolved"] = v["resolved"]
            v["resolved"] = False
        store.upsert("grades", {"run_id": r["run_id"], "instance_id": r["instance_id"], "resolved": int(v["resolved"]),
                                "applied": int(v.get("applied", False)), "f2p_passed": v["f2p_passed"],
                                "f2p_total": v["f2p_total"], "p2p_passed": v["p2p_passed"], "p2p_total": v["p2p_total"],
                                "grade_ms": v.get("grade_ms", 0), "detail": json.dumps(v)[:20000]})
        print(f"{r['run_id']}: resolved={v['resolved']} applied={v.get('applied')}")

    with ThreadPoolExecutor(max_workers=parallel) as pool:
        list(pool.map(one, todo))


def validate_gold(only: str | None = None, parallel: int = 2) -> list[dict]:
    """Every pilot task: real upstream fix must resolve, an empty patch must not (PLAN_prereqs.md P8)."""
    from concurrent.futures import ThreadPoolExecutor

    entries = [e for e in load_manifest() if not only or only in e["instance_id"] or only == e["repo"]]

    def one(entry):
        record = load_eval(entry["instance_id"])
        gold = grade_patch(entry["instance_id"], record["patch"], "gold")
        empty = {"resolved": False, "applied": True, "note": "empty patch is unresolved by definition"}
        if record["FAIL_TO_PASS"]:
            # Run the empty patch for real once: FAIL_TO_PASS tests must fail without the fix.
            empty = grade_patch(entry["instance_id"], "", "empty")
        rows = []
        for label, v in (("gold", gold), ("empty", empty)):
            store.upsert("gold_validation", {"instance_id": entry["instance_id"], "label": label,
                                             "resolved": int(v["resolved"]), "applied": int(v.get("applied", False)),
                                             "detail": json.dumps(v)[:20000]})
            rows.append((label, v["resolved"]))
        ok = gold["resolved"] and not empty["resolved"]
        print(f"{entry['instance_id']}: gold={gold['resolved']} empty={empty['resolved']} -> {'OK' if ok else 'DROP'}")
        return {"instance_id": entry["instance_id"], "ok": ok}

    with ThreadPoolExecutor(max_workers=parallel) as pool:
        return list(pool.map(one, entries))
