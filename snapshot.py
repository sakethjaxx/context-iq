"""Per session snapshots written by the status line, read by the MCP server and dashboard.

The status line is the only place Claude Code publishes the true context window
size, so it is saved here. One file per session: parallel sessions never
overwrite each other.
"""
import json
import os
import re
import tempfile
from pathlib import Path

from meter import SessionStats, assumed_window
from transcript import config_dir, find_transcript, parse_transcript


def state_dir() -> Path:
    return config_dir() / "context-iq"


def _path(session_id: str) -> Path:
    return state_dir() / (re.sub(r"[^A-Za-z0-9_-]", "_", session_id) + ".json")


def save(payload: dict) -> dict:
    """Distil the status line payload into a snapshot and store it atomically."""
    cw = payload.get("context_window") or {}
    workspace = payload.get("workspace") or {}
    snap = {
        "session_id": payload["session_id"],
        "transcript_path": payload.get("transcript_path"),
        "project_dir": workspace.get("project_dir") or payload.get("cwd"),
        "model": (payload.get("model") or {}).get("id"),
        "context_window": cw.get("context_window_size"),
        "live_context_tokens": (cw.get("total_input_tokens") or 0) + (cw.get("total_output_tokens") or 0),
    }
    state_dir().mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=state_dir(), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(snap, f)
    os.replace(tmp, _path(snap["session_id"]))
    return snap


def load(session_id: str) -> dict | None:
    try:
        return json.loads(_path(session_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def newest() -> dict | None:
    files = sorted(state_dir().glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return load(files[0].stem) if files else None


def session_report(project_dir=None, session_id: str | None = None) -> dict | None:
    """Full report. Tokens come from the transcript, window size from the snapshot."""
    snap = load(session_id) if session_id else None
    if snap and snap.get("transcript_path") and os.path.exists(snap["transcript_path"]):
        path = Path(snap["transcript_path"])
    else:
        path = find_transcript(project_dir or os.getcwd(), session_id)
    if path is None:
        return None
    snap = snap or load(path.stem) or {}
    usage = parse_transcript(path)

    window = snap.get("context_window")
    source = "claude_code"
    if not window:
        window, source = assumed_window(usage.model, usage.live_context_tokens), "assumed"
    stats = SessionStats(model=usage.model or snap.get("model") or "unknown", window=window)
    stats.update_live_context(usage.live_context_tokens)
    return {
        "session_id": path.stem,
        "model": stats.model,
        "context_pressure_score": stats.context_pressure_score,
        "status": stats.status,
        "live_context_tokens": usage.live_context_tokens,
        "live_is_estimate": usage.live_is_estimate,
        "context_window": window,
        "context_window_source": source,
        "used_percent": round(100 * usage.live_context_tokens / window, 1),
        "tokens_remaining": max(0, stats.usable_window - usage.live_context_tokens),
        "compactions": usage.compactions,
        "usage": {
            "responses": usage.responses,
            "input_tokens": usage.input_tokens,
            "cache_creation_input_tokens": usage.cache_creation_input_tokens,
            "cache_read_input_tokens": usage.cache_read_input_tokens,
            "output_tokens": usage.output_tokens,
        },
    }
