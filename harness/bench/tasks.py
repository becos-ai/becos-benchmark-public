"""Download the datasets and build the pilot task manifest.

The manifest (tasks/pilot.jsonl, committed) holds only what the harness needs to run the agent:
ids, repo, dates, base commit, image, rule, chain position and the problem statement.
Grading data (gold patch, test patch, test lists, commands, log parser) goes to data/eval/<id>.json,
which is git-ignored and never mounted into an agent container.
"""
from __future__ import annotations

import json
import urllib.request
from collections import defaultdict
from pathlib import Path

from . import settings

_HF_API = "https://huggingface.co/api/datasets/{ds}/parquet/default"


def _get(url: str, attempts: int = 8) -> bytes:
    """GET with retry: Hugging Face rate-limits (HTTP 429) bursts of anonymous requests."""
    import time
    import urllib.error

    request = urllib.request.Request(url, headers={"User-Agent": "bench-harness"})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == attempts - 1:
                raise
            wait = int(error.headers.get("Retry-After") or 0) or min(300, 10 * 2 ** attempt)
            print(f"HTTP {error.code} from {url.split('/')[2]}; retrying in {wait}s")
            time.sleep(wait)
    raise RuntimeError("unreachable")


def fetch() -> None:
    """Download each dataset's parquet files into data/hf/<key>/<split>-<n>.parquet."""
    for key, ds in settings.DATASETS.items():
        listing = json.loads(_get(_HF_API.format(ds=ds)))
        wanted = settings.DATASET_SPLITS.get(key)
        out = settings.HF_DIR / key
        out.mkdir(parents=True, exist_ok=True)
        for split, urls in listing.items():
            if wanted and split not in wanted:
                continue
            for i, url in enumerate(urls):
                path = out / f"{split}-{i}.parquet"
                if not path.exists():
                    print(f"download {ds} {split} [{i}]")
                    path.write_bytes(_get(url))


def _rows(key: str):
    import pyarrow.parquet as pq

    for path in sorted((settings.HF_DIR / key).glob("*.parquet")):
        split = path.name.rsplit("-", 1)[0]
        for row in pq.read_table(path).to_pylist():
            row["_split"] = split
            yield row


def _language(key: str, row: dict) -> str:
    return row["_split"] if key == "swe-bench-live-multilang" else "python"


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return []
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            import ast
            return list(ast.literal_eval(value))
    return list(value)


def _eval_record(key: str, row: dict) -> dict:
    record = {
        "instance_id": row["instance_id"], "dataset": key, "repo": row["repo"],
        "docker_image": row["docker_image"], "base_commit": row["base_commit"],
        "patch": row["patch"], "test_patch": row["test_patch"],
        "FAIL_TO_PASS": _as_list(row.get("FAIL_TO_PASS")), "PASS_TO_PASS": _as_list(row.get("PASS_TO_PASS")),
    }
    if key == "swe-rebench":
        config = row.get("install_config") or {}
        if isinstance(config, str):
            import ast
            config = ast.literal_eval(config)
        record["test_cmd"] = config.get("test_cmd")
        record["log_parser_name"] = config.get("log_parser")
    else:
        record["rebuild_cmds"] = _as_list(row.get("rebuild_cmds"))
        record["test_cmds"] = _as_list(row.get("test_cmds"))
        record["print_cmds"] = _as_list(row.get("print_cmds"))
        record["log_parser_code"] = row.get("log_parser")
    return record


def build(include_optional: bool = True, repos: list | None = None, per_repo: int | None = None,
          out: Path | None = None) -> list[dict]:
    """Select tasks by repo and rule, order by created_at, write the task list + eval data.
    `per_repo` keeps the first N tasks of each repo's chain (the test run uses 3)."""
    since = {"A": settings.RULE_A_SINCE, "B": settings.RULE_B_SINCE}
    chosen: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
    seen: set[str] = set()
    for pilot in (repos if repos is not None else settings.PILOT):
        if pilot.optional and not include_optional:
            continue
        for row in _rows(pilot.dataset):
            if row["repo"] != pilot.repo or str(row["created_at"])[:10] < since[pilot.rule]:
                continue
            if row["instance_id"] in seen:
                continue
            seen.add(row["instance_id"])
            entry = {
                "instance_id": row["instance_id"], "dataset": pilot.dataset, "repo": row["repo"],
                "language": _language(pilot.dataset, row), "created_at": str(row["created_at"]),
                "base_commit": row["base_commit"], "docker_image": row["docker_image"], "rule": pilot.rule,
                "problem_statement": row["problem_statement"],
            }
            chosen[pilot.repo].append((entry, _eval_record(pilot.dataset, row)))
    manifest: list[dict] = []
    settings.EVAL_DIR.mkdir(parents=True, exist_ok=True)
    for repo, items in chosen.items():
        items.sort(key=lambda pair: pair[0]["created_at"])
        full_length = len(items)
        if per_repo:
            items = items[:per_repo]
        for position, (entry, record) in enumerate(items, start=1):
            entry["chain_position"] = position
            entry["chain_length"] = full_length
            manifest.append(entry)
            (settings.EVAL_DIR / f"{entry['instance_id']}.json").write_text(json.dumps(record))
    target = out or settings.MANIFEST
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w") as handle:
        for entry in manifest:
            handle.write(json.dumps(entry) + "\n")
    return manifest


def build_benchmark(out: Path | None = None) -> list[dict]:
    """Write the benchmark task list (tasks/benchmark.jsonl) from the explicit ids in settings: chains in
    created_at order with `kind`, `chain_id` and a 1..N `chain_position`; independent controls with
    `kind: independent` and their own single-task `chain_id`. Fails if an id is missing or breaks rule A."""
    wanted: dict[str, tuple[str, str, str]] = {}          # instance_id -> (kind, chain_id, dataset)
    for chain in settings.BENCHMARK_CHAINS:
        for instance_id in chain.instance_ids:
            wanted[instance_id] = ("chain", chain.chain_id, chain.dataset)
    for instance_id in settings.BENCHMARK_INDEPENDENT:
        wanted[instance_id] = ("independent", f"ind-{instance_id}", "swe-rebench")
    groups: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
    for dataset in sorted({dataset for _, _, dataset in wanted.values()}):
        for row in _rows(dataset):
            kind, chain_id, expected = wanted.get(row["instance_id"], (None, None, None))
            if expected != dataset or any(e["instance_id"] == row["instance_id"] for e, _ in groups[chain_id]):
                continue
            if str(row["created_at"])[:10] < settings.RULE_A_SINCE:
                raise SystemExit(f"{row['instance_id']} was created before {settings.RULE_A_SINCE} (rule A)")
            entry = {
                "instance_id": row["instance_id"], "dataset": dataset, "repo": row["repo"],
                "language": _language(dataset, row), "created_at": str(row["created_at"]),
                "base_commit": row["base_commit"], "docker_image": row["docker_image"], "rule": "A",
                "problem_statement": row["problem_statement"], "kind": kind, "chain_id": chain_id,
            }
            groups[chain_id].append((entry, _eval_record(dataset, row)))
    groups = {chain_id: items for chain_id, items in groups.items() if items}
    found = {entry["instance_id"] for items in groups.values() for entry, _ in items}
    if missing := sorted(set(wanted) - found):
        raise SystemExit(f"not in the downloaded datasets: {', '.join(missing)}")
    manifest: list[dict] = []
    settings.EVAL_DIR.mkdir(parents=True, exist_ok=True)
    order = [c.chain_id for c in settings.BENCHMARK_CHAINS] + [f"ind-{i}" for i in settings.BENCHMARK_INDEPENDENT]
    for chain_id in order:
        items = sorted(groups[chain_id], key=lambda pair: (pair[0]["created_at"], pair[0]["instance_id"]))
        for position, (entry, record) in enumerate(items, start=1):
            entry["chain_position"] = position
            entry["chain_length"] = len(items)
            manifest.append(entry)
            (settings.EVAL_DIR / f"{entry['instance_id']}.json").write_text(json.dumps(record))
    target = out or settings.ROOT / "tasks" / "benchmark.jsonl"
    with target.open("w") as handle:
        for entry in manifest:
            handle.write(json.dumps(entry) + "\n")
    return manifest


def load_manifest(path: Path | None = None) -> list[dict]:
    path = path or settings.MANIFEST
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def load_eval(instance_id: str) -> dict:
    return json.loads((settings.EVAL_DIR / f"{instance_id}.json").read_text())


def summary(manifest: list[dict]) -> str:
    by_repo: dict[str, list[dict]] = defaultdict(list)
    for entry in manifest:
        by_repo[entry.get("chain_id") or entry["repo"]].append(entry)
    lines = []
    for repo, entries in by_repo.items():
        lines.append(f"{repo:35s} rule {entries[0]['rule']}  {len(entries):3d} tasks  "
                     f"{entries[0]['created_at'][:10]} .. {entries[-1]['created_at'][:10]}  {entries[0]['language']}")
    lines.append(f"total {len(manifest)} tasks, {len({e['docker_image'] for e in manifest})} images")
    return "\n".join(lines)
