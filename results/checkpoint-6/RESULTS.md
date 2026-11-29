# Results (checkpoint 6)

All statistics below are computed by `tools/build_data.py` and stored in `data/stats.json`; the tables here
were rendered from `data/stats.json` and `data/runs.csv` and can be checked against them. Final score = hidden
tests passed at S10 out of 21. Read `LIMITATIONS.md` before quoting any result, in particular the section on
which rounds are included.

## 1. Main analysis: 10 rounds (1, 2, 3, 4, 5, 6, 7, 8, 10, 11)

| Round | arm-1s score | cost | steps OK | min | arm-2s score | cost | steps OK | min | gain |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 18 | $0.353 | 7 | 44.7 | 20 | $0.335 | 9 | 45.1 | +2 |
| 2 | 14 | $0.407 | 6 | 47.4 | 20 | $0.441 | 8 | 53.6 | +6 |
| 3 | 15 | $0.395 | 6 | 46.7 | 18 | $0.334 | 7 | 47.4 | +3 |
| 4 | 12 | $0.345 | 4 | 42.4 | 19 | $0.366 | 7 | 56.3 | +7 |
| 5 | 12 | $0.335 | 5 | 37.5 | 13 | $0.358 | 5 | 37.8 | +1 |
| 6 | 16 | $0.312 | 7 | 30.7 | 18 | $0.291 | 7 | 32.4 | +2 |
| 7 | 14 | $0.348 | 6 | 43.5 | 20 | $0.262 | 8 | 35.2 | +6 |
| 8 | 13 | $0.263 | 5 | 29.2 | 14 | $0.296 | 6 | 36.4 | +1 |
| 10 | 20 | $0.269 | 8 | 29.1 | 18 | $0.255 | 6 | 32.6 | −2 |
| 11 | 12 | $0.311 | 4 | 43.4 | 20 | $0.356 | 8 | 37.3 | +8 |
| **Mean** | **14.6** | **$0.334** | **5.8** | **39.5** | **18.0** | **$0.329** | **7.1** | **41.4** | **+3.4** |

arm-1s = no memory; arm-2s = becos memory. "steps OK" = steps whose own tests all passed when graded at that
step. "min" = coding minutes (the wait for memory capture between steps is excluded).

- SD of the final score across rounds: arm-1s 2.72, arm-2s 2.54;
  medians 14.0 and 18.5. Perfect runs: 0 and 0.
- Memory scored higher in 9 rounds, lower in 1, tied in 0.

### Paired comparisons (arm-2s minus arm-1s, paired by round, n = 10)

| Measure | arm-1s mean | arm-2s mean | difference | 95% CI | t-test p | exact sign-flip p | d_z |
|---|---:|---:|---:|---|---:|---:|---:|
| **Final hidden tests /21** | 14.6 | 18.0 | +3.4 | +1.11 to +5.69 | .008 | .014 | 1.06 |
| Tests right when each step was graded (sum over S01–S10) | 14.2 | 17.1 | +2.9 | +0.68 to +5.12 | .016 | .029 | 0.93 |
| Steps fully correct /10 | 5.8 | 7.1 | +1.3 | +0.08 to +2.52 | .039 | .062 | 0.76 |
| Billed cost per run | $0.334 | $0.329 | −0.0045 | −0.040 to +0.030 | .752 | .756 | -0.1 |
| Cold-start cost per run (no cache on first call of each step) | $0.340 | $0.332 | −0.0071 | −0.040 to +0.020 | .621 | .623 | -0.16 |
| No-cache cost per run (all input tokens at full price) | $2.305 | $2.181 | −0.124 | −0.46 to +0.21 | .420 | .410 | -0.27 |
| Coding minutes per run | 39.5 | 41.4 | +2.0 | −2.6 to +6.5 | .357 | .355 | 0.31 |
| Model calls (= agent steps) per run | 358.5 | 324.4 | −34.1 | −57.9 to −10.3 | .010 | .014 | -1.03 |

- Welch two-sample test on the final scores (ignores pairing): difference +3.40, 95% CI 0.93 to 5.87, p = .010, permutation p = .015, Hedges' g = 1.29.
- Mean input tokens per run (including cached): 16.4 M vs 15.5 M; mean completion tokens (including reasoning): 273 K vs 259 K.
- All costs are the provider's billed figures. They **exclude** the memory backend's own LLM calls.

## 2. Step by step: runs (of 10) in which a step's own tests all passed when graded at that step

| Step | arm-1s | arm-2s |
|---|---:|---:|
| S01 | 10 | 10 |
| S02 | 10 | 10 |
| S03 | 0 | 2 |
| S04 | 4 | 6 |
| S05 | 1 | 4 |
| S06 | 2 | 7 |
| S07 | 9 | 10 |
| S08 | 10 | 10 |
| S09 | 6 | 9 |
| S10 | 6 | 3 |

## 3. Tests still failing after S10, by number of runs (of 10)

| Test | arm-1s | arm-2s |
|---|---:|---:|
| `test_database_precedence` | 9 | 4 |
| `test_restart` | 8 | 3 |
| `test_inactive_selection` | 4 | 7 |
| `test_new_database` | 8 | 2 |
| `test_rollback` | 8 | 2 |
| `test_clock_offset` | 6 | 4 |
| `test_precedence` | 6 | 4 |
| `test_bad_order` | 8 | 2 |
| `test_invalid_vehicle` | 4 | 1 |
| `test_register_update` | 1 | 0 |
| `test_invalid_clock` | 1 | 0 |
| `test_registration` | 1 | 0 |
| `test_bind_failure` | 0 | 1 |

Reading the tables (analysis, not a tested mechanism):
- **S05 migration chain.** `test_new_database`, `test_bad_order`, `test_restart`, `test_rollback` and
  `test_database_precedence` fail together when the S05 migration is never repaired. The memory arm repaired it in
  8 of 10 runs, the no-memory arm in 2.
- **S10 selection test.** `test_inactive_selection` failed in 7 memory runs and 4 no-memory runs, and S10's
  own tests were fully correct in 3 memory runs against 6. The cause has not been diagnosed.
- **Cost.** Billed cost per run was the same within noise; memory used fewer model calls but about the same
  coding time.
