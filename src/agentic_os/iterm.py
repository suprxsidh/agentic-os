"""iTerm2 terminal control — ported from ~/Kai 2.0's tools.py::operate_terminal.

Two capabilities: open a new iTerm window at a directory, and run a shell
command in a new iTerm window. `run_command` executes model-influenced text
in a real shell, so it is registered as a confirm-gated action in actions.py
— never call it directly from an LLM tool-call path without the user
confirming the exact command string first.

Dropped from the Kai 2.0 original: the "Smart Path Memory" semantic alias
resolution (`_resolve_path_alias`) queried a local vector-memory DB that
doesn't exist in this project — agentic-os's hard constraint is no vector
DB. `open_dir` here only expands `~` and resolves relative paths against
the cwd; it does not guess semantic aliases like "the vyoma project".
"""
from __future__ import annotations

import os
import subprocess

from .applescript import applescript_string

_SUBPROCESS_TIMEOUT = 5.0


def _resolve_target(target: str) -> str:
    return os.path.expanduser(target)


def open_dir(target: str) -> str:
    """Open a new iTerm window, cd'd into *target* (~ expanded)."""
    resolved = _resolve_target(target)
    script = (
        'tell application "iTerm"\n'
        "    set newWindow to (create window with default profile)\n"
        "    tell current session of newWindow\n"
        f"        write text \"cd \" & quoted form of {applescript_string(resolved)} & \" && clear\"\n"
        "    end tell\n"
        "end tell"
    )
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=_SUBPROCESS_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return f"Timed out opening iTerm at '{resolved}'."
    except OSError:
        return "Could not run osascript."

    if result.returncode != 0:
        return f"AppleScript error opening iTerm: {result.stderr.strip()}"
    return f"Opened iTerm at {resolved}."


def run_command(command: str) -> str:
    """Open a new iTerm window and run *command* in it.

    Confirm-gated at the actions.py registry level — this function itself
    performs no risk checks, it trusts the caller already got user
    confirmation for this exact string.
    """
    script = (
        'tell application "iTerm"\n'
        "    set newWindow to (create window with default profile)\n"
        "    tell current session of newWindow\n"
        f"        write text {applescript_string(command)}\n"
        "    end tell\n"
        "end tell"
    )
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=_SUBPROCESS_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return "Timed out running command in iTerm."
    except OSError:
        return "Could not run osascript."

    if result.returncode != 0:
        return f"AppleScript error running command in iTerm: {result.stderr.strip()}"
    return f"Ran '{command}' in a new iTerm window."
