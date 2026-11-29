"""Issue-only localisation probe (PLAN.md §3.2).

The model sees ONLY the repository name and the problem statement, never the code, and is asked
which files must change. A task is flagged when the model names a file the real fix changes whose
path does not appear in the issue text: it located the fix without seeing the repo, which suggests
it has seen the fix before. Flagged tasks are reported separately, not silently dropped.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

from . import settings
from .tasks import load_eval, load_manifest

_PROMPT = """You are given only a GitHub issue from the repository {repo}. You cannot see the code.
Name the source files (repository-relative paths) that most likely need to change to resolve it,
most likely first, at most 5. Answer with JSON only: {{"files": ["path", ...]}}

Issue:
{issue}"""


def patch_files(patch: str) -> list[str]:
    files = []
    for line in patch.splitlines():
        if line.startswith("diff --git "):
            match = re.match(r"diff --git a/(\S+) b/(\S+)", line)
            if match:
                files.append(match.group(2))
    return files


def score(predicted: list[str], gold_files: list[str], issue: str) -> dict:
    """Pure scoring, unit-tested: hits, and hits whose path is not given away by the issue text."""
    norm = lambda p: p.strip().lstrip("./")
    gold = {norm(f) for f in gold_files}
    pred = [norm(p) for p in predicted if isinstance(p, str)]
    hits = [p for p in pred if p in gold]
    hidden_hits = [p for p in hits if p not in issue and p.rsplit("/", 1)[-1] not in issue]
    return {"predicted": pred, "gold": sorted(gold), "hits": hits, "hidden_hits": hidden_hits,
            "flagged": bool(hidden_hits)}


def _ask(repo: str, issue: str, api_key: str) -> list[str]:
    # Same model and pinned provider as the agent runs, through OpenRouter's chat-completions API.
    body = {"model": settings.PROBE_MODEL, "reasoning": {"enabled": True},
            "provider": {"order": [settings.OPENROUTER_PROVIDER], "quantizations": [settings.OPENROUTER_QUANTIZATION],
                         "allow_fallbacks": False},
            "messages": [{"role": "user", "content": _PROMPT.format(repo=repo, issue=issue[:60_000])}]}
    request = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                payload = json.loads(response.read())
            break
        except urllib.error.HTTPError as error:
            if error.code in (429, 500, 502, 503) and attempt < 4:
                time.sleep(5 * 2 ** attempt)
                continue
            raise
    choices = payload.get("choices") or [{}]
    text = (choices[0].get("message") or {}).get("content") or ""
    match = re.search(r"\{.*\}", text, re.S)
    try:
        return list(json.loads(match.group(0)).get("files", [])) if match else []
    except json.JSONDecodeError:
        return []


def run(only: str | None = None) -> list[dict]:
    api_key = os.environ.get(settings.API_KEY_ENV)
    if not api_key:
        raise SystemExit(f"{settings.API_KEY_ENV} is not set")
    done = {}
    if settings.PROBE_RESULTS.exists():
        for line in settings.PROBE_RESULTS.read_text().splitlines():
            row = json.loads(line)
            done[row["instance_id"]] = row
    results = []
    for entry in load_manifest():
        if only and only not in entry["instance_id"]:
            continue
        if entry["instance_id"] in done:
            results.append(done[entry["instance_id"]])
            continue
        gold = patch_files(load_eval(entry["instance_id"])["patch"])
        predicted = _ask(entry["repo"], entry["problem_statement"], api_key)
        row = {"instance_id": entry["instance_id"], "repo": entry["repo"], "rule": entry["rule"],
               **score(predicted, gold, entry["problem_statement"])}
        results.append(row)
        with settings.PROBE_RESULTS.open("a") as out:
            out.write(json.dumps(row) + "\n")
        print(f"{entry['instance_id']}: flagged={row['flagged']} hits={row['hits']}")
    return results
