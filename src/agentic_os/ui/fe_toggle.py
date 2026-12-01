"""Friction engine kill-switch toggle for the menu bar. Pure logic, no AppKit."""
from __future__ import annotations

from friction_engine.killswitch import clear, is_killed, kill

TITLE_ON = "Friction engine: on (click to stop)"
TITLE_STOPPED = "Friction engine: stopped (click to resume)"


def title(flags_dir) -> str:
    return TITLE_STOPPED if is_killed(flags_dir) else TITLE_ON


def toggle(flags_dir) -> str:
    """Flip the kill switch. Returns the new state word: "on" or "stopped"."""
    if is_killed(flags_dir):
        clear(flags_dir)
        return "on"
    kill(flags_dir, "menu-bar")
    return "stopped"
