"""Read exact token usage from a Claude Code session transcript (JSONL).

Two rules make the numbers right:

1. One API response is written as several rows, one per content block, and every
   row repeats the same usage object. Count each message.id once.
2. Live context is the LAST main loop response, not a sum. Subagent rows
   (isSidechain) live in their own context window and are ignored.
"""
import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

USAGE_FIELDS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
TAIL_BYTES = 1_000_000


@dataclass
class TranscriptUsage:
    model: str | None = None
    responses: int = 0
    input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0
    output_tokens: int = 0
    live_context_tokens: int = 0
    # True between a compaction and the next response: Claude Code's own
    # postTokens figure omits system prompt and tools, so it is a lower bound.
    live_is_estimate: bool = False
    compactions: int = 0


def parse_transcript(path) -> TranscriptUsage:
    by_id: dict[str, dict] = {}
    out = TranscriptUsage()
    last_id = None
    with open(path, "rb") as f:
        for raw in f:
            # Cheap prefilter: tool output rows can be megabytes, skip decoding them.
            if b'"assistant"' not in raw and b'"compact_boundary"' not in raw:
                continue
            try:
                row = json.loads(raw)
            except ValueError:
                continue  # last line may be half written while the session is live
            if not isinstance(row, dict) or row.get("isSidechain"):
                continue
            if row.get("type") == "system" and row.get("subtype") == "compact_boundary":
                out.compactions += 1
                out.live_context_tokens = int((row.get("compactMetadata") or {}).get("postTokens") or 0)
                out.live_is_estimate = True
                last_id = None
                continue
            message = row.get("message")
            if row.get("type") != "assistant" or not isinstance(message, dict):
                continue
            usage, ident = message.get("usage"), message.get("id")
            if not usage or not ident or message.get("model") == "<synthetic>":
                continue
            # Rows of one response can carry partial counts while streaming: keep the largest.
            seen = by_id.setdefault(ident, dict.fromkeys(USAGE_FIELDS, 0))
            for k in USAGE_FIELDS:
                seen[k] = max(seen[k], int(usage.get(k) or 0))
            out.model = message.get("model") or out.model
            last_id = ident
            out.live_context_tokens = sum(seen.values())
            out.live_is_estimate = False
    out.responses = len(by_id)
    for k in USAGE_FIELDS:
        setattr(out, k, sum(u[k] for u in by_id.values()))
    return out


def config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def _candidates(project_dir) -> list[Path]:
    found = []
    for p in {str(project_dir), os.path.realpath(project_dir)}:
        found += (config_dir() / "projects" / re.sub(r"[^A-Za-z0-9]", "-", p)).glob("*.jsonl")
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)


def find_transcript(project_dir, session_id: str | None = None) -> Path | None:
    """Transcript for session_id, or the most recently written one for the project."""
    return next((p for p in _candidates(project_dir) if session_id in (None, p.stem)), None)


def find_calling_transcript(project_dir, tool_use_id: str, timeout: float = 1.0) -> Path | None:
    """Transcript of the session that issued this tool call.

    Claude Code flushes a response to disk shortly AFTER dispatching its tools
    (84 ms measured on 2.1.353), so wait for the row to land. Matching on the
    call id also picks the right session among parallel ones.
    """
    needle, deadline = json.dumps(tool_use_id).encode(), time.monotonic() + timeout
    while True:
        for path in _candidates(project_dir)[:20]:
            with open(path, "rb") as f:
                f.seek(max(0, path.stat().st_size - TAIL_BYTES))
                # Bookkeeping rows carry the id before the usage row lands: require both.
                if any(needle in row and b'"usage"' in row for row in f.read().splitlines()):
                    return path
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.02)
