"""Fixed settings for the pilot. Change here, never per run, so every arm uses the same values."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _path(env: str, default: Path) -> Path:
    """Absolute path: these are mounted into containers, and Docker rejects relative volume paths."""
    return Path(os.environ.get(env, default)).expanduser().resolve()


DATA = _path("BENCH_DATA", ROOT / "data")
HF_DIR = DATA / "hf"
EVAL_DIR = DATA / "eval"          # per-task grading data (gold patch, tests); never mounted into agent containers
RUNS = _path("BENCH_RUNS", ROOT / "runs")
RESULTS = _path("BENCH_RESULTS", ROOT / "results")
BUNDLE = _path("BENCH_BUNDLE", ROOT / "bundle" / "dist")
# Task list used by every command. The test run points this at tasks/testrun.jsonl (docs/TESTRUN.md).
MANIFEST = _path("BENCH_MANIFEST", ROOT / "tasks" / "pilot.jsonl")
PROBE_RESULTS = ROOT / "tasks" / "probe.jsonl"

# Model: GLM-4.6 through OpenRouter (released 2025-09-30, knowledge cutoff 2025-03, 204,800-token context).
# OpenCode V2 model reference; the "thinking" variant sends reasoning.enabled=true (verified 2026-11-13).
MODEL = {"providerID": "openrouter", "id": "z-ai/glm-4.6", "variant": "thinking"}
API_KEY_ENV = "OPENROUTER_API_KEY"
# OpenRouter routes one model to several upstream providers with different prices, quantisation and
# caching. Pin ONE provider, require BF16, no fallbacks, so every run hits the same full-precision
# deployment. As of 2026-11-13 the only BF16 endpoint for GLM-4.6 is Novita (tag novita/bf16); Z.AI's
# own endpoint is FP4. If no BF16 endpoint is available, requests fail instead of falling back.
OPENROUTER_PROVIDER = os.environ.get("BENCH_OPENROUTER_PROVIDER", "novita")
OPENROUTER_QUANTIZATION = os.environ.get("BENCH_OPENROUTER_QUANTIZATION", "bf16")
PROBE_MODEL = "z-ai/glm-4.6"
# USD per million tokens of the pinned endpoint (novita/bf16 on 2026-11-13: input 0.55, cache read 0.11,
# output 2.20; no cache-write charge). Re-check https://openrouter.ai/z-ai/glm-4.6?quantization=bf16
# before the smoke run and override with BENCH_PRICE_IN / BENCH_PRICE_CACHED / BENCH_PRICE_OUT if changed.
PRICING = {"inputPerM": float(os.environ.get("BENCH_PRICE_IN", "0.55")),
           "cachedPerM": float(os.environ.get("BENCH_PRICE_CACHED", "0.11")),
           "outputPerM": float(os.environ.get("BENCH_PRICE_OUT", "2.20"))}

# Contamination rules (PLAN.md §3).
RULE_A_SINCE = "2025-10-01"   # after GLM-4.6's release (2025-09-30)
RULE_B_SINCE = "2025-04-01"   # after GLM-4.6's knowledge cutoff (2025-03)

# Datasets on Hugging Face (parquet via the datasets-server listing).
DATASETS = {
    "swe-rebench": "nebius/SWE-rebench-leaderboard",
    "swe-bench-live": "SWE-bench-Live/SWE-bench-Live",
    "swe-bench-live-multilang": "SWE-bench-Live/MultiLang",
}
# Which splits to read (None = all). SWE-rebench's "test" split is the union of its monthly splits.
DATASET_SPLITS = {"swe-rebench": ["test"], "swe-bench-live": ["full"], "swe-bench-live-multilang": None}


@dataclass(frozen=True)
class PilotRepo:
    repo: str
    dataset: str
    rule: str          # "A" or "B"
    optional: bool = False


PILOT = [
    PilotRepo("tobymao/sqlglot", "swe-rebench", "A"),
    PilotRepo("langchain4j/langchain4j", "swe-bench-live-multilang", "A"),
    PilotRepo("MudBlazor/MudBlazor", "swe-bench-live-multilang", "A", optional=True),
]

# Test run (docs/TESTRUN.md): the three pilot repos plus one strict-rule Python repo, first N tasks each.
TESTRUN = PILOT[:2] + [PilotRepo("MudBlazor/MudBlazor", "swe-bench-live-multilang", "A"),
                       PilotRepo("koxudaxi/datamodel-code-generator", "swe-rebench", "A")]
TESTRUN_PER_REPO = 3

# Benchmark selection (docs/BENCHMARK_SELECTION.md): explicit task ids. Chains run in created_at order,
# one fresh session per task; each chain is one memory unit. Chosen so that later tasks touch files or
# components that earlier tasks in the same chain touched.
def _ids(prefix: str, numbers: str) -> list[str]:
    return [f"{prefix}-{n}" for n in numbers.split()]


@dataclass(frozen=True)
class Chain:
    chain_id: str
    repo: str
    dataset: str
    instance_ids: tuple[str, ...]


BENCHMARK_CHAINS = [
    Chain("sqlglot", "tobymao/sqlglot", "swe-rebench",
          tuple(_ids("tobymao__sqlglot", "6067 6174 6314 6346 6374 6383 6385 6389 6409 6413"))),
    Chain("schemathesis", "schemathesis/schemathesis", "swe-rebench",
          tuple(_ids("schemathesis__schemathesis", "3195 3270 3291 3334 3388 3405 3778 3933 4087"))),
    Chain("datamodel", "koxudaxi/datamodel-code-generator", "swe-rebench",
          tuple(_ids("koxudaxi__datamodel-code-generator", "2993 2996 2998 3046 3070"))),
    Chain("mudblazor", "MudBlazor/MudBlazor", "swe-bench-live-multilang",
          tuple(_ids("MudBlazor__MudBlazor", "12907 12915 12957 13039 13097 13109"))),
    Chain("langchain4j", "langchain4j/langchain4j", "swe-bench-live-multilang",
          tuple(_ids("langchain4j__langchain4j", "4734 5757 5790 5792 5847 5848 5864"))),
]
# Independent controls: one task per repo, each its own memory unit (empty project in the memory arm),
# so they measure becos overhead only. All SWE-rebench (Python).
BENCHMARK_INDEPENDENT = [
    "BrianPugh__cyclopts-609", "conan-io__conan-19604", "sympy__sympy-28570", "PyPSA__PyPSA-1404",
    "tox-dev__tox-3810", "getmoto__moto-9356", "astropy__astropy-18818", "BerriAI__litellm-16526",
]

# Paths inside task containers.
REPO_PATH = "/testbed"
BENCH_MOUNT = "/opt/bench"      # read-only tools bundle
RUN_MOUNT = "/opt/run"          # per-run state and outputs

# Watchdog (docs/BENCHMARK_ARCHITECTURE.md §1): 15 min without activity -> stalled_idle; 60 min per
# session -> hard_timeout. The 2026-11-14 test run used 5 min / 45 min.
WATCHDOG = {"idleMs": 15 * 60_000, "hardMs": 60 * 60_000, "pollMs": 5_000, "startupMs": 120_000}

# becos approval-gated actions (becos-oc-v2-plugin src/v2/permissions.ts GATED_PERMISSIONS) and the
# question tool: explicitly denied, because "allow all" alone still turns gated actions into prompts.
DENIED_ACTIONS = ["question", "becos_shared_handoff", "becos_project_switch", "becos_backfill_deliver"]

# Docker resources per task container.
CONTAINER_CPUS = os.environ.get("BENCH_CPUS", "4")
CONTAINER_MEMORY = os.environ.get("BENCH_MEMORY", "8g")
NETWORK_INTERNAL = "bench-internal"
PROXY_NAME = "bench-egress-proxy"
PROXY_PORT = 3128
# Egress allowlist (squid dstdomain syntax). Phase 2+ adds the benchmark becos stack host.
EGRESS_ALLOW = [".openrouter.ai"] + [h for h in os.environ.get("BENCH_EGRESS_EXTRA", "").split(",") if h]
