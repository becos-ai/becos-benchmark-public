# Two-arm protocol — draft, not frozen

## Question and estimand

Compare cumulative correctness and total cost of a 50-requirement application build
with versus without persistent memory. Each arm carries its own code forward, so
code divergence and its downstream effects are part of the **cumulative treatment**.
Do not interpret individual requirement deltas as isolated causal recall effects.
One application with 50 dependent sessions is not 50 independent samples.

## Conditions

* Same seed G0, requirement text/order, model (GLM-4.6 thinking, pinned OpenRouter
  Novita/BF16, no fallbacks), tools, permissions, clock fixtures and dependency pins.
* One fresh primary session per requirement, single agent. Disable delegation through
  both permissions and hard policy; also prohibit shell-launched AI agents.
* No ten-step interruptions, closing handoff turns or prior conversation transcripts.
* Both arms retain their own source, legitimate tests/docs and local Git history.
* Without-memory arm: plugin absent. With-memory arm: capture after each session,
  verify ingestion before proceeding, recall on the next fresh session. No authoring
  history, reference progression or the other arm's sessions may enter the tenant.
* Fresh dev.becos.ai tenant per complete memory chain/repetition, never production.
  One stable application/repository key in that tenant. Backend/plugin deploy freeze.
* 4 CPUs / 8g container limits, parallel 1 on the shared local host; never claim those
  upper bounds reserve RAM. Record host load/swap, versions and resource conditions.
* Proposed pilot allowance: 90 minutes of coding per requirement. Report startup,
  capture and ingestion separately and include them in end-to-end totals. Capture
  gate timeout is 1200 seconds and must be recorded in the frozen manifest, never unbounded.

The harness must implement these conditions in a new runner, not reinterpret r01.
This document does not authorize a run. No source changes to frozen r01 settings.

## Inputs, visibility and safety

Per session expose only the current request, shared execution instructions, active
public API conventions, current repository and public tests available through that
requirement. Do not expose dependency IDs, hypotheses, future requirements, grader,
hidden tests, solution patches, reference history or authoring conversations.

Hidden tests cover only behaviour explicitly stated in the current/earlier active
contracts. Test via HTTP/CLI with tiny fixtures, controlled clocks and simulated
provider failures. Never use wall-clock sleeps, live payment calls or large loads.

## Progression and failures

Grade a separate copy after each requirement. Keep hidden feedback outside solver
workspaces and the memory-capture process; it must not appear in the next prompt.
Carry each arm's actual code forward, even when a feature is incomplete. Do not
repair either arm with gold code. Later requirements may naturally repair regressions.
Failure to start the application is a product failure unless caused by infrastructure.

Provider/container/harness/capture-ingestion failures stop the pair. Preserve cost
and diagnostics; no automatic replay of an uncertain memory session. For the pilot,
restart a whole pair only with separate approval, clean repositories and a fresh
tenant. Specify main-run recovery before its freeze. A specification/test defect
stops both arms and requires a new benchmark version and revalidation, not a silent
exception for one arm. Ordinary failed acceptance tests do not stop the roadmap.

## Calibration and sizing

Calibrate R10/R18/R24/R35/R48 once, no memory, from G9/G17/G23/G34/G47 respectively.
Those clean predecessors isolate sizing; they do not reproduce experimental arm
history. Target 40–60 useful steps. No guarantee of success; classify specification
ambiguity separately from model mistakes. Keep all 50 requirements in the frozen
chain regardless of observed per-phase length. Never rerun until a favourable sample.

## Pilot and full run

Pilot R11..R15, both arms from G10, two paired repetitions. Memory starts empty in
each repetition: R11 measures cold-start overhead, R12..R15 can use earlier sessions.
Alternate which arm executes first across repetitions, schedule arms close together,
and freeze the execution schedule. No statistical efficacy claims from two pairs.

Progression gate: matching inputs, real session isolation, independent code evolution,
receipt/recall verification, no leakage, correct grading, complete overhead accounting,
workload quality and an affordable budget. **Memory winning is not a gate.** Choose
main-run repetition count from feasibility/uncertainty, not a favourable pilot effect.

## Outcomes and analysis

Co-primary outcomes: final proportion of active behavioural contracts passing and
total cost including failures, memory processing and retries if explicitly authorized.
Report both; lower cost with lower correctness is not automatically an improvement.
Keep scores per acceptance criterion, not inflated by the number of parametrizations.

Secondary: per-requirement/cumulative correctness, lost previously passing contracts,
tokens, steps, coding and end-to-end time, capture/recall latency, repeated investigation,
protocol violations and infrastructure failures. Predetermine contract activation and
  supersession using activation.json; intentional changes are not regressions of obsolete
  expectations. Report critical financial/safety invariant failures separately from averages.

Use private hypotheses only to investigate outcomes: did the arm actually learn the
fact, was it recalled, was it used, and could code alone supply it? Never assume the
solver learned a reference developer's finding. No fact planting solely for memory.
Report all requirements; no post-outcome exclusions or hidden-feedback repair loops.

Report paired chain-level observations. Full-run inference/repetition count remains
TBD until pilot feasibility is known; more application domains are needed for broad
generality. Do not pool this chain study with interrupted tasks or ledgerflow results.

## Freeze manifest

Before the first pilot memory session record hashes of requests, order, examples,
public/hidden executable tests, activation rules, G0..G50, dependencies, hypotheses,
prompts, runner, model/provider, package pins, plugin/backend, resources, allowances,
capture timeout, memory scope, schedule, tenant IDs (not tokens), scoring and failures.
Credentials are entered by the operator and never included in files or manifests.
Freeze is blocked while any contract remains design-only or any required gold check
is missing. Main-run freeze additionally records repetitions and inference method.
