# Results (checkpoint 1: 4 arms × 5 counted runs, DeepSeek V4.1 Flash)

Every number below is in `data/` and can be regenerated with `tools/build_data.py`. "Round" means
the pairing unit: within a round, the two arms of a design ran side by side. Of the 20 runs, 18
were on CoreWeave; handoff round 5 (arm-1h and arm-2c) ran on DeepInfra.

## 1. Correctness

### 1.1 Final hidden tests (out of 21, after S10)

| Arm | R1 | R2 | R3 | R4 | R5 | Mean | sd | Runs at 21/21 |
|---|---|---|---|---|---|---|---|---|
| arm-1: one session | 14 | 6 | 16 | 16 | 14 | 13.2 | 4.15 | 0 |
| arm-2b: one session + memory | 18 | 11 | 19 | 16 | 21 | 17.0 | 3.81 | 1 |
| arm-1h: handoff | 16 | 14 | 20 | 18 | 21† | 17.8 | 2.86 | 1† |
| arm-2c: handoff + memory | 19 | 16 | 19 | 19 | 18† | 18.2 | 1.30 | 0 |

† DeepInfra.

### 1.2 First-time correctness

This counts each step's own tests, graded at that step, before any later repair.

| Arm | First-time step tests (of 21), per run | Mean (sd) | Steps fully correct at their own step (of 10), per run | Mean |
|---|---|---|---|---|
| arm-1 | 13, 9, 15, 15, 14 | 13.2 (2.5) | 5, 2, 7, 7, 6 | 5.4 |
| arm-2b | 18, 11, 19, 16, 20 | 16.8 (3.6) | 7, 3, 8, 5, 9 | 6.4 |
| arm-1h | 15, 14, 19, 16, 21 | 17.0 (2.9) | 7, 6, 8, 7, 10 | 7.6 |
| arm-2c | 15, 15, 18, 18, 18 | 16.8 (1.6) | 6, 7, 7, 7, 7 | 6.8 |

### 1.3 Step-level pass rates

These are each step's own tests passed at that step, summed over the 5 runs.

| Step | Tests ×5 | arm-1 | arm-2b | arm-1h | arm-2c |
|---|---|---|---|---|---|
| S01 | 10 | 10 | 10 | 10 | 10 |
| S02 | 10 | 10 | 9 | 10 | 10 |
| S03 | 10 | 5 | 5 | 6 | 5 |
| S04 | 10 | 8 | 6 | 8 | 9 |
| **S05** | 15 | **2** | **10** | 6 | 9 |
| S06 | 10 | 1 | 8 | 6 | 7 |
| S07 | 10 | 7 | 9 | 10 | 9 |
| S08 | 10 | 8 | 9 | 10 | 10 |
| S09 | 10 | 7 | 8 | 9 | 8 |
| S10 | 10 | 8 | 10 | 10 | **7** |

Mean cumulative tests passed after each step:

| | S01 | S02 | S03 | S04 | S05 | S06 | S07 | S08 | S09 | S10 |
|---|---|---|---|---|---|---|---|---|---|---|
| arm-1 | 2.0 | 4.0 | 5.0 | 7.2 | 7.0 | 7.2 | 8.6 | 10.2 | 11.6 | 13.2 |
| arm-2b | 2.0 | 3.8 | 4.8 | 6.2 | 8.2 | 9.8 | 11.6 | 13.4 | 15.0 | 17.0 |
| arm-1h | 2.0 | 4.0 | 5.2 | 7.2 | 8.4 | 10.0 | 12.0 | 14.0 | 15.8 | 17.8 |
| arm-2c | 2.0 | 4.0 | 5.0 | 7.6 | 9.4 | 11.4 | 13.2 | 15.2 | 16.8 | 18.2 |

The arms separate at **S05** (the first database step) and stay apart afterwards.

### 1.4 Failure modes

| Failure | arm-1 | arm-2b | arm-1h | arm-2c |
|---|---|---|---|---|
| S05 not fully correct at its own step | 5/5 | 3/5 | 3/5 | 2/5 |
| S05 migration 0/3 at its own step | 4/5 | 1/5 | 3/5 | 2/5 |
| **S05 migration never repaired** (costs 5 tests at the end) | **4/5** | **1/5** | 2/5 | 1/5 |
| `test_precedence` (time format) failing at S03 | 5/5 | 5/5 | 4/5 | 5/5 |
| **Time format never fixed** (`test_precedence` + `test_clock_offset` failing at S10) | 2/5 | **4/5** | 2/5 | **1/5** |
| `test_inactive_selection` failing at S10 | 1/5 | 0/5 | 0/5 | **3/5** |
| Earlier-passing tests broken by the end (regressions) | 3 tests (all in R2) | 0 | 0 | 0 |

Observations:
- **The migration failure explains most of the arm-1 vs arm-2b gap.** It costs 5 tests, and
  arm-1 left it unrepaired in 4 of 5 runs against 1 of 5 for arm-2b.
- **Arm-2b fixed the time format less often than arm-1** (4/5 left unfixed, against 2/5). One
  hypothesis: with visibility off, recall keeps re-injecting the session's own earlier statements
  about the time format, and if those were wrong, they reinforce the error. This hasn't been tested.
- **Arm-2c's `test_inactive_selection` failure** looks specific to that arm. It repeated in later
  DeepInfra runs (see LIMITATIONS §1) and has not been diagnosed.
- **Arm-1 round 2 (6/21)** is the only run in which earlier, already-passing tests broke. It was also
  the longest run (66 min coding), and its recall-free single session went through 2 compactions.

## 2. Statistics

### 2.1 Memory effect, paired by round

| Outcome | Comparison | Differences R1–R5 | Mean | 95% CI | t (df 4) | p (t) | p (exact sign-flip) | d_z |
|---|---|---|---|---|---|---|---|---|
| Final tests | arm-2b − arm-1 | +4, +5, +3, 0, +7 | **+3.8** | [+0.6, +7.0] | 3.28 | **0.030** | 0.125 | 1.47 |
| Final tests | arm-2c − arm-1h | +3, +2, −1, +1, −3 | +0.4 | [−2.6, +3.4] | 0.37 | 0.73 | 0.875 | 0.17 |
| First-time step tests | arm-2b − arm-1 | +5, +2, +4, +1, +6 | **+3.6** | [+1.0, +6.2] | 3.88 | **0.018** | 0.0625 | 1.74 |
| First-time step tests | arm-2c − arm-1h | 0, +1, −1, +2, −3 | −0.2 | [−2.6, +2.2] | −0.23 | 0.83 | 1.0 | −0.10 |
| Billed USD | arm-2b − arm-1 | | −0.008 | [−0.09, +0.08] | −0.26 | 0.81 | 0.81 | |
| Billed USD | arm-2c − arm-1h | | +0.002 | [−0.04, +0.04] | 0.11 | 0.92 | 1.0 | |
| Coding minutes | arm-2b − arm-1 | | −1.8 | [−26.6, +23.0] | −0.20 | 0.85 | 1.0 | |
| Coding minutes | arm-2c − arm-1h | | −2.9 | [−7.3, +1.6] | −1.80 | 0.15 | 0.25 | |
| Calls | arm-2b − arm-1 | | +2 | [−82, +86] | 0.07 | 0.95 | 1.0 | |
| Calls | arm-2c − arm-1h | | −37 | [−109, +35] | −1.43 | 0.23 | 0.31 | |

With n = 5 pairs, the exact sign-flip test cannot give a two-sided p below 0.0625. The arm-2b
result is consistent in sign (4 of 5 rounds positive, 1 tie) but rests on 5 pairs.

### 2.2 Handoff effect (unpaired, Welch)

| Outcome | Comparison | Difference | 95% CI | p (Welch) | p (exact permutation) | Hedges' g |
|---|---|---|---|---|---|---|
| Final tests | arm-1h − arm-1 | +4.6 | [−0.7, +9.9] | 0.080 | 0.103 | 1.29 |
| Final tests | arm-2c − arm-2b | +1.2 | [−3.5, +5.9] | 0.53 | 0.67 | 0.42 |
| First-time step tests | arm-1h − arm-1 | +3.8 | [−0.2, +7.8] | 0.058 | 0.079 | 1.40 |
| Billed USD | arm-1h − arm-1 | +$0.073 | [0.00, +0.14] | 0.047 | 0.048 | 1.49 |
| Billed USD | arm-2c − arm-2b | +$0.082 | [+0.02, +0.14] | 0.012 | 0.032 | 2.06 |
| Cold-start USD | arm-1h − arm-1 | −$0.036 | [−0.11, +0.04] | 0.32 | 0.31 | −0.67 |
| Calls | arm-1h − arm-1 | +127 | [+53, +201] | 0.006 | 0.008 | 2.71 |
| Calls | arm-2c − arm-2b | +88 | [+32, +144] | 0.007 | 0.016 | 2.34 |
| Coding minutes | arm-2c − arm-2b | +12.0 | [+4.6, +19.4] | 0.007 | 0.008 | 2.46 |

### 2.3 2 × 2 summary (final tests, descriptive)

| | No memory | Memory | Memory effect |
|---|---|---|---|
| One session | 13.2 | 17.0 | +3.8 |
| Handoff | 17.8 | 18.2 | +0.4 |
| Handoff effect | +4.6 | +1.2 | |

- **Main effects:** memory +2.1 and handoff +2.9.
- **Interaction:** −3.4. Each mechanism helps most when the other is absent, consistent with both
  supplying overlapping cross-step context.
- **Not a factorial test:** the two designs ran at different times (see LIMITATIONS §2), so this is
  descriptive, not a factorial ANOVA.

### 2.4 Sensitivity: CoreWeave runs only (dropping handoff round 5)

| Comparison | Result |
|---|---|
| arm-2c − arm-1h, rounds 1–4 | +3, +2, −1, +1 → mean +1.25, CI [−1.5, +4.0], p = 0.24 |
| arm-1h − arm-1 | 17.0 vs 13.2, +3.8, Welch p = 0.14 |
| arm-2c − arm-2b | 18.25 vs 17.0, +1.25, Welch p = 0.53 |

The single DeepInfra pair (arm-1h 21, arm-2c 18) pulls the handoff-arm memory effect from +1.25
down to +0.4, and lifts arm-1h's mean from 17.0 to 17.8.

## 3. Cost

### 3.1 Mean cost per run (S01–S10, handoffs included)

| Arm | Billed | Cold start each task | No caching | Billed w/o S01 | Cold start w/o S01 | No caching w/o S01 |
|---|---|---|---|---|---|---|
| arm-1 | $0.263 | $0.377 | $3.31 | $0.226 | $0.340 | $3.06 |
| arm-2b | $0.255 | $0.359 | $3.33 | $0.228 | $0.332 | $3.13 |
| arm-1h | $0.335 | $0.341 | $2.76 | $0.299 | $0.305 | $2.50 |
| arm-2c | $0.337 | $0.340 | $2.64 | $0.306 | $0.309 | $2.44 |

- **Billed** is lowest for the single-session arms, because their long session is almost entirely
  served from the prompt cache (98% of input tokens).
- **Cold start:** if the cache expires between tasks, the single-session arms pay full price at the
  start of every step on a large context. All four arms then cost $0.34–0.38.
- **No caching:** the handoff arms are cheaper (smaller contexts, about 100k peak against about
  180k).
- **Memory itself** changes cost by 1–3%, in either direction, within each design.
- **Handoff turns** cost about $0.016 per run (9 handoffs at about $0.002 each).

### 3.2 Tokens and work per run (means)

| Arm | Input tokens | Cached share | Output tokens | Reasoning share of output | Calls | Agent steps | Tool calls | Tool failures (5 runs) | Compactions per run | Peak context |
|---|---|---|---|---|---|---|---|---|---|---|
| arm-1 | 24.33M | 98.0% | 232k | 56% | 267 | 266 | 298 | 14 | 2,2,1,1,1 | 179k |
| arm-2b | 24.54M | 98.1% | 223k | 55% | 269 | 268 | 292 | 19 | 2,1,1,2,2 | 179k |
| arm-1h | 19.47M | 96.2% | 318k | 56% | 394 | 385 | 514 | 56 | 0 | 107k |
| arm-2c | 18.60M | 95.5% | 306k | 57% | 357 | 348 | 468 | 36 | 0 | 100k |

Fresh sessions make about 40–70% more calls and tool calls: every step starts by re-reading the
repository. They never compacted.

## 4. Time

Mean wall-clock minutes per step. This is coding time only: it excludes the memory capture gate
(about 110 s per step in the memory arms) and the handoff turns (about 1.0–1.3 min per run in
total).

| | S01 | S02 | S03 | S04 | S05 | S06 | S07 | S08 | S09 | S10 | Total |
|---|---|---|---|---|---|---|---|---|---|---|---|
| arm-1 | 4.8 | 1.2 | 2.6 | 1.3 | 5.9 | 2.0 | 5.5 | 2.3 | 5.0 | 5.8 | 36.3 |
| arm-2b | 3.3 | 1.4 | 2.7 | 1.3 | 5.5 | 2.6 | 4.7 | 2.4 | 6.0 | 4.8 | 34.5 |
| arm-1h | 3.7 | 2.6 | 3.3 | 1.9 | 7.2 | 4.5 | 5.9 | 4.0 | 8.0 | 8.2 | 49.4 |
| arm-2c | 3.6 | 1.9 | 2.5 | 1.8 | 7.8 | 4.0 | 6.2 | 3.1 | 8.5 | 6.8 | 46.5 |

No step hit the $2.50 or 45-minute limit. Every step ended with the agent finishing its turn
(`outcome = turn_finished`).

## 5. Memory and handoff behaviour

- **Recall size,** in mean characters injected on the task prompt:

  | | S02 | S03 | S04 | S05 | S06 | S07 | S08 | S09 | S10 |
  |---|---|---|---|---|---|---|---|---|---|
  | arm-2b | 6.6k | 6.5k | 7.4k | 8.0k | 7.9k | 8.3k | 8.1k | 8.2k | 8.2k |
  | arm-2c | 7.2k | 7.9k | 8.1k | 7.8k | 8.2k | 8.5k | 8.3k | 8.6k | 8.5k |

  - No step from S02 on was empty, in any memory run.
  - Arm-2c's handoff prompts drew a further 8.0–9.2k characters each, which went to the session
    writing the handoff.
- **Capture gate:** 108–111 s per step on average (max 124 s). Every capture receipt was
  `completed`.
- **Handoffs:** 45 per handoff arm, averaging about 6.7k characters (range 4.7–8.7k before
  cutting). 2 per arm were cut at 8,000 characters.
- **What recall contains:** facts and decisions from earlier steps, with timestamps, lifecycle
  status and citation ids. Examples: "Configuration precedence is defaults → file → environment →
  CLI", and "Use canonical UTC formatting with a trailing `Z` for `Ready.now`". Full texts are in
  `raw/recall/<run>/SNN-recall.log`.

## 6. Main findings

1. **In one long session, becos memory raised final correctness** from 13.2 to 17.0 of 21 tests
   (+3.8; paired p = 0.03, though n = 5). Billed cost and time were unchanged. The gain comes mostly
   from fewer unrepaired database-migration failures, and from never breaking earlier work.
2. **With a fresh session and a handoff at each step, memory added no detectable correctness**
   (+0.4) but **reduced variance** (sd 1.3 against 2.9). It had the fewest time-format failures
   left unfixed (1/5) and tied arm-2b for the fewest unrepaired migrations (1/5).
3. **Handoffs alone matched memory alone** (17.8 against 17.0). They cost about 30% more as billed,
   but slightly less with cold caches and 17–21% less with no caching.
4. **The two mechanisms overlap:** each is worth most when the other is absent.
