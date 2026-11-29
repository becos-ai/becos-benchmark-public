"""Results store: one row per agent run, plus grading results. SQLite, under results/."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager

from . import settings

_LOCK = threading.Lock()
_SCHEMA = """
create table if not exists runs (
  run_id text primary key, phase text, arm text, instance_id text, repo text, rule text,
  chain_position integer, rep integer,
  outcome text, steps integer, failed_steps integer,
  tok_input integer, tok_cache_read integer, tok_cache_write integer, tok_output integer, tok_reasoning integer,
  cost_usd real, host_cost_usd real, wall_ms integer, agent_wall_ms integer, prebuild_ms integer,
  max_prompt_tokens integer, compactions integer, retries integer, human_input_blocked integer,
  patch_bytes integer, budget_hit text,
  started_at real, ended_at real, notes text, summary_json text
);
create table if not exists grades (
  run_id text primary key, instance_id text, resolved integer, applied integer,
  f2p_passed integer, f2p_total integer, p2p_passed integer, p2p_total integer,
  grade_ms integer, detail text
);
create table if not exists gold_validation (
  instance_id text, label text, resolved integer, applied integer, detail text,
  primary key (instance_id, label)
);
create table if not exists task_sessions (
  session_key text primary key, run_id text not null, session_index integer not null,
  session_id text, outcome text, execution_ms integer, ingest_wait_ms integer,
  summary_json text not null
);
create table if not exists memory_units (
  tenant_id text primary key, run_id text not null unique
);
"""


def claim_tenant(tenant_id: str, run_id: str) -> None:
    """A tenant belongs to exactly one memory unit (a C task arm, or a B chain in one exercise run) and
    is never reused by another. Resuming the same unit with the same tenant is allowed."""
    with connect() as db:
        db.execute("insert or ignore into memory_units (tenant_id, run_id) values (?, ?)", (tenant_id, run_id))
        row = db.execute("select tenant_id from memory_units where run_id=?", (run_id,)).fetchone()
        if row is None or row["tenant_id"] != tenant_id:
            raise ValueError("tenant already used by another memory unit, or task tenant changed")


@contextmanager
def connect():
    settings.RESULTS.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        # Phase B runs one process per chain against the same file: wait for locks, don't fail.
        db = sqlite3.connect(settings.RESULTS / "runs.sqlite", timeout=60)
        db.row_factory = sqlite3.Row
        db.executescript(_SCHEMA)
        try:
            yield db
            db.commit()
        finally:
            db.close()


def upsert(table: str, row: dict) -> None:
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    values = [json.dumps(v) if isinstance(v, (dict, list)) else v for v in row.values()]
    with connect() as db:
        db.execute(f"insert or replace into {table} ({cols}) values ({marks})", values)


def query(sql: str, *args) -> list[dict]:
    with connect() as db:
        return [dict(r) for r in db.execute(sql, args).fetchall()]
