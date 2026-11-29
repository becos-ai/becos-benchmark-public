"""Read-only barrier for the pinned plugin's *normal* capture path. Never submits a second remember.

Runs inside the task container while its OpenCode host is still alive, with the SAME HOME/XDG and
environment as that host. Requires the bundled plugin's Python bridge. Output is IDs/counts only.
Missing/disabled capture, dropped/dead-lettered events and unknown backend statuses fail closed.
"""
from __future__ import annotations

import glob
import json
import os
from pathlib import Path
import sys
import time


def completed(counts: dict, expected: int) -> bool:
    return (bool(counts) and all(isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in counts.values())
            and set(counts) <= {"completed"} and counts.get("completed", 0) == expected)


def unwrap(result: dict) -> dict:
    if result.get("isError"):
        raise ValueError("ingestion tool rejected request")
    if isinstance(result.get("structuredContent"), dict):
        return result["structuredContent"]
    for item in result.get("content", []):
        if item.get("type") == "text":
            value = json.loads(item["text"])
            if isinstance(value, dict):
                return value
    raise ValueError("missing ingestion status")


def wait(plugin_dir: str, session_id: str, timeout_ms: int, min_turns: int = 1) -> dict:
    """`min_turns`: turns the driver ran in this session (2 with a Phase C handoff turn). Without it
    the gate could pass once the first turn is ingested, before the plugin has buffered the second."""
    # This is an intentionally version-coupled reader of the bundle's existing bridge state.
    # Unknown schema never becomes success; verify it against each pinned plugin release.
    sys.path.insert(0, str(Path(plugin_dir) / "deliver"))
    import capture
    import gbrain_client

    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        buffers = []
        for path in glob.glob(os.path.join(capture._sessions_dir(), "*.json")):
            with capture._locked(path):
                buf = capture._load_buffer(path)
            sid = buf.get("session_id", "")
            if sid == session_id or sid.startswith(session_id + ":oc-location:"):
                buffers.append(buf)
        if buffers:
            expected = {}
            ids = []
            ready = True
            for buf in buffers:
                turns = buf.get("turns", [])
                # Every captured turn must have a persisted immutable ID and a delivery mark.
                if not turns or not all(t.get("uploaded") is True for t in turns):
                    ready = False
                    break
                sid = buf["session_id"]
                ids.extend(capture._event_id(buf, t) for t in turns)
                expected[sid] = len(turns)
            if ready and sum(expected.values()) < min_turns:
                ready = False
            if ready:
                url, token = capture._resolve_becos()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                result = gbrain_client.call_tool(url, token, "becos_repository_ingest_status",
                    {"session_ids": list(expected)}, min(15, remaining),
                    extra_headers=capture._becos_identity_headers())
                statuses = unwrap(result)
                if any(any(key in counts for key in ("terminal_failed", "failed", "partial"))
                       for counts in statuses.values() if isinstance(counts, dict)):
                    raise ValueError("terminal ingestion failure")
                if all(completed(statuses.get(sid, {}), n) for sid, n in expected.items()):
                    return {"status": "completed", "session_ids": list(expected), "event_ids": ids,
                            "counts": statuses}
        time.sleep(min(0.5, max(0, deadline - time.monotonic())))
    raise TimeoutError("capture or ingestion did not complete")


if __name__ == "__main__":
    try:
        min_turns = int(sys.argv[4]) if len(sys.argv) > 4 else 1
        print(json.dumps(wait(sys.argv[1], sys.argv[2], int(sys.argv[3]), min_turns)))
    except Exception:
        # No tracebacks, URLs, payloads or credentials in the driver's output.
        print(json.dumps({"status": "failed"}))
        sys.exit(2)
