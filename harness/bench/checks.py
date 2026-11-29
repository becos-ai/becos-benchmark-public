"""Readiness checks before Phase 1 (PLAN_prereqs.md P3, P4, P5)."""
from __future__ import annotations

import json
import time

from . import docker, network, settings
from .tasks import load_manifest


def first_per_repo() -> list[dict]:
    seen, out = set(), []
    for entry in load_manifest():
        if entry["repo"] not in seen:
            seen.add(entry["repo"])
            out.append(entry)
    return out


def tools_in_images() -> list[dict]:
    """P3: the bundled opencode, bun and python run inside one image of every pilot repo."""
    rows = []
    for entry in first_per_repo():
        docker.pull(entry["docker_image"])
        out = docker.docker("run", "--rm", "--platform", docker.PLATFORM, "--entrypoint", "bash",
                            "-v", f"{settings.BUNDLE}:{settings.BENCH_MOUNT}:ro", entry["docker_image"], "-c",
                            f"{settings.BENCH_MOUNT}/bin/opencode --version && {settings.BENCH_MOUNT}/bin/bun --version && "
                            f"{settings.BENCH_MOUNT}/python/bin/python3 -c 'import ssl; print(\"python ok\")' && ldd --version | head -1",
                            check=False)
        rows.append({"repo": entry["repo"], "image": entry["docker_image"], "ok": out.code == 0,
                     "output": (out.stdout + out.stderr).strip()[-600:]})
        print(f"{entry['repo']}: {'OK' if out.code == 0 else 'FAIL'}\n  {(out.stdout + out.stderr).strip()[-300:]}")
    return rows


def prepare_in_images() -> list[dict]:
    """P4: prepare_repo.sh passes for one task per repo, and the repo path exists."""
    rows = []
    for entry in first_per_repo():
        name = f"bench-check-{entry['instance_id']}".lower()[:100]
        docker.remove(name)
        try:
            docker.run_detached(name, entry["docker_image"], network="none",
                                mounts=[(str(settings.BUNDLE), settings.BENCH_MOUNT, True)], env={})
            out = docker.exec_(name, "bash", f"{settings.BENCH_MOUNT}/scripts/prepare_repo.sh", settings.REPO_PATH,
                               entry["base_commit"], f"https://github.com/{entry['repo']}.git", timeout=1800)
            rows.append({"repo": entry["repo"], "ok": out.code == 0, "report": out.stdout.strip(), "error": out.stderr.strip()[-500:]})
            print(f"{entry['repo']}: {'OK' if out.code == 0 else 'FAIL'} {out.stdout.strip()} {out.stderr.strip()[-300:]}")
        finally:
            docker.remove(name)
    return rows


def disabled_overhead() -> None:
    """P5 helper: print what to compare. The fake-model driver tests cover request content; for the real
    model, run one task with --arm p1-nomem and inspect runs/<id>/s1/out/events.jsonl: there must be no
    becos tools and no becos context in the session's instructions."""
    print("Run one Phase 1 task, then check runs/<run_id>/s1/out/events.jsonl:\n"
          "  grep -c becos runs/<run_id>/s1/out/events.jsonl   # expect only the plugin's load events, no context\n"
          "  grep '\"session.instructions.updated\"' runs/<run_id>/s1/out/events.jsonl | grep -c recalled-memory   # expect 0")


def network_check() -> dict:
    network.up()
    result = network.check()
    print(json.dumps(result, indent=2))
    return result
