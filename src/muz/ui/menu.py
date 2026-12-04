"""The interactive menu a bare `muz` opens.

A terminal, not a full-screen app: one panel, one number, back here after every
action. Every entry is the same code the command line flag runs, in dry-run
mode first, so nothing is written before it has been shown.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from rich.panel import Panel
from rich.table import Table

from muz import stats as statmod
from muz.ui.console import ask, console, esc


@dataclass
class Entry:
    key: str
    label: str
    hint: str
    run: Callable[[], int]


def header(s: statmod.Stats, library: str) -> Panel:
    parts = [
        f"[accent]{s.tracks:,}[/] tracks   [accent]{s.albums:,}[/] albums   "
        f"[accent]{s.artists:,}[/] artists   {statmod.human_size(s.size)}",
        f"[dim]{esc(library)}[/]",
    ]
    if s.issues:
        parts.append("[warn]" + ", ".join(f"{v:,} {statmod.ISSUES[k].lower()}" for k, v in s.issues.items()) + "[/]")
    return Panel("\n".join(parts), title="[title]muz[/]", border_style="cyan", expand=False)


def menu_table(entries: list[Entry]) -> Table:
    table = Table(show_header=False, box=None, padding=(0, 2), expand=False)
    table.add_column(style="accent", no_wrap=True, justify="right")
    table.add_column(style="bold")
    table.add_column(style="dim", ratio=1)
    for entry in entries:
        table.add_row(entry.key, entry.label, entry.hint)
    return table


def run(entries: list[Entry], render_header: Callable[[], Panel]) -> int:
    """Loop until the user quits; returns the last action's exit code."""
    console.print(render_header())
    console.print(menu_table(entries))
    console.print("[dim]Type the number and press Enter, q quits.[/]")
    by_key = {e.key: e for e in entries}
    while True:
        choice = ask("[accent]›[/] ")
        if choice is None:  # Ctrl+C / Ctrl+D
            console.print()
            return 0
        picked = choice.strip().lower()
        if picked in ("q", "quit", "exit"):
            return 0
        if not picked:
            continue
        entry = by_key.get(picked)
        if not entry:
            console.print(f"[warn]No entry {esc(picked)}.[/]")
            continue
        console.print()
        try:
            entry.run()
        except (ValueError, RuntimeError) as exc:
            console.print(f"[err]{esc(str(exc))}[/]")
        console.print()
        if ask("[dim]Press Enter to go back to the menu.[/]") is None:
            console.print()
            return 0
        console.clear()
        console.print(render_header())
        console.print(menu_table(entries))
