"""
Live dashboard: follows the most recently active session, refreshed every 2 seconds.
Run in a separate terminal alongside Claude Code: python watch.py
"""
import sys
import time

if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.live import Live
from rich.columns import Columns

import snapshot

FILL = "█"
EMPTY = "░"

console = Console(highlight=False)


def _bar(filled: int, total: int, color: str) -> str:
    return f"[{color}]{FILL * filled}[/{color}]{EMPTY * (total - filled)}"


def build_display(state: dict) -> Columns:
    score, used, status = state["context_pressure_score"], state["used_percent"], state["status"]
    usage = state["usage"]

    color = {"fresh": "green", "warm": "yellow", "strained": "orange3", "critical": "red"}.get(status, "green")
    bar_width = 36

    score_bar = _bar(int(bar_width * score / 100), bar_width, color)
    pressure_bar = _bar(int(min(bar_width, bar_width * used / 100)), bar_width, "red")

    meter = Text.from_markup(
        f"[bold]Context Pressure Score[/bold]\n"
        f"{score_bar} [{color}]{score:.0f}/100 {status.upper()}[/{color}]\n\n"
        f"[bold]Window Used[/bold]\n"
        f"{pressure_bar} {used:.1f}% of {state['context_window']:,}\n"
    )
    if state["live_is_estimate"]:
        meter.append("\nJust compacted: estimate until the next response", style="dim")
    if state["context_window_source"] == "assumed":
        meter.append("\nWindow size assumed: enable the status line for the exact size", style="dim")

    meter_panel = Panel(meter, title="[bold]ContextIQ Live[/bold]", border_style=color)

    table = Table.grid(padding=(0, 2))
    table.add_column(style="dim")
    table.add_column()
    table.add_row("Model", state["model"])
    table.add_row("Live context", f"{state['live_context_tokens']:,}")
    table.add_row("Responses", str(usage["responses"]))
    table.add_row("Fresh input", f"{usage['input_tokens']:,}")
    table.add_row("Cache read", f"{usage['cache_read_input_tokens']:,}")
    table.add_row("Cache write", f"{usage['cache_creation_input_tokens']:,}")
    table.add_row("Output", f"{usage['output_tokens']:,}")
    table.add_row("Compactions", str(state["compactions"]))
    stats_panel = Panel(table, title="Session Stats", border_style="blue")

    return Columns([meter_panel, stats_panel], equal=True)


def current() -> dict | None:
    snap = snapshot.newest()
    return snapshot.session_report(snap["project_dir"], snap["session_id"]) if snap else snapshot.session_report()


def main():
    console.print("[dim]Watching the active session... Ctrl+C to quit[/dim]\n")
    with Live(console=console, refresh_per_second=2, screen=False) as live:
        while True:
            state = current()
            live.update(build_display(state) if state else
                        Panel("[dim]Waiting for the first response...[/dim]", title="ContextIQ Live", border_style="dim"))
            time.sleep(2)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        console.print("\n[dim]Stopped.[/dim]")
