# Mobility result summaries

Result summaries for the mobility benchmark runs reported in the paper (§7, §9.1). Each `checkpoint-N/`
folder holds one set of rounds:

- `data/`: one row per run (`runs.csv`), per step (`steps.csv`) and per hidden test (`tests.csv`), plus the
  paired statistics (`stats.json`). `DATA_DICTIONARY.md` describes every column.
- `RESULTS.md`: the tables rendered from `data/`.
- `tools/build_data.py`: the script that produced `data/`, `RESULTS.md` tables and the recall logs from the raw
  run directories. The raw run directories and the prepared task package are **not** in this repository, so
  the script cannot be rerun from here; set `MOBILITY_RUNS` and `MOBILITY_PACKAGE` to your own copies.
- `checkpoint-6/raw/recall/<run>/S06-recall.log`: the recall text each memory run received at step S06, for
  all ten memory runs. The §7 excerpt in the paper is taken from `small-cp6-arm-2s-r1/S06-recall.log`. Recall
  logs for other steps and checkpoints are not included; references to them in `DATA_DICTIONARY.md` and
  `RESULTS.md` point to files that are not published.
- `RESULTS.md` refers to a `LIMITATIONS.md`, which is not included here. The paper's §9.1 and §11 state the
  limits that apply.
