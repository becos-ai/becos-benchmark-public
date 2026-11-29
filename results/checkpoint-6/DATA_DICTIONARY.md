# Data dictionary (checkpoint 6)

All USD values are the provider's billed amounts unless named otherwise. Tokens are provider-reported.
Every row is one of the 10 rounds in this pack (1–8, 10, 11); see `LIMITATIONS.md` §2 for how they were chosen.

## `data/runs.csv`: one row per run (20)

| Column | Meaning |
|---|---|
| arm, round, run | `arm-1s` (no memory) or `arm-2s` (memory); round label; run directory name |
| provider | `coreweave` for every run |
| memory, handoff | 0/1 factors (handoff is always 0 in this checkpoint) |
| tenant | becos memory tenant id (arm-2s only; one fresh tenant per run) |
| started_utc | launch time |
| final_tests, final_of | hidden tests passed at S10, out of 21 |
| first_time_step_tests | sum over S01–S10 of the step's own tests passed when graded at that step |
| steps_fully_correct | number of steps (0–10) whose own tests all passed at that step |
| s05_migration_unrepaired | 1 if `test_new_database` still fails after S10 |
| time_format_unfixed | 1 if `test_clock_offset` still fails after S10 |
| inactive_selection_failed | 1 if `test_inactive_selection` still fails after S10 |
| failed_at_end | tests failing after S10 |
| coding_min | sum of step wall times in minutes; excludes the capture-gate wait between steps |
| calls | model requests settled at the metering gateway (equals `agent_steps`) |
| agent_steps | main-session steps reported by the driver |
| compactions | context compactions (0 in every run) |
| peak_context | largest prompt size seen in any step, tokens |
| prompt_tokens | input tokens including cached ones, summed over steps |
| cached_tokens | the cached part of `prompt_tokens` |
| completion_tokens | output tokens including reasoning, summed over steps |
| reasoning_tokens | the reasoning part of `completion_tokens` |
| billed_usd | provider-billed cost with caching |
| cold_start_usd | `billed_usd` plus the cost of treating the first call of each step as uncached (estimate) |
| no_cache_usd | all input tokens at the full input price plus output at the output price (estimate) |
| billed_usd_wo_s01 | `billed_usd` without step S01 (S01 has no useful recall in arm-2s) |
| price_in_out_cached_per_m | USD per million tokens: input / output / cached input |

## `data/steps.csv`: one row per run and step (200)

Identifiers: `arm, round, run, provider, step, requirement, part` (`part` = position within the requirement).

| Column | Meaning |
|---|---|
| outcome | driver outcome for the step (`turn_finished` in every run) |
| wall_s | step wall time, seconds |
| calls, agent_steps, tool_calls, tool_failures, compactions, retries | work done in the step |
| ctx_start, ctx_peak, ctx_end | prompt size in tokens at the first call, the largest, and the last |
| prompt_tokens, cached_tokens, uncached_tokens, completion_tokens, reasoning_tokens | as in `runs.csv`, for this step |
| billed_usd, cold_start_usd, no_cache_usd | as in `runs.csv`, for this step |
| recall_task_chars | characters of recall injected at the start of the step (arm-2s; 0 at S01) |
| capture_status, capture_event_ids | the step's memory capture receipt: `completed`, and the number of event ids stored (arm-2s) |
| capture_gate_s | seconds the harness waited for capture before the next step (arm-2s) |
| step_tests, step_passed, step_correct | the step's own hidden tests, how many passed, 1 if all |
| cumulative_tests, cumulative_passed | hidden tests defined up to this step, and how many passed (the cumulative grade) |
| failed_ids | cumulative tests failing at this grading point |

## `data/tests.csv`: one row per run, grading point and test

| Column | Meaning |
|---|---|
| arm, round, run | as above |
| graded_at | the step after which the grade was taken |
| test | test name |
| passed | 1 if it passed at that grading point |

## `data/stats.json`

- `rounds`: the rounds in the pack.
- `per_arm`: for each arm and metric over the rounds in the pack, `values` (in round order), `mean`, `sd`; plus
  `median_final_tests`, `perfect_21`, and counts of runs with each named failure.
- `paired_effects`: arm-2s minus arm-1s for each metric: per-round `diffs`, `mean`, `sd`, `t`, `df`, `p_t`, `ci95`,
  `p_permutation_exact` (all sign flips) and `dz`.
- `rounds_memory_won_lost_tied`, `welch_final_tests`.
- `per_round_final_tests`: both arms' final score in every round.
- `step_correct_runs`: per step, the number of runs in which all of the step's own tests passed.
- `failed_at_end_runs`: number of runs in which each test still failed after S10.

## `raw/recall/<run>/Snn-recall.log`

The recall log of each arm-2s step: the injected text (what the agent was shown), with a timestamp, mode and size.
This is agent-visible content only. There is nothing for arm-1s, which has no memory.

## `benchmark/`

- `steps/Snn/prompt.md` and the contract files: exactly what the agent could read at each step.
- `hidden_test_map.csv`: which hidden tests belong to which step, by name. No test code is included.
