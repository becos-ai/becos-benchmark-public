# Data dictionary (same layout as the checkpoint 1 pack)

All USD values are provider-reported (billed) unless named otherwise. Tokens are provider-reported.
A "step window" is the gateway's metering window for a step. Handoff turns have their own window,
`SNN-handoff`, which is included in the step's token and cost columns.

## `data/runs.csv`: one row per counted run (20)

| Column | Meaning |
|---|---|
| arm, round, run | Arm id, pairing round label (1, 2, 3, 7, 8), run directory name |
| provider | CoreWeave for every counted checkpoint 3 run |
| memory, handoff | 2 × 2 factors (0/1) |
| tenant | becos tenant id (memory arms; fresh per run) |
| started_utc | Launch time |
| final_tests, final_of | Hidden tests passed at S10, out of 21 |
| first_time_step_tests | Sum over S01–S10 of each step's own tests passed when graded at that step |
| steps_fully_correct | Steps whose own tests all passed at that step (0–10) |
| s05_migration_unrepaired | 1 if `test_new_database` still fails at S10 |
| time_format_unfixed | 1 if `test_clock_offset` still fails at S10 |
| failed_at_end | Hidden tests failing at S10 |
| coding_min | Sum of step-window wall time (excludes capture gate and handoff windows) |
| handoff_min | Sum of handoff-window wall time |
| calls | Model calls, handoffs included |
| compactions | Automatic context compactions over the run |
| peak_context | Largest prompt (tokens) seen in any step |
| prompt_tokens, cached_tokens, completion_tokens, reasoning_tokens | Run totals (reasoning is a subset of completion; cached a subset of prompt) |
| billed_usd, cold_start_usd, no_cache_usd | Cost scenarios (see RESULTS §3) |
| billed_usd_wo_s01 | Billed cost of S02–S10 |
| price_in_out_cached_per_m | Prices used (USD per million tokens) |

## `data/steps.csv`: one row per run × step (200)

| Column | Meaning |
|---|---|
| step, requirement, part | S01–S10, R01–R05, part k/n |
| outcome | Driver outcome; always `turn_finished` here |
| wall_s | Step-window wall seconds |
| calls, agent_steps, tool_calls, tool_failures, compactions, retries | Driver/gateway counts for the step |
| ctx_start, ctx_peak, ctx_end | Prompt size (tokens) at the step's first call, its largest, and its last |
| prompt_tokens … reasoning_tokens | Step totals, handoff included |
| billed_usd, cold_start_usd, no_cache_usd | Step cost scenarios |
| handoff_wall_s, handoff_usd, handoff_chars, handoff_truncated | Handoff turn after this step (handoff arms, S01–S09); `handoff_chars` is the length before the 8,000-character cut |
| recall_task_chars | Characters of memory injected on this step's task prompt (memory arms) |
| recall_handoff_chars | Characters injected on the handoff prompt (arm-2c) |
| capture_status, capture_gate_s | Capture receipt status and seconds the harness waited for ingestion |
| step_tests, step_passed, step_correct | This step's own tests, how many passed at this step, 1 if all |
| cumulative_tests, cumulative_passed | All tests up to this step, how many passed on this step's snapshot |
| failed_ids | Failing tests on this step's snapshot |

## `data/tests.csv`: one row per run × grading step × hidden test

`graded_at` is the step whose snapshot was graded, `test` is the hidden test id, and `passed` is
0 or 1. Use it to trace exactly when each test first passed, was broken, or was repaired.

## `data/stats.json`

- `per_arm`: values, mean and sd for each metric.
- `counted_rounds`: r1, r2-a2, r3, r7, r8.
- `paired_effects`: memory, handoff and combined contrasts, all paired by round, with t, CI, exact p and d_z.
- `factorial_marginal_means`
- `pooled_coreweave_with_checkpoint_1`: values and within-checkpoint paired comparisons (10 single-session pairs; 9 handoff pairs).

## `raw/`

- `raw/handoffs/<run>/SNN-handoff.md`: the handoff as delivered to the next session.
  - It is the agent's text, cut to 8,000 characters plus a short cut marker when longer.
  - 2 of the 90 handoffs were cut; their original lengths are in `steps.csv` `handoff_chars`.
- `raw/recall/<run>/SNN-recall.log`: one line per recall attempt, with the timestamp, plugin
  version, source, outcome (`inject <N>c` or `empty`), the prompt prefix and the full injected text.
