"""Memory-arm settings shared by Phases B and C.

Credentials travel by environment-variable NAME only: specs carry `secretEnv` names, the driver
reads the values from its own environment, and nothing writes a token to disk. Host checks here
stop obvious mistakes (production hosts, a token minted for another tenant); the benchmark stack
verifies signatures.
"""
from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse

from . import settings

MEMORY_ENV = ["VONIC_GATEWAY_URL", "VONIC_BECOS_URL"]
# The one becos.ai host a benchmark may use as its memory backend. Production (becos.ai, www and
# every other subdomain) is always refused, by exact host match.
DEV_HOST = "dev.becos.ai"
# Label of the memory backend's deployed version (e.g. image IDs or commits), stored with every
# memory-arm run so a deploy between chains is visible in the reports.
BACKEND_ENV = "BENCH_MEMORY_BACKEND"
# Per session: plugin delivery + server ingestion. Generous because the dev backend is small and shared.
GATE_TIMEOUT_MS = 1_200_000
# Debug logging is on only so recall.log records what recall injected (count, size, text). It adds
# log lines, nothing the model sees. Same in every memory arm.
RECALL_LOGCHARS = 100_000
# Capture author. The plugin ships a turn only with repo, branch AND author; it resolves the author
# from VONIC_AUTHOR_NAME, then git user.name, and otherwise keeps the turn undelivered forever.
# prepare_repo.sh sets git user.name with --global, i.e. in the container's default HOME, but the
# driver runs OpenCode with an isolated HOME, so git finds no name there (B.4 trial t02,
# 2026-11-16: buffer kept, gate timed out). Same value as the git identity.
AUTHOR_NAME = "bench"

# The pinned plugin (v0.28.12) drops a whole execution whose main session passes this many steps:
# its IncrementalCollector poisons the session (src/v2/collector.ts, LIMITS.steps = 128), so the
# turn is never buffered or delivered and the capture gate times out. That is how the product
# behaves, not an infrastructure failure (MudBlazor__MudBlazor-13109 in r01: 164 steps, only its
# subagent turn was stored). Version-coupled: check it against every new plugin tag.
PLUGIN_COLLECTOR_STEP_LIMIT = 128
GATE_FAILURE_NOTE = "capture/ingestion gate failed"


def capture_dropped(summary: dict) -> str | None:
    """The agent's own outcome when a memory-arm session failed ONLY because the plugin dropped its
    over-long main turn; None for every other result (those stay harness errors).

    All must hold: the driver reported harness_error with no capture receipt; its only harness error
    is the capture gate; the main session ran more than PLUGIN_COLLECTOR_STEP_LIMIT steps; and the
    agent's turn itself ended normally (finished) or was stopped by the watchdog (stall/time limit).
    """
    if summary.get("outcome") != "harness_error" or summary.get("captureReceipt"):
        return None
    steps = (summary.get("mainTurn") or {}).get("steps")
    if type(steps) is not int or steps <= PLUGIN_COLLECTOR_STEP_LIMIT:
        return None
    errors = [n for n in summary.get("notes") or [] if isinstance(n, str) and n.startswith("harness error:")]
    if len(errors) != 1 or GATE_FAILURE_NOTE not in errors[0]:
        return None
    end = summary.get("turnEnd")
    if end == "idle":
        return "stalled_idle"
    if end == "hard":
        return "hard_timeout"
    if isinstance(end, dict) and end.get("kind") == "succeeded":
        return "finished"
    return None   # failed/interrupted executions remain infrastructure outcomes


def capture_dropped_record(summary: dict, outcome: str) -> dict:
    return {"agent_outcome": outcome, "main_steps": (summary.get("mainTurn") or {}).get("steps"),
            "limit": PLUGIN_COLLECTOR_STEP_LIMIT,
            "reason": "plugin collector step limit: main session not captured; later tasks get no memory from it"}
EXERCISE_RE = r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}"


def validate_exercise(label: str) -> None:
    if not re.fullmatch(EXERCISE_RE, label or ""):
        raise ValueError("invalid exercise label")


def forbidden_host(host: str | None) -> bool:
    """True for production becos hosts: becos.ai and any subdomain except dev.becos.ai."""
    host = (host or "").lower().rstrip(".")
    return (host == "becos.ai" or host.endswith(".becos.ai")) and host != DEV_HOST


def memory_host() -> str:
    return (urlparse(os.environ.get("VONIC_BECOS_URL", "")).hostname or "").lower()


def validate_memory(token_env: str, tenant_id: str) -> None:
    if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", token_env or ""):
        raise ValueError("token-env must name an environment variable, not contain a token")
    hosts = set()
    for name in MEMORY_ENV:
        url = urlparse(os.environ.get(name, ""))
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            raise ValueError(f"{name} must point to the memory backend without embedded credentials")
        if forbidden_host(url.hostname):
            raise ValueError(f"{name}: production becos.ai hosts are forbidden; only {DEV_HOST} is allowed")
        if url.hostname.lower() == DEV_HOST and url.scheme != "https":
            raise ValueError(f"{name}: {DEV_HOST} must be reached over https")
        hosts.add(url.hostname.lower())
    if len(hosts) != 1:
        raise ValueError("VONIC_GATEWAY_URL and VONIC_BECOS_URL must point to the same backend host")
    try:
        payload = os.environ[token_env].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if claims.get("org_id") != tenant_id:
            raise ValueError()
    except Exception:
        raise ValueError("token missing or org_id does not match declared tenant") from None


def backend_label() -> str:
    """The required memory-backend version label (see BACKEND_ENV)."""
    label = os.environ.get(BACKEND_ENV, "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._:@/+=,-]{1,200}", label):
        raise ValueError(f"set {BACKEND_ENV} to the memory backend's deployed version "
                         "(image IDs or commits; letters, digits and ._:@/+=,- only)")
    return label


def backend_identity() -> dict:
    return {"memory_host": memory_host(), "memory_backend": backend_label()}


def require_gate_in_bundle() -> None:
    if not (settings.BUNDLE / "scripts" / "capture_gate.py").exists():
        raise ValueError("rebuild the tools bundle; capture gate is missing")


def apply(spec: dict, token_env: str) -> list[str]:
    """Turn a plain session spec into a memory-arm spec. Returns extra host env NAMES to forward."""
    spec["secretEnv"] = {"VONIC_BECOS_TOKEN": token_env}
    spec["forwardEnv"] = [*spec["forwardEnv"], *MEMORY_ENV]   # copy: never mutate the shared list
    spec["env"] = {**spec["env"], "VONIC_CODECOLLAB_CLIENT_TAG": "oc", "VONIC_CODECOLLAB_RECALL_INJECT": "1",
                   "VONIC_CODECOLLAB_DEBUG": "1", "VONIC_RECALL_LOGCHARS": str(RECALL_LOGCHARS),
                   "VONIC_AUTHOR_NAME": AUTHOR_NAME}
    # The wrap-up (handoff) prompt is the caller's: Phase C gives the same one to both arms.
    spec["captureGate"] = {"python": f"{settings.BENCH_MOUNT}/python/bin/python3",
                           "script": f"{settings.BENCH_MOUNT}/scripts/capture_gate.py",
                           "pluginDir": f"{settings.BENCH_MOUNT}/plugin", "timeoutMs": GATE_TIMEOUT_MS}
    return [*MEMORY_ENV, token_env]


def chain_markers() -> dict[str, str]:
    """Lower-case repository name -> chain id, used to spot another chain's memory in recall."""
    return {chain.repo.split("/")[1].lower(): chain.chain_id for chain in settings.BENCHMARK_CHAINS}


def recall_stats(session_dir: Path, own_repo: str) -> dict:
    """Parse the plugin's debug recall.log for one session: injections, characters, and mentions of
    OTHER chains' repositories (a cross-tenant leak signal)."""
    path = session_dir / "state" / "cache" / "codecollab" / "recall.log"
    stats = {"log_present": path.exists(), "injections": 0, "chars": 0, "foreign_mentions": []}
    if not path.exists():
        return stats
    own = own_repo.split("/")[1].lower()
    foreign: set[str] = set()
    for line in path.read_text(errors="replace").splitlines():
        match = re.search(r"\binject\s+(\d+)c\b", line)
        if not match:
            continue
        stats["injections"] += 1
        stats["chars"] += int(match.group(1))
        text = line.split("::", 1)[1].lower() if "::" in line else ""
        foreign.update(chain for name, chain in chain_markers().items() if name != own and name in text)
    stats["foreign_mentions"] = sorted(foreign)
    return stats
