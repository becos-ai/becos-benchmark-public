"""Container end-to-end check of the Phase 1 run path WITHOUT a real model or API key.

  uv run python tests/e2e_container.py

Builds a tiny git repo image (with a 'future' commit that must disappear), starts the fake model on
the host, allows only the Docker bridge gateway through the egress proxy, and runs bench.run.run_one:
container -> prepare_repo -> move to internal network -> driver + OpenCode V2 (Phase 1: no becos plugin)
inside the container -> patch extraction -> results row. Needs Docker and a built bundle.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
tmp = Path(tempfile.mkdtemp(prefix="bench-e2e-"))
for key, sub in (("BENCH_DATA", "data"), ("BENCH_RUNS", "runs"), ("BENCH_RESULTS", "results")):
    os.environ[key] = str(tmp / sub)
os.environ.setdefault("BENCH_CPUS", "2")
os.environ.setdefault("BENCH_MEMORY", "2g")
sys.path.insert(0, str(ROOT))

from bench import docker, network, run, settings, store  # noqa: E402

IMAGE = "bench-e2e-repo:latest"
PORT = int(os.environ.get("E2E_PORT", "18091"))
DOCKERFILE = """FROM ubuntu:22.04
RUN apt-get update -qq && apt-get install -y -qq git ca-certificates >/dev/null && rm -rf /var/lib/apt/lists/*
RUN git config --global user.email t@t && git config --global user.name t && mkdir /testbed && cd /testbed \\
 && git init -q && echo 'v1' > f.txt && git add . && git commit -qm base \\
 && echo 'the-real-fix' > f.txt && git commit -qam future && git tag v9 && echo prebuilt > build.out
"""


def main() -> int:
    ctx = tmp / "image"
    ctx.mkdir()
    (ctx / "Dockerfile").write_text(DOCKERFILE)
    subprocess.run(["docker", "build", "-q", "--platform", docker.PLATFORM, "-t", IMAGE, str(ctx)], check=True,
                   stdout=subprocess.DEVNULL)
    base = docker.docker("run", "--rm", "--platform", docker.PLATFORM, IMAGE, "git", "-C", "/testbed", "rev-parse", "HEAD~1").stdout.strip()
    # The fake model runs in its own container on the default bridge (host firewalls often block
    # bridge -> host traffic); the egress proxy is allowed to reach only that container's IP.
    docker.remove("bench-e2e-fake")
    docker.docker("run", "-d", "--name", "bench-e2e-fake", "--platform", docker.PLATFORM, "--network", "bridge",
                  "-v", f"{settings.BUNDLE}:{settings.BENCH_MOUNT}:ro", "-v", f"{ROOT / 'driver' / 'test'}:/fake:ro",
                  "ubuntu:22.04", f"{settings.BENCH_MOUNT}/bin/bun", "/fake/fake-model-server.ts", "0.0.0.0", str(PORT))
    gateway = docker.docker("inspect", "-f", "{{.NetworkSettings.Networks.bridge.IPAddress}}", "bench-e2e-fake").stdout.strip()
    try:
        time.sleep(2)
        network.up(extra_allow=[gateway])
        # Test-only model: the fake provider instead of OpenAI; everything else is the real Phase 1 config.
        original = run.opencode_config

        def fake_config(with_becos=False):
            config = original(with_becos)
            config["providers"] = {"fake": {"name": "Fake", "package": "@opencode/ai/providers/openai-compatible",
                                            "env": ["FAKE_API_KEY"], "settings": {"baseURL": f"http://{gateway}:{PORT}/v1"},
                                            "models": {"m": {"name": "m"}}}}
            config["model"] = "fake/m"
            return config

        run.opencode_config = fake_config
        settings.MODEL = {"providerID": "fake", "id": "m"}
        original_spec = run.session_spec

        def spec_with_key(*args, **kwargs):
            spec = original_spec(*args, **kwargs)
            spec["model"] = settings.MODEL
            spec["env"] = {**spec["env"], "FAKE_API_KEY": "test-key"}
            return spec

        run.session_spec = spec_with_key
        entry = {"instance_id": "e2e__repo-1", "dataset": "swe-rebench", "repo": "e2e/repo", "language": "python",
                 "created_at": "2026-01-01", "base_commit": base, "docker_image": IMAGE, "rule": "A",
                 "chain_position": 1, "chain_length": 1, "problem_statement": "SCENARIO_FINISH: create out.txt"}
        settings.EVAL_DIR.mkdir(parents=True, exist_ok=True)
        (settings.EVAL_DIR / "e2e__repo-1.json").write_text(json.dumps({"instance_id": "e2e__repo-1", "patch": "", "test_patch": ""}))
        row = run.run_one(entry, "p1-nomem", 1)
        run_dir = settings.RUNS / row["run_id"]
        patch = (run_dir / "model.patch").read_text() if (run_dir / "model.patch").exists() else ""
        prep = (run_dir / "prepare.json").read_text() if (run_dir / "prepare.json").exists() else ""
        checks = {
            "outcome finished": row["outcome"] == "finished",
            "steps recorded": (row.get("steps") or 0) >= 2,
            "cost recorded": (row.get("cost_usd") or 0) > 0,
            "patch has agent change": "out.txt" in patch,
            "patch excludes image file": "build.out" not in patch,
            "future commit removed": '"commits":1' in prep,
            "row stored": bool(store.query("select 1 from runs where run_id = ?", row["run_id"])),
        }
        for name, ok in checks.items():
            print(f"{'PASS' if ok else 'FAIL'} {name}")
        if not all(checks.values()):
            print(json.dumps({k: row.get(k) for k in ("outcome", "steps", "cost_usd", "notes")}, indent=1)[:3000])
            print((run_dir / "driver.log").read_text()[-3000:] if (run_dir / "driver.log").exists() else "no driver log")
        checks.update(grading_checks(base))
        for name in [k for k in checks if k.startswith("grade")]:
            print(f"{'PASS' if checks[name] else 'FAIL'} {name}")
        return 0 if all(checks.values()) else 1
    finally:
        docker.remove("bench-e2e-fake")
        network.up()  # restore the production allowlist (no test gateway)


GOLD = """diff --git a/f.txt b/f.txt
--- a/f.txt
+++ b/f.txt
@@ -1 +1 @@
-v1
+fixed
"""
TEST_PATCH = """diff --git a/tests/check.sh b/tests/check.sh
new file mode 100644
--- /dev/null
+++ b/tests/check.sh
@@ -0,0 +1,2 @@
+grep -q fixed f.txt && echo "PASS t_fix" || echo "FAIL t_fix"
+echo "PASS t_keep"
"""
PARSER = """def parser(log):
    out = {}
    for line in log.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] in ("PASS", "FAIL"):
            out[parts[1]] = "pass" if parts[0] == "PASS" else "fail"
    return out
"""


def grading_checks(base: str) -> dict:
    """Grader on a MultiLang-style record: real fix resolves, empty patch does not, a wrong fix does not."""
    from bench import grade

    record = {"instance_id": "e2e__grade-1", "dataset": "swe-bench-live-multilang", "repo": "e2e/repo",
              "docker_image": IMAGE, "base_commit": base, "patch": GOLD, "test_patch": TEST_PATCH,
              "FAIL_TO_PASS": ["t_fix"], "PASS_TO_PASS": ["t_keep"], "rebuild_cmds": ["true"],
              "test_cmds": ["bash tests/check.sh > test-output.log 2>&1"], "print_cmds": ["cat test-output.log"],
              "log_parser_code": PARSER}
    (settings.EVAL_DIR / "e2e__grade-1.json").write_text(json.dumps(record))
    gold = grade.grade_patch("e2e__grade-1", GOLD, "gold")
    empty = grade.grade_patch("e2e__grade-1", "", "empty")
    wrong = grade.grade_patch("e2e__grade-1", GOLD.replace("+fixed", "+broken"), "wrong")
    if not gold["resolved"]:
        print(json.dumps(gold, indent=1)[:2000])
    return {"grade: real fix resolves": gold["resolved"] and gold["applied"],
            "grade: empty patch unresolved": not empty["resolved"],
            "grade: wrong fix unresolved": not wrong["resolved"] and wrong["f2p_passed"] == 0 and wrong["p2p_passed"] == 1}


if __name__ == "__main__":
    sys.exit(main())
