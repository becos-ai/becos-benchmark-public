# BECOS benchmark

Code, tasks and results for the paper **BECOS: Consolidating Session Evidence for Coding Teams**
(Nikhil Kumar Jha and Amitoj Cheema, becosAI, 2026).

BECOS turns past coding-agent sessions into claims (decisions, requirements, findings), each kept with
who stated it, its status and its source session, and gives a later task a small packet of that evidence.
The paper evaluates it on five benchmarks:

- **Team questions:** on a real team's questions whose answers existed only in past sessions, an agent
  with BECOS was correct in 8 of 9 runs, against none without memory.
- **Mobility:** over ten sequential coding tasks, the final code passed about 18 of 21 hidden tests with
  BECOS, against 14 without.
- **RAG in a Trenchcoat:** highest of the memory systems compared on all four stated-rule tests.
- **LoCoMo:** with a tenth of the text, 7 to 11 points ahead of the whole conversation with one answer
  model and level with the other.
- **BEAM:** with about 2% of the tokens, ahead on all ten abilities under the same prompt.

## The paper

- [`paper/becos-paper.pdf`](paper/becos-paper.pdf): the paper (19 pages).
- [`paper/paper.md`](paper/paper.md): its source, with the figures beside it in [`paper/`](paper/).
  [`paper/fig1.py`](paper/fig1.py) regenerates Figure 1.
- arXiv: link to be added once the paper is announced.

## What is in this repository

| Folder | What it holds | Paper |
|---|---|---|
| [`mobility/`](mobility/) | The mobility task: step prompts S01–S10 in `steps/`, API and adapter contracts, the hidden tests in `acceptance/`, and the tools that prepared, ran and graded the runs in `tools/` | §7, §9.1 |
| [`results/`](results/) | Per-run, per-step and per-test data for the mobility runs, the tables built from it, and the S06 recall logs behind §7 | §7, §9.1 |
| [`harness/`](harness/) | Our general benchmark harness: coding-agent driver, task containers and grading. Its README describes its SWE-bench setup | – |

### Mobility benchmark

One backend is built in ten dependent tasks, S01–S10. After each task, hidden tests run offline and are
never shown to the agent; the score is how many of 21 tests the final code passes.
[`mobility/hidden_test_map.csv`](mobility/hidden_test_map.csv) lists which tests belong to each step. The
ten steps use requirements R01–R05; `acceptance/` also holds tests for later requirements that these runs
did not reach. The agent was OpenCode with DeepSeek V4.1 Flash.

Results are grouped by the set of rounds they came from:

| Folder | Setups | Paper |
|---|---|---|
| [`results/checkpoint-1/`](results/checkpoint-1/), [`results/checkpoint-3/`](results/checkpoint-3/) | Continuous session and fresh session with a handoff note, each with and without BECOS | §9.1, "Compared with a handoff note" |
| [`results/checkpoint-6/`](results/checkpoint-6/) | Fresh session for every task, no handoff note, with and without BECOS | §7, §9.1 |

Setup names in the result files:

| Name | Setup |
|---|---|
| `arm-1` / `arm-2b` | Continuous session, without / with BECOS |
| `arm-1h` / `arm-2c` | Fresh session with a handoff note, without / with BECOS |
| `arm-1s` / `arm-2s` | Fresh session, no handoff note, without / with BECOS |

Each `results/checkpoint-N/` folder has `RESULTS.md` (the tables), `data/` (CSV files and paired
statistics, described in `DATA_DICTIONARY.md`) and `tools/build_data.py` (the script that built them).
See [`results/README.md`](results/README.md) for what is and is not included.

### Other benchmarks

- **Team questions** (§9.2): the questions and per-run results are at
  [becos.ai/benchmark](https://becos.ai/benchmark). The sessions behind them are private.
- **LoCoMo** (§9.4): answers, judge verdicts and scoring script are in
  [becos-ai/locomo-results](https://github.com/becos-ai/locomo-results).
- **RAG in a Trenchcoat** (§9.3) and **BEAM** (§9.5) are public benchmarks; the paper and its
  Appendix B give the settings used.

## What is not included

- The BECOS memory service itself. Runs with memory need a running BECOS backend.
- The raw run directories and the prepared task package. `build_data.py` reads them from
  `MOBILITY_RUNS` and `MOBILITY_PACKAGE`, so it cannot be rerun from this repository alone.
- Recall logs other than step S06 of `checkpoint-6`.

## Citation

```bibtex
@misc{jha2026becos,
  title  = {BECOS: Consolidating Session Evidence for Coding Teams},
  author = {Jha, Nikhil Kumar and Cheema, Amitoj},
  year   = {2026},
  note   = {arXiv identifier to be added}
}
```

## Licence

MIT. See [`LICENSE`](LICENSE).
