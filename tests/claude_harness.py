"""Runs the real Claude Code binary in a throwaway home against the local stub."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from tests.stub_anthropic import StubAnthropic

REPO = Path(__file__).resolve().parent.parent
CLAUDE = shutil.which("claude")
MODEL = "claude-sonnet-4-6"


def usage(fresh, write, read, out):
    return {"input_tokens": fresh, "cache_creation_input_tokens": write,
            "cache_read_input_tokens": read, "output_tokens": out}


def text(words, use):
    return {"blocks": [{"type": "text", "text": words}], "usage": use}


def tools(calls, use):
    """calls: list of (tool name, input). Several calls in one response give several rows."""
    return {"blocks": [{"type": "text", "text": "working"}] + [
        {"type": "tool_use", "id": f"toolu_{use['output_tokens']}_{i}", "name": n, "input": inp}
        for i, (n, inp) in enumerate(calls)], "usage": use}


class Session:
    def __init__(self, root: Path, script):
        self.root, self.stub = root, StubAnthropic(script)
        self.config, self.project = root / "cfg", root / "proj"
        self.project.mkdir(parents=True)
        self.config.mkdir()
        (self.project / "a.txt").write_text("alpha")
        self.session_id = None
        # Built from scratch, so no real key, login or settings can leak in.
        self.env = {"HOME": str(root), "PATH": os.environ["PATH"], "CLAUDE_CONFIG_DIR": str(self.config),
                    "ANTHROPIC_API_KEY": "sk-stub", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}

    def __enter__(self):
        self.stub.__enter__()
        self.env["ANTHROPIC_BASE_URL"] = self.stub.url
        return self

    def __exit__(self, *a):
        self.stub.__exit__(*a)

    def ask(self, prompt, *extra):
        cmd = [CLAUDE, "-p", prompt, "--output-format", "json", "--model", MODEL, *extra]
        if self.session_id:
            cmd += ["--resume", self.session_id]
        run = subprocess.run(cmd, cwd=self.project, env=self.env, capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, timeout=120)
        assert run.returncode == 0, run.stdout + run.stderr
        self.session_id = json.loads(run.stdout)["session_id"]

    def mcp_args(self):
        cfg = {"mcpServers": {"context-iq": {"command": sys.executable, "args": [str(REPO / "mcp_server.py")]}}}
        return ["--mcp-config", json.dumps(cfg), "--strict-mcp-config", "--allowedTools", "mcp__context-iq"]

    @property
    def transcript(self) -> Path:
        return next(self.config.glob(f"projects/*/{self.session_id}.jsonl"))
