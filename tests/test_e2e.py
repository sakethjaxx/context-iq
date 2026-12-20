"""Checks against the real Claude Code binary, with a local stub model that serves
known token counts. Costs nothing. Skipped when claude or mcp is not installed."""
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import claude_code as cc
import mcp_server
from tests import claude_harness as h

READY = bool(h.CLAUDE) and mcp_server.Server is not None
HEALTH = ("mcp__context-iq__get_context_pressure_score", {})


def used(u):
    """Tokens in context the way Claude Code counts them: everything but the output."""
    return sum(u.values()) - u["output_tokens"]


def tool_report(stub, request):
    blocks = [b for m in stub.requests[request]["messages"] if isinstance(m["content"], list)
              for b in m["content"] if b.get("type") == "tool_result"]
    content = blocks[-1]["content"]
    outer = json.JSONDecoder().raw_decode(content if isinstance(content, str) else content[0]["text"])[0]
    return json.loads(outer["result"]) if "result" in outer else outer


class SetupTest(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("REQUIRE_E2E"), "only enforced in CI")
    def test_prerequisites_present(self):
        self.assertTrue(READY, "claude and mcp must be installed, or the tests below are silently skipped")


@unittest.skipUnless(READY, "needs the claude binary and the mcp package")
class RealClaudeCodeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "run"

    def test_transcript_usage_through_tools_and_compaction(self):
        read = ("Read", {"file_path": str(self.root / "proj" / "a.txt")})
        script = [h.tools([read, read, read], h.usage(10, 20_000, 0, 300)),
                  h.text("done", h.usage(5, 900, 20_000, 40)),
                  h.text("<summary>short</summary>", h.usage(7, 0, 20_900, 50)),
                  h.text("after", h.usage(3, 9_000, 0, 20))]
        with h.Session(self.root, script) as s:
            s.ask("read it")
            self.assertEqual(cc.read_transcript_usage(str(s.transcript))["used"], used(s.stub.served[-1]))
            s.ask("/compact")
            self.assertTrue(cc.read_transcript_usage(str(s.transcript))["compacted"])
            s.ask("continue")
            self.assertEqual(cc.read_transcript_usage(str(s.transcript))["used"], used(s.stub.served[-1]))

    def test_health_check_reports_the_calling_session(self):
        first, second = h.usage(12, 61_000, 3_000, 77), h.usage(4, 100_000, 64_000, 30)
        script = [h.tools([HEALTH], first), h.tools([HEALTH], second), h.text("shown", h.usage(1, 1, 1, 1))]
        with h.Session(self.root, script) as s:
            # Another session in the same project that always looks more recent.
            folder = s.config / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(s.project))
            folder.mkdir(parents=True)
            other = folder / "other.jsonl"
            other.write_text(json.dumps({"type": "assistant", "message": {
                "id": "x", "model": h.MODEL, "usage": h.usage(199_000, 0, 0, 0)}}) + "\n")
            os.utime(other, (time.time() + 3600,) * 2)
            s.ask("check my context health", *s.mcp_args())
            for request, served in ((1, first), (2, second)):
                report = tool_report(s.stub, request)
                self.assertEqual(report["session_id"], s.session_id)
                self.assertEqual(report["live_context_tokens"], used(served))


class TranscriptForCallTest(unittest.TestCase):
    def test_waits_for_the_usage_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("CLAUDE_CONFIG_DIR")
            os.environ["CLAUDE_CONFIG_DIR"] = tmp
            try:
                folder = Path(tmp) / "projects" / cc.project_key("/work/app")
                folder.mkdir(parents=True)
                path = folder / "s1.jsonl"
                path.write_text('{"type":"call-started","id":"toolu_1"}\n')
                self.assertIsNone(cc.transcript_for_call("/work/app", "toolu_1", timeout=0))
                with path.open("a") as f:
                    f.write('{"type":"assistant","message":{"usage":{},"content":[{"id": "toolu_1"}]}}\n')
                self.assertEqual(cc.transcript_for_call("/work/app", "toolu_1", timeout=0), str(path))
                self.assertIsNone(cc.transcript_for_call("/work/app", "", timeout=0))
            finally:
                os.environ.pop("CLAUDE_CONFIG_DIR") if old is None else os.environ.__setitem__("CLAUDE_CONFIG_DIR", old)


if __name__ == "__main__":
    unittest.main()
