import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import snapshot
import watch
from meter import SessionStats, assumed_window
from transcript import find_calling_transcript, find_transcript, parse_transcript

REPO = Path(__file__).resolve().parent.parent


def row(ident, fresh=0, write=0, read=0, out=0, **extra):
    return {"type": "assistant", "isSidechain": False, **extra, "message": {
        "id": ident, "model": extra.get("model", "claude-sonnet-4-6"),
        "usage": {"input_tokens": fresh, "cache_creation_input_tokens": write,
                  "cache_read_input_tokens": read, "output_tokens": out}}}


BOUNDARY = {"type": "system", "subtype": "compact_boundary", "compactMetadata": {"preTokens": 9, "postTokens": 2500}}


def write(path, rows, tail=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows) + tail)
    return path


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    return tmp_path


def transcript(home, sid, rows):
    return write(home / "cfg" / "projects" / "-work-app" / f"{sid}.jsonl", rows)


def payload(sid="s1", live=45_000, window=1_000_000, **kw):
    return {"session_id": sid, "cwd": "/work/app", "model": {"id": "claude-sonnet-4-6"},
            "context_window": {"total_input_tokens": live, "total_output_tokens": 0,
                               "context_window_size": window}, **kw}


# transcript parsing

def test_repeated_rows_count_once_and_live_is_last_response(tmp_path):
    a, b = row("m1", 10, 20_000, 0, 300), row("m2", 5, 900, 20_000, 40)
    u = parse_transcript(write(tmp_path / "t.jsonl", [a, a, a, b]))
    assert (u.responses, u.output_tokens, u.cache_creation_input_tokens) == (2, 340, 20_900)
    assert u.live_context_tokens == 5 + 900 + 20_000 + 40


def test_partial_streaming_row_keeps_largest_count(tmp_path):
    u = parse_transcript(write(tmp_path / "t.jsonl", [row("m1", 10, out=1), row("m1", 10, out=500)]))
    assert u.output_tokens == 500 and u.live_context_tokens == 510


def test_subagent_and_synthetic_rows_are_ignored(tmp_path):
    u = parse_transcript(write(tmp_path / "t.jsonl", [
        row("m1", 100), row("sub", 90_000, isSidechain=True), row("err", 7, model="<synthetic>")]))
    assert u.live_context_tokens == 100 and u.responses == 1


def test_compaction_resets_live_until_next_response(tmp_path):
    before = parse_transcript(write(tmp_path / "t.jsonl", [row("m1", 150_000), BOUNDARY]))
    assert (before.live_context_tokens, before.live_is_estimate, before.compactions) == (2500, True, 1)
    after = parse_transcript(write(tmp_path / "t.jsonl", [row("m1", 150_000), BOUNDARY, row("m2", 9_000)]))
    assert (after.live_context_tokens, after.live_is_estimate) == (9_000, False)


def test_survives_half_written_and_odd_lines(tmp_path):
    p = write(tmp_path / "t.jsonl", [row("m1", 42), ["assistant"], {"type": "assistant", "message": "x"}],
              tail='{"type":"assistant","mess')
    assert parse_transcript(p).live_context_tokens == 42


def test_text_quoting_a_usage_row_is_not_counted(tmp_path):
    quoted = {"type": "user", "message": {"role": "user", "content": json.dumps(row("fake", 99_999))}}
    assert parse_transcript(write(tmp_path / "t.jsonl", [row("m1", 42), quoted])).live_context_tokens == 42


# session resolution

def test_newest_transcript_wins_and_session_id_overrides(home):
    old, new = transcript(home, "old", [row("a", 1)]), transcript(home, "new", [row("b", 2)])
    os.utime(old, (1, 1))
    assert find_transcript("/work/app") == new
    assert find_transcript("/work/app", "old") == old
    assert find_transcript("/elsewhere") is None


def test_bookkeeping_row_with_call_id_is_not_a_match(home):
    p = transcript(home, "s1", [{"type": "call-started", "id": "toolu_1"}])
    assert find_calling_transcript("/work/app", "toolu_1", timeout=0) is None
    landed = row("a", 5)
    landed["message"]["content"] = [{"type": "tool_use", "id": "toolu_1"}]
    write(p, [{"type": "call-started", "id": "toolu_1"}, landed])
    assert find_calling_transcript("/work/app", "toolu_1", timeout=0) == p


def test_parallel_sessions_do_not_overwrite_each_other(home):
    transcript(home, "s1", [row("a", 50_000)])
    transcript(home, "s2", [row("b", 100)])
    snapshot.save(payload("s1", window=200_000))
    snapshot.save(payload("s2", window=1_000_000))
    one, two = (snapshot.session_report("/work/app", s) for s in ("s1", "s2"))
    assert (one["live_context_tokens"], one["context_window"]) == (50_000, 200_000)
    assert (two["live_context_tokens"], two["context_window"]) == (100, 1_000_000)


def test_window_source_is_reported_honestly(home):
    transcript(home, "s1", [row("a", 300_000)])
    r = snapshot.session_report("/work/app")
    assert (r["context_window_source"], r["context_window"]) == ("assumed", 1_000_000)
    snapshot.save(payload("s1", window=500_000))
    r = snapshot.session_report("/work/app")
    assert (r["context_window_source"], r["context_window"]) == ("claude_code", 500_000)


def test_snapshot_filename_cannot_escape_state_dir(home):
    snapshot.save(payload("../../evil"))
    assert [p.parent for p in home.rglob("*evil*")] == [snapshot.state_dir()]


# scoring

def test_score_falls_as_context_fills():
    scores = []
    for live in range(0, 200_001, 10_000):
        s = SessionStats("claude-sonnet-4-6", window=200_000)
        s.update_live_context(live)
        scores.append(s.context_pressure_score)
    assert scores[0] == 100 and scores[-1] == 0 and scores == sorted(scores, reverse=True)


def test_pressure_has_no_lag_after_compaction():
    s = SessionStats("claude-sonnet-4-6", window=200_000)
    s.update_live_context(185_000)
    assert s.status == "critical"
    s.update_live_context(15_000)
    assert s.status == "fresh"


def test_small_open_model_is_never_promoted_to_large_window():
    assert assumed_window("gemma2-9b-it", 9_000) == 8_192


# user facing entry points

def run_statusline(stdin, home):
    r = subprocess.run([sys.executable, str(REPO / "statusline.py")], input=stdin, capture_output=True,
                       text=True, encoding="utf-8", env={**os.environ, "CLAUDE_CONFIG_DIR": str(home / "cfg"),
                                                         "PYTHONIOENCODING": "utf-8"})
    assert r.returncode == 0 and not r.stderr
    return r.stdout.strip()


def test_statusline_shows_live_context(home):
    assert "4% context | 45,000 of 1,000,000" in run_statusline(json.dumps(payload()), home)
    assert snapshot.load("s1")["context_window"] == 1_000_000


@pytest.mark.parametrize("stdin", ["", "not json", "{}", json.dumps(payload(live=None, window=None))])
def test_statusline_never_crashes(stdin, home):
    assert "ContextIQ" in run_statusline(stdin, home)


def test_dashboard_renders_real_report(home):
    transcript(home, "s1", [row("a", 10, 0, 45_000, 5)])
    snapshot.save(payload())
    with watch.console.capture() as cap:
        watch.console.print(watch.build_display(watch.current()))
    assert "45,015" in cap.get() and "1,000,000" in cap.get()


def test_parse_speed_on_large_transcript(tmp_path):
    noise = {"type": "user", "message": {"content": "x" * 50_000}}
    p = write(tmp_path / "t.jsonl", [r for i in range(400) for r in (row(f"m{i}", i), noise)])
    start = time.perf_counter()
    assert parse_transcript(p).responses == 400
    assert time.perf_counter() - start < 2  # 20 MB, generous for shared CI machines
