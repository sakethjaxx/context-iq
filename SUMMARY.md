# Summary: ground truth token tracking for context-iq

**Before:** crashed on a fresh install, zero tests, token counts guessed by the model.
**After:** starts cleanly, 25 tests pass, token counts match known truth exactly.

## Results

Graded against known usage, real Claude Code 2.1.353 driven by a local stub model. One scripted session: 12 responses, 35 transcript rows, one compaction.

| Measure | Result |
|---|---|
| Total token error, adding up every row | +184.0% |
| Total token error, this version | 0.0% |
| Live context error, this version | 0 tokens at all 12 steps |
| Old smoothing formula, even with perfect inputs | from 12.7 points too low to 39.8 points too high |
| Parse time (median of 7) | 11.9 ms for 10 MB, 102.2 ms for 100 MB |
| Status line run time (median of 15) | 50.0 ms |
| Cost | $0 |

Not measured: how wrong the old self reported counts were in practice, since that needs a live model.

## Bugs fixed

1. The server crashed on import with MCP (Model Context Protocol) library 2.x.
2. The model was asked to report token counts it cannot see, adding a tool call after every response.
3. Smoothing under reported pressure while context grew, and still said "critical" after a compaction.
4. All sessions shared one state file, so parallel sessions overwrote each other.
5. The README named a tool that did not exist (`get_intelligence_score`).

The end to end tests also caught two bugs in my own first draft: Claude Code writes usage to disk about 84 ms after it starts a tool call, and an earlier bookkeeping row carries the same call id. Both have regression tests.

## Files changed

* **New:** `transcript.py`, `snapshot.py`, `benchmark.py`, `benchmark_results.json`, `pytest.ini`, `.github/workflows/ci.yml`, `DECISIONS.md`, `SUMMARY.md`, `tests/conftest.py`, `tests/stub_anthropic.py`, `tests/claude_harness.py`, `tests/test_unit.py`, `tests/test_e2e.py`
* **Rewritten:** `mcp_server.py`, `statusline.py`, `README.md`, `CLAUDE.md`
* **Edited:** `meter.py`, `watch.py`, `setup.py`, `display.py`, `demo.py`, `requirements.txt`, `.gitignore`
* **Removed (separate commit):** the stale nested `context-iq/` copy

## Commands run

```bash
pip install -r requirements.txt pytest
python -m pytest -q      # 25 passed on Python 3.13 and on 3.10
python benchmark.py      # writes benchmark_results.json
python setup.py          # checked in a throwaway home folder
```

The continuous integration workflow is new and has not run on GitHub yet.

## Highest value next upgrade

Test whether the score predicts anything. Measure recall accuracy of a free local model at 10% to 95% context fill, then fit the curve to that data. This turns an arbitrary heuristic into a small research result.
