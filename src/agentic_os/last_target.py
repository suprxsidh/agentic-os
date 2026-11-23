"""What the last command acted on (app, tab, song, volume level), for "the other one" and "a bit more".

Hands records the steps of the last command (at most MAX_STEPS) after each step runs, so a chain such as
"pause and open Notes" still holds the media step. One small file in the state dir holds it.
Hands reads it for the prompt Data. One older than MAX_AGE_S counts as unknown. WhatsApp tools are never kept.
Env HANDS_LAST_TARGET (JSON) overrides, for the eval.
"""
from __future__ import annotations

import json
import os
import time

from .config import state_dir, write_state

MAX_AGE_S = 300.0
MAX_STEPS = 5
_SKIP = ("none", "confirm", "remember_name", "ask")


def _path():
    return state_dir() / "last_target.json"


def _step_row(tool: str, args: dict, result: str) -> dict:
    return {"tool": tool, "args": json.dumps(args, ensure_ascii=False)[:120],
            "result": " ".join(str(result).split())[:120]}


def record_command(steps) -> None:
    """Keep the steps run so far by this command, [(tool, args, result)], last MAX_STEPS. Never raises."""
    try:
        rows = [_step_row(t, a, r) for t, a, r in steps if not (t in _SKIP or t.startswith("whatsapp"))]
        if rows:
            write_state(_path(), json.dumps({"ts": time.time(), "steps": rows[-MAX_STEPS:]}, ensure_ascii=False))
    except Exception:
        pass


def record(tool: str, args: dict, result: str) -> None:
    """Keep one step as the last target. Never raises."""
    record_command([(tool, args, result)])


def for_prompt(now: float | None = None) -> dict | str:
    """Value for `last_target` in the prompt Data when fresh, else the word "unknown".
    One step gives {tool, args, result}; a command with several steps gives a list of those, in order."""
    override = os.environ.get("HANDS_LAST_TARGET")
    if override:
        try:
            return json.loads(override) or "unknown"
        except ValueError:
            return "unknown"
    try:
        row = json.loads(_path().read_text())
        age = (now if now is not None else time.time()) - float(row["ts"])
    except (OSError, ValueError, KeyError, TypeError):
        return "unknown"
    if not 0 <= age <= MAX_AGE_S:
        return "unknown"
    steps = row.get("steps")
    if isinstance(steps, list) and steps:
        return steps[0] if len(steps) == 1 else steps
    if "steps" in row:
        return "unknown"
    return {k: v for k, v in row.items() if k != "ts"}  # a row written before steps existed
