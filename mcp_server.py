"""ContextIQ MCP (Model Context Protocol) server. Read only: the model reports nothing.

Token counts come from Claude Code's own session transcript, because a model
cannot observe its own token usage.
"""
import os
from typing import Any

from mcp.server.mcpserver import Context, MCPServer

import snapshot
from transcript import find_calling_transcript

RECOMMENDATIONS = {
    "fresh": "Plenty of room. No action needed.",
    "warm": "Filling up. Finish the current task before starting a new one.",
    "strained": "High context pressure. Consider /compact, or /clear if switching tasks.",
    "critical": "Nearly full. Run /compact or /clear now.",
}

app = MCPServer("context-iq")


def _report(ctx: Context) -> dict[str, Any]:
    project = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    call_id = dict(ctx.request_context.meta or {}).get("claudecode/toolUseId")
    path = find_calling_transcript(project, call_id) if call_id else None
    report = snapshot.session_report(project, path.stem if path else None)
    if report is None or not report["live_context_tokens"]:
        return {"error": "No token usage recorded for this project yet."}
    return {**report, "session_match": "exact" if path else "most_recent"}


@app.tool()
def get_context_pressure_score(ctx: Context) -> dict[str, Any]:
    """Context pressure and session health. Call when asked about session or context health."""
    report = _report(ctx)
    if "error" in report:
        return report
    report.pop("usage")
    return {**report, "recommendation": RECOMMENDATIONS[report["status"]]}


@app.tool()
def get_session_stats(ctx: Context) -> dict[str, Any]:
    """Full token usage for this session, each API response counted once."""
    return _report(ctx)


if __name__ == "__main__":
    app.run("stdio")
