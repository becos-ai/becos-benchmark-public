# becos-swebench-harness

Harness and plan for measuring whether becos memory makes a coding agent more efficient (cost, tokens and time per resolved task) on real SWE-rebench and SWE-bench Live tasks.

- Agent: OpenCode V2 (headless, driven through `@opencode/client`), with or without the becos V2 plugin
- Model: GLM-4.6 in **BF16** through OpenRouter (`openrouter/z-ai/glm-4.6`, variant `thinking`), pinned to the Novita BF16 endpoint with no fallbacks. Key: `OPENROUTER_API_KEY`
- Plans: [docs/PLAN.md](docs/PLAN.md) (benchmark), [docs/PLAN_prereqs.md](docs/PLAN_prereqs.md) (what has to exist before Phase 1)

## Layout

```
bench/          Python harness (uv): tasks, probe, network, run, grade, report, cli
driver/         Bun/TypeScript session driver: starts `opencode serve`, watchdog, budget, metrics
runner/         prepare_repo.sh, extract_patch.sh (run inside task containers)
bundle/         build.sh -> bundle/dist (linux/amd64 tools mounted read-only at /opt/bench)
config/         prompt.md
tasks/          pilot.jsonl (manifest, committed), probe.jsonl (probe results)
tests/          unit tests, container end-to-end check
data/ runs/ results/   (git-ignored)
```

## Running on x86-64 Ubuntu

Step-by-step guide: **[docs/RUN_UBUNTU.md](docs/RUN_UBUNTU.md)** (machine sizing, Docker Engine setup, self-test, prerequisites, Phase 1, troubleshooting).

Before the full pilot, do the **test run** in [docs/TESTRUN.md](docs/TESTRUN.md): 4 repos × first 3 tasks, Phase 1 with 2 repetitions, ending in a go/no-go report. It's written so it can be handed to a coding agent.

## Running on your laptop (macOS)

### 0. One-time setup

Requirements: Docker (Docker Desktop on macOS), [uv](https://docs.astral.sh/uv/), [Bun](https://bun.sh) ≥ 1.3, git, curl, python3, and a checkout of `becos-oc-v2-plugin` next to this repo (or set `PLUGIN_SRC`).

**macOS / Docker Desktop:**
- Every task image is **linux/amd64**. On Apple Silicon, turn on *Settings → General → Use Rosetta for x86_64/amd64 emulation*. Expect builds and tests to be slower than on an x86 machine. The **time metric is still comparable between arms**, because every arm runs the same way, but it is not comparable with published numbers.
- *Settings → Resources:* give Docker at least 16 GB RAM and enough disk for the images (pilot ≈ 150–200 GB). Keep this repo under a shared path (`/Users/...` is shared by default).
- The bundle uses Bun's *baseline* build, so it runs without AVX under emulation. If the OpenCode build that the installer picks crashes under emulation (`Illegal instruction` in the build's verify step), set `OPENCODE_LINUX_BIN` to a baseline linux-x64 binary and rebuild.

```bash
uv sync --group dev
(cd driver && bun install)
export OPENROUTER_API_KEY=...        # never written to any file by the harness
```

### 1. Tasks (P2)

```bash
uv run bench tasks fetch             # ~600 MB of parquet into data/hf/
uv run bench tasks build             # tasks/pilot.jsonl + data/eval/<id>.json (grading data, git-ignored)
uv run bench probe                   # contamination probe (GLM-4.6, issue text only); writes tasks/probe.jsonl
```

Expected pilot: `tobymao/sqlglot` 19 tasks, `langchain4j/langchain4j` 23, `MudBlazor/MudBlazor` 18 (optional: `tasks build --no-optional` drops it). All are rule A (created after GLM-4.6's release).

### 2. Tools bundle (P3)

```bash
PLUGIN_REF=<release-tag> uv run bench bundle    # builds bundle/dist and verifies it in a linux/amd64 container
cat bundle/dist/VERSIONS
```

Phase 1 doesn't load the plugin, but build the bundle from the tag you will use for Phase 2+, so every phase runs the same build.

The bundle also carries the driver and capture gate from this checkout, and `VERSIONS` records the harness commit, which Phase B checks against frozen Phase A. Build after `git pull` from a commit with the Phase C handoff turn (`grep -q wrapupMaxSteps bundle/dist/driver/src/spec.ts && echo handoff-ok`), and never rebuild between `freeze-a` and the last Phase B chain. For the current procedure see `docs/BENCHMARK_SETUP.md` A.6 and `AGENTS.md` ("Bundle builds").

### 3. Images, network and checks (P1, P4, P6)

```bash
uv run bench images                  # pre-pull every task image (pull time never lands in a run)
uv run bench network check           # expects: model API (openrouter.ai) reachable; github/pypi/maven/nuget/direct blocked
uv run bench check tools             # opencode/bun/python run inside one image per repo (glibc check)
uv run bench check prepare           # prepare_repo.sh passes on one task per repo
```

### 4. Grading validation with the real fixes (P8; required before Phase 1)

```bash
uv run bench validate-gold --parallel 2   # real fix must resolve, empty patch must not; lists tasks to drop
```

Drop any task reported as `DROP` from `tasks/pilot.jsonl` (or fix the evaluator) before running Phase 1.

### 5. Smoke run (P10)

```bash
uv run bench run phase1 --reps 1 --limit 2 --parallel 1
uv run bench grade
uv run bench report
```

Compare the cost in `results/phase1_report.md` with OpenRouter's Activity page for the same window, and check there that every generation was served by **Novita** (BF16). `host_cost_usd` uses OpenCode's catalogue prices ($0.50/$0.10/$2.00), so it is about 10 % below `cost_usd` (Novita BF16: $0.55/$0.11/$2.20) by design.

### 6. Phase 1

```bash
uv run bench run phase1 --reps 3 --parallel 3      # resumable: finished runs are skipped
uv run bench grade --parallel 2
uv run bench report                                 # results/phase1_report.md, incl. Phase 3 budget inputs
```

Per-run files are in `runs/<run_id>/`: `spec.json`, `prepare.json`, `prebuild.log`, `s1/out/events.jsonl` (every OpenCode event, raw), `s1/out/summary.json`, `s1/out/server.log`, `model.patch`. Results are in `results/runs.sqlite` (tables `runs`, `grades`, `gold_validation`).

## How one run works

1. The task's image starts on the default network. The bundle is mounted read-only at `/opt/bench`, and the run directory at `/opt/run`.
2. `prepare_repo.sh` checks out the base commit on a single branch, removes every other ref, tag, remote and reflog, and prunes unreachable objects, so no future commit stays reachable. It sets `origin` to the upstream URL and hides the image's untracked files from the patch.
3. MultiLang tasks run the dataset's `rebuild_cmds` once (they may restore packages). This is timed separately and done the same way in every arm.
4. The container moves to the `--internal` network. From then on, its only way out is the squid proxy, which allows `*.openrouter.ai` (plus `BENCH_EGRESS_EXTRA` hosts from Phase 2 on).
5. The driver runs **inside** the container: it starts `opencode serve`, creates the session, sends the prompt, records every event, rejects anything that waits for a human, stops stalled or over-time sessions, and writes `summary.json`.
6. The agent's patch is extracted. The container is removed.
7. Grading later uses a **fresh** container of the same image: model patch, then test patch, then the dataset's test commands and log parser.

## Tests

```bash
uv run --group dev pytest -q tests                                  # unit tests (no Docker)
(cd driver && OPENCODE_V2_BIN=~/.opencode/bin/opencode bun test test/)  # driver vs real OpenCode V2 + fake model
uv run python tests/e2e_container.py                                 # full run path + grader in containers, fake model
```

The driver tests can additionally check the "disabled plugin" footprint with `BECOS_PLUGIN_DIR=bundle/dist/plugin`.

This repo is separate from `becos_benchmark` (recall-question benchmarks).
