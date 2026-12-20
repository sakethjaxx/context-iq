# ContextIQ

When the user asks about context or session health, call `get_context_pressure_score` and show the result.
Never estimate or self report token counts: they are read from the session transcript.

Tests: `python -m pytest`. Benchmark: `python benchmark.py`.
