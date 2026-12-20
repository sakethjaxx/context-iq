"""Contract tests against the real Claude Code binary and a local stub model. Cost: $0."""
import json
import os
import re
import select
import signal
import sys
import time

import pytest

import claude_harness as h
from transcript import parse_transcript

pytestmark = pytest.mark.skipif(not h.CLAUDE, reason="Claude Code binary not installed")


def total(u):
    return sum(u.values())


def test_tracker_matches_served_usage_through_tools_and_compaction(tmp_path):
    read = ("Read", {"file_path": str(tmp_path / "proj" / "a.txt")})
    script = [h.tools([read, read, read], h.usage(10, 20_000, 0, 300)),
              h.text("done", h.usage(5, 900, 20_000, 40)),
              h.text("<summary>short</summary>", h.usage(7, 0, 20_900, 50)),
              h.text("after", h.usage(3, 9_000, 0, 20))]
    with h.Session(tmp_path, script) as s:
        s.ask("read it")
        u = parse_transcript(s.transcript)
        assert u.responses == 2
        assert u.live_context_tokens == total(s.stub.served[-1])
        for field in h.usage(0, 0, 0, 0):
            assert getattr(u, field) == sum(x[field] for x in s.stub.served)

        s.ask("/compact")
        u = parse_transcript(s.transcript)
        assert u.compactions == 1 and u.live_is_estimate

        s.ask("continue")
        u = parse_transcript(s.transcript)
        assert u.live_context_tokens == total(s.stub.served[-1]) and not u.live_is_estimate


def tool_report(stub, request):
    """Decode the tool result Claude Code sent back to the model."""
    blocks = [b for m in stub.requests[request]["messages"] if isinstance(m["content"], list)
              for b in m["content"] if b.get("type") == "tool_result"]
    content = blocks[-1]["content"]
    raw = content if isinstance(content, str) else content[0]["text"]
    return json.JSONDecoder().raw_decode(raw)[0]  # Claude Code may append its own note


HEALTH = ("mcp__context-iq__get_context_pressure_score", {})


def test_mcp_server_reports_exact_tokens_inside_a_live_session(tmp_path):
    first, second = h.usage(12, 61_000, 3_000, 77), h.usage(4, 100_000, 64_000, 30)
    script = [h.tools([HEALTH], first), h.tools([HEALTH], second), h.text("shown", h.usage(1, 1, 1, 1))]
    with h.Session(tmp_path, script) as s:
        s.ask("check my context health", *s.mcp_args())
        for request, served, status in ((1, first, "fresh"), (2, second, "strained")):
            report = tool_report(s.stub, request)
            assert report["live_context_tokens"] == total(served)
            assert report["session_id"] == s.session_id
            assert (report["session_match"], report["status"]) == ("exact", status)


def test_parallel_session_in_same_project_is_not_confused(tmp_path):
    mine = h.usage(1, 30_000, 0, 9)
    script = [h.tools([HEALTH], mine), h.text("ok", h.usage(1, 1, 1, 1))]
    with h.Session(tmp_path, script) as s:
        folder = s.config / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(s.project))
        folder.mkdir(parents=True)
        other = folder / "other.jsonl"
        other.write_text(json.dumps({"type": "assistant", "message": {
            "id": "x", "model": h.MODEL, "usage": h.usage(199_000, 0, 0, 0)}}) + "\n")
        os.utime(other, (4e9, 4e9))  # always looks like the most recent session
        s.ask("health", *s.mcp_args())
        report = tool_report(s.stub, 1)
    assert report["session_id"] == s.session_id and report["live_context_tokens"] == total(mine)


@pytest.mark.skipif(sys.platform == "win32", reason="needs a pseudo terminal")
def test_statusline_receives_exact_numbers_from_interactive_session(tmp_path):
    import pty
    served = h.usage(12, 61_000, 3_000, 77)
    with h.Session(tmp_path, [h.text("hi", served)]) as s:
        (s.config / ".claude.json").write_text(json.dumps({
            "hasCompletedOnboarding": True, "theme": "dark",
            "customApiKeyResponses": {"approved": ["sk-stub"], "rejected": []},
            "projects": {str(s.project): {"hasTrustDialogAccepted": True}}}))
        (s.config / "settings.json").write_text(json.dumps({"statusLine": {
            "type": "command", "command": f"'{sys.executable}' '{h.REPO}/statusline.py'"}}))
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(s.project)
            os.execve(h.CLAUDE, ["claude", "--model", h.MODEL], {**s.env, "TERM": "xterm-256color"})
        snap, typed, screen, start = {}, False, b"", time.monotonic()
        try:
            while time.monotonic() - start < 40 and snap.get("live_context_tokens") != total(served):
                if select.select([fd], [], [], 0.2)[0]:
                    screen += os.read(fd, 65536)
                if not typed and b"ContextIQ" in screen:  # status line drawn, so input is ready
                    time.sleep(1)
                    os.write(fd, b"hello")
                    time.sleep(0.5)
                    os.write(fd, b"\r")
                    typed = True
                for p in (s.config / "context-iq").glob("*.json"):
                    snap = json.loads(p.read_text())
        finally:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            os.close(fd)
    assert snap.get("live_context_tokens") == total(served)
    assert snap["context_window"] == 200_000
