"""Claude Code status line. Standard library only, since it runs after every message."""
import json
import sys

import snapshot
from meter import SessionStats

ICONS = {"fresh": ("\U0001F7E2", "OK"), "warm": ("\U0001F7E1", "WARN"),
         "strained": ("\U0001F7E0", "HIGH"), "critical": ("\U0001F534", "CRIT")}


def render(snap: dict) -> tuple[str, str]:
    live, window = snap["live_context_tokens"], snap["context_window"]
    if not window or not live:
        return "\U0001F9E0 ContextIQ ready", "ContextIQ ready"
    stats = SessionStats(model=snap["model"] or "unknown", window=window)
    stats.update_live_context(live)
    text = f"{100 * live / window:.0f}% context | {live:,} of {window:,} | score {stats.context_pressure_score:.0f}"
    icon, plain = ICONS[stats.status]
    return f"{icon} {text}", f"{plain} {text}"


def main() -> None:
    try:
        fancy, plain = render(snapshot.save(json.load(sys.stdin)))
    except Exception:  # a status line must never break the session
        fancy = plain = "ContextIQ: no data"
    try:
        print(fancy)
    except UnicodeEncodeError:
        print(plain)


if __name__ == "__main__":
    main()
