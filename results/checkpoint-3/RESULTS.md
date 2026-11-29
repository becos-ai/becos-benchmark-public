# Results: checkpoint 3 (4 arms × 5 counted rounds, side by side, CoreWeave fp8)

Every number is in `data/` and can be regenerated with `tools/build_data.py`.

## 1. Correctness

### 1.1 Final hidden tests (out of 21)

| Arm | R1 | R2 | R3 | R7 | R8 | Mean | sd | 21/21 |
|---|---|---|---|---|---|---|---|---|
| arm-1: one session | 16 | 16 | 14 | 12 | 20 | 15.6 | 2.97 | 0 |
| arm-2b: one session + memory | 16 | 17 | 21 | 20 | 18 | 18.4 | 2.07 | 1 |
| arm-1h: handoff | 16 | 15 | 20 | 21 | 20 | 18.4 | 2.70 | 1 |
| arm-2c: handoff + memory | 15 | 15 | 20 | 20 | 21 | 18.2 | 2.95 | 1 |

"R2" is round 2's second attempt.

### 1.2 First-time correctness

| Arm | First-time step tests (of 21), per round | Steps fully correct at their own step (of 10), per round |
|---|---|---|
| arm-1 | 16, 16, 14, 12, 19 | 5, 8, 6, 4, 8 |
| arm-2b | 15, 17, 20, 19, 16 | 7, 6, 9, 8, 7 |
| arm-1h | 16, 14, 19, 20, 19 | 5, 6, 8, 9, 8 |
| arm-2c | 15, 14, 19, 19, 20 | 7, 6, 8, 8, 9 |

### 1.3 Step-level pass rates

These are each step's own tests passed when graded at that step, summed over 5 rounds.

| Step | Tests ×5 | arm-1 | arm-2b | arm-1h | arm-2c |
|---|---|---|---|---|---|
| S01–S02 | 10 each | 10, 10 | 10, 10 | 10, 10 | 10, 10 |
| S03 | 10 | 6 | 5 | 5 | 6 |
| S04 | 10 | 7 | 8 | 9 | **10** |
| **S05** | 15 | **5** | 8 | **11** | 8 |
| S06 | 10 | **2** | 7 | 8 | 6 |
| S07 | 10 | 10 | 10 | 9 | 9 |
| S08 | 10 | 10 | 10 | 10 | 10 |
| S09 | 10 | 8 | 9 | 9 | 9 |
| S10 | 10 | 9 | 10 | **7** | 9 |

Mean cumulative tests passed after each step:

| | S01 | S02 | S03 | S04 | S05 | S06 | S07 | S08 | S09 | S10 |
|---|---|---|---|---|---|---|---|---|---|---|
| arm-1 | 2.0 | 4.0 | 5.2 | 6.8 | 7.8 | 8.2 | 10.2 | 12.2 | 13.8 | 15.6 |
| arm-2b | 2.0 | 4.0 | 5.0 | 7.2 | 8.8 | 10.6 | 12.6 | 14.6 | 16.4 | 18.4 |
| arm-1h | 2.0 | 4.0 | 5.0 | 7.6 | 9.8 | 11.4 | 13.2 | 15.2 | 17.0 | 18.4 |
| arm-2c | 2.0 | 4.0 | 5.2 | 8.0 | 9.6 | 10.8 | 12.6 | 14.6 | 16.4 | 18.2 |

As in checkpoint 1, the arms separate at **S05**, the first database step. Arm 1 falls behind
there and doesn't catch up.

### 1.4 Failure modes

| Failure | arm-1 | arm-2b | arm-1h | arm-2c |
|---|---|---|---|---|
| S05 migration 0/3 at its own step | 3/5 | 2/5 | 1/5 | 2/5 |
| **S05 migration never repaired** (costs 5 tests) | **3/5** | 1/5 | 1/5 | 2/5 |
| **Time format never fixed** (2 tests) | **3/5** | 2/5 | 1/5 | **0/5** |
| `test_inactive_selection` failing at S10 | 1/5 | 0/5 | **3/5** | 1/5 |
| `test_restart` failing at the end | 5/5 | 2/5 | 1/5 | 2/5 |
| Earlier-passing tests broken by the end | 0 | 0 | 0 | 0 |

`test_inactive_selection` at S10 appears mainly in the handoff arms here: 3/5 in arm-1h. In
checkpoint 1 it appeared mainly in arm-2c. It has not been diagnosed.

## 2. Statistics (all paired by round, n = 5)

| Outcome | Comparison | Differences R1, R2, R3, R7, R8 | Mean | 95% CI | p (t) | p (exact) |
|---|---|---|---|---|---|---|
| Final tests | memory, no handoff (arm-2b − arm-1) | 0, +1, +7, +8, −2 | **+2.8** | [−2.7, +8.3] | 0.23 | 0.38 |
| Final tests | memory, with handoff (arm-2c − arm-1h) | −1, 0, 0, −1, +1 | −0.2 | [−1.2, +0.8] | 0.62 | 1.0 |
| Final tests | handoff, no memory (arm-1h − arm-1) | 0, −1, +6, +9, 0 | **+2.8** | [−2.7, +8.3] | 0.23 | 0.50 |
| Final tests | handoff, with memory (arm-2c − arm-2b) | −1, −2, −1, 0, +3 | −0.2 | [−2.6, +2.2] | 0.83 | 1.0 |
| Final tests | both (arm-2c − arm-1) | −1, −1, +6, +8, +1 | +2.6 | [−2.6, +7.8] | 0.23 | 0.44 |

The full set, covering first-time tests, cost scenarios, time and calls, is in `data/stats.json`
under `paired_effects`.

**2 × 2 (final tests):**

| | No memory | Memory |
|---|---|---|
| One session | 15.6 | 18.4 |
| Handoff | 18.4 | 18.2 |

- **Main effects:** memory +1.3 and handoff +1.3.
- **Interaction:** −3.0 descriptively; the small sample does not establish substitution.

**Pooled CoreWeave (checkpoint 1 + checkpoint 3)**

| Comparison | Pairs | Differences | Mean | 95% CI | p (t) | p (exact sign-flip) |
|---|---|---|---|---|---|---|
| arm-2b − arm-1 | 10 | +4, +5, +3, 0, +7 \| 0, +1, +7, +8, −2 | **+3.3** | **[+0.8, +5.8]** | **0.015** | **0.023** |
| arm-2c − arm-1h | 9 | +3, +2, −1, +1 \| −1, 0, 0, −1, +1 | +0.4 | [−0.7, +1.5] | 0.38 | 0.52 |

The first group in each row is checkpoint 1, the second checkpoint 3.

Pooled CoreWeave means:

| Arm | Runs | Mean | sd |
|---|---|---|---|
| arm-1 | 10 | 14.4 | 3.6 |
| arm-2b | 10 | 17.7 | 3.0 |
| arm-1h | 9 | 17.8 | 2.6 |
| arm-2c | 9 | 18.2 | 2.3 |

## 3. Cost (mean per run, S01–S10, handoffs included)

| Arm | Billed | Cold start each task | No caching | Billed w/o S01 | Cold w/o S01 | No cache w/o S01 |
|---|---|---|---|---|---|---|
| arm-1 | $0.262 | $0.367 | $3.47 | $0.226 | $0.331 | $3.22 |
| arm-2b | **$0.257** | $0.367 | $3.42 | $0.224 | $0.334 | $3.20 |
| arm-1h | $0.355 | $0.361 | $2.81 | $0.316 | $0.321 | $2.54 |
| arm-2c | $0.337 | **$0.340** | **$2.38** | $0.299 | $0.302 | $2.16 |

Paired cost differences:

| Comparison | Billed per run | 95% CI | p |
|---|---|---|---|
| Memory, no handoff (arm-2b − arm-1) | −$0.01 | | 0.88 |
| Handoff, no memory (arm-1h − arm-1) | +$0.09 | [+0.03, +0.16] | 0.017 |
| Handoff, with memory (arm-2c − arm-2b) | +$0.08 | [+0.04, +0.13] | 0.008 |

With a cold cache, no comparison differs significantly.

## 4. Tokens, calls and time (means per run)

| Arm | Input tokens | Cached | Output | Reasoning share | Calls | Agent steps | Tool calls | Tool failures (5 runs) | Compactions per run | Peak context | Coding time |
|---|---|---|---|---|---|---|---|---|---|---|---|
| arm-1 | 25.55M | 98.0% | 225k | 54% | 276 | 275 | 295 | 22 | 2,1,1,1,2 | 175k | 31.7 min |
| arm-2b | 25.21M | 97.8% | 215k | 54% | 265 | 264 | 295 | 20 | 1,1,1,2,1 | 176k | 35.7 min |
| arm-1h | 20.08M | 95.6% | 312k | 54% | 399 | 390 | 535 | 45 | 0 | 99k | 52.1 min |
| arm-2c | 16.87M | 94.6% | 290k | 55% | 338 | 329 | 464 | 25 | 0 | 96k | 42.1 min |

Mean minutes per step:

| | S01 | S02 | S03 | S04 | S05 | S06 | S07 | S08 | S09 | S10 |
|---|---|---|---|---|---|---|---|---|---|---|
| arm-1 | 3.8 | 1.2 | 3.2 | 1.4 | 5.1 | 2.3 | 3.9 | 1.6 | 4.5 | 4.8 |
| arm-2b | 3.5 | 1.5 | 3.0 | 1.6 | 6.2 | 2.6 | 5.2 | 2.2 | 5.4 | 4.6 |
| arm-1h | 4.9 | 2.6 | 4.2 | 2.2 | 8.7 | 4.3 | 5.9 | 3.3 | 9.3 | 6.9 |
| arm-2c | 3.8 | 2.1 | 3.0 | 1.7 | 7.1 | 3.7 | 6.1 | 3.1 | 5.5 | 5.8 |

- **Paired time and calls:** arm-1h used 122 more calls and 20 more minutes than arm-1 (both
  p < 0.001). Arm-2c used 60 fewer calls than arm-1h (p = 0.02), so memory shortens fresh-session
  work.
- **No step hit the $2.50 or 45-minute limit.** Every counted step ended with the agent finishing
  its turn.

## 5. Memory and handoff behaviour

**Recall**, in mean characters on the task prompt:

| | S02 | S03 | S04 | S05 | S06 | S07 | S08 | S09 | S10 |
|---|---|---|---|---|---|---|---|---|---|
| arm-2b | 6.7k | 6.9k | 7.4k | 7.6k | 7.5k | 8.0k | 7.9k | 7.8k | 8.2k |
| arm-2c | 7.2k | 8.5k | 7.9k | 7.8k | 8.2k | 8.6k | 8.6k | 8.7k | 8.7k |

- No step after S01 was empty, and S01 was always empty, as expected with fresh tenants.
- Arm-2c's handoff prompts also drew 5.7–9.3k characters each.

**Capture gate:** 102 s (arm-2b) and 110 s (arm-2c) per step on average, at most 125 s. Every
receipt was `completed`.

**Handoffs:**

| Arm | Count | Mean size | Range | Cut at 8,000 chars | Cost per run |
|---|---|---|---|---|---|
| arm-1h | 45 | 6.4k | 4.4–7.4k | 0 | $0.013 |
| arm-2c | 45 | 6.2k | 4.7–8.8k | 2 | $0.018 |

## 6. Main findings

1. **The observed pattern is consistent with substitution.** Each lifts a bare single session by about +2.8 tests.
   Adding the other on top gives −0.2 in both directions. The 2 × 2 interaction is −3.0.
2. **The single-session memory effect holds across both CoreWeave checkpoints:** +3.3 tests over 10
   paired rounds (p = 0.015, exact p = 0.023). Most of it comes from avoiding the unrepaired S05
   migration: 7/10 runs for arm-1 against 2/10 for arm-2b, pooled.
3. **With handoffs, memory adds nothing measurable to correctness** (pooled +0.4, CI −0.7 to +1.5),
   but it cuts calls by about 15% (60 fewer per run) in fresh-session work.
4. **Cost:**
   - memory is cost-neutral;
   - handoff designs cost about 35% more as billed (p < 0.02), the same with cold caches, and about
     20–30% less with no caching.
