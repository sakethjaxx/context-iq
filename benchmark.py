"""Grade token tracking methods against known ground truth. Cost: $0, no network.

The real Claude Code binary runs a scripted session against a local stub model,
so the exact usage of every response is known. Writes benchmark_results.json.
"""
import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO / "tests"))

import claude_harness as h  # noqa: E402
from meter import RESPONSE_RESERVE  # noqa: E402
from transcript import USAGE_FIELDS, parse_transcript  # noqa: E402

WINDOW = 200_000


def build_session(root: Path):
    """12 responses, 0 to 4 parallel tool calls each, one compaction near the limit."""
    read = ("Read", {"file_path": str(root / "proj" / "a.txt")})
    script, cached = [], 0
    for i, calls in enumerate([1, 4, 2, 3, 1, 4, 2, 0]):
        added = 22_000 + 500 * i
        use = h.usage(5 + i, added, cached, 200 + i)
        cached += added
        script.append(h.tools([read] * calls, use) if calls else h.text("done", use))
    script.append(h.text("<summary>short</summary>", h.usage(9, 0, cached, 60)))
    for i, calls in enumerate([3, 2, 1, 0]):
        use = h.usage(5, 9_000, 9_000 * i, 300 + i)
        script.append(h.tools([read] * calls, use) if calls else h.text("done", use))
    return script


def accuracy():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "run"
        with h.Session(root, build_session(root)) as s:
            s.ask("part one")
            s.ask("/compact")
            s.ask("part two")
            served = list(s.stub.served)
            lines = s.transcript.read_text().splitlines()

            # The compaction request itself is billed but never written as an assistant row.
            rows = [json.loads(x) for x in lines]
            ids = list(dict.fromkeys(r["message"]["id"] for r in rows if r["type"] == "assistant"))
            truth = {i: served[int(i.rsplit("_", 1)[1]) - 1] for i in ids}

            # Live context after every response: replay growing prefixes of the transcript.
            live_truth, live_new, prefix = [], [], Path(tmp) / "prefix.jsonl"
            for ident in ids:
                last = max(n for n, r in enumerate(rows)
                           if r["type"] == "assistant" and r["message"]["id"] == ident)
                prefix.write_text("\n".join(lines[:last + 1]))
                live_new.append(parse_transcript(prefix).live_context_tokens)
                live_truth.append(sum(truth[ident].values()))

            final = parse_transcript(s.transcript)
            new_total = sum(getattr(final, f) for f in USAGE_FIELDS)
            row_total = sum(r["message"]["usage"][f] for r in rows if r["type"] == "assistant"
                            for f in USAGE_FIELDS)
            row_count = sum(r["type"] == "assistant" for r in rows)

    # Previous version's smoothing, granted PERFECT self reported inputs.
    ema, old = 0.0, []
    for t in live_truth:
        ema = float(t) if not ema else 0.5 * t + 0.5 * ema
        old.append(ema)
    usable, true_total = WINDOW - RESPONSE_RESERVE, sum(live_truth)
    points = [round(100 * (o - t) / usable, 1) for o, t in zip(old, live_truth)]
    return {
        "responses": len(ids), "transcript_rows": row_count, "true_total_tokens": true_total,
        "total_error_percent": {"sum_every_row": round(100 * (row_total / true_total - 1), 1),
                                "this_version": round(100 * (new_total / true_total - 1), 1)},
        "live_context_max_error_tokens": max(abs(a - b) for a, b in zip(live_new, live_truth)),
        "previous_smoothing_error_points": {"most_under": min(points), "most_over": max(points)},
    }


def latency():
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        noise = json.dumps({"type": "user", "message": {"content": "x" * 20_000}}) + "\n"
        for mb in (1, 10, 100):
            path = Path(tmp) / f"{mb}.jsonl"
            with open(path, "w") as f:
                for i in range(mb * 50):
                    f.write(json.dumps({"type": "assistant", "message": {
                        "id": f"m{i}", "model": h.MODEL, "usage": h.usage(1, 2, 3, 4)}}) + "\n" + noise)
            runs = []
            for _ in range(7):
                t = time.perf_counter()
                parse_transcript(path)
                runs.append(1000 * (time.perf_counter() - t))
            out[f"parse_{mb}_mb_ms"] = round(statistics.median(runs), 1)
        payload = json.dumps({"session_id": "b", "cwd": tmp, "model": {"id": h.MODEL}, "context_window": {
            "total_input_tokens": 9, "total_output_tokens": 1, "context_window_size": WINDOW}})
        runs = []
        for _ in range(15):
            t = time.perf_counter()
            subprocess.run([sys.executable, str(REPO / "statusline.py")], input=payload, text=True,
                           capture_output=True, env={"CLAUDE_CONFIG_DIR": tmp, "PYTHONIOENCODING": "utf-8"})
            runs.append(1000 * (time.perf_counter() - t))
        out["statusline_process_ms"] = round(statistics.median(runs), 1)
    return out


if __name__ == "__main__":
    if not h.CLAUDE:
        sys.exit("Needs the Claude Code binary: npm install -g @anthropic-ai/claude-code")
    version = subprocess.run([h.CLAUDE, "--version"], capture_output=True, text=True).stdout.strip()
    result = {"claude_code": version, "accuracy": accuracy(), "latency": latency()}
    (REPO / "benchmark_results.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
