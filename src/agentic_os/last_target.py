"""What the last command acted on (app, tab, song, volume level), for "the other one" and "a bit more".

Hands records the last successful step after it runs. One small file in the state dir holds it.
Hands reads it for the prompt Data. One older than MAX_AGE_S counts as unknown. WhatsApp tools are never kept.
Env HANDS_LAST_TARGET (JSON) overrides, for the eval.
"""
from __future__ import annotations

import json
import os
import time

from .config import state_dir

MAX_AGE_S = 300.0
_SKIP = ("none", "confirm", "remember_name", "ask")


def _path():
    return state_dir() / "last_target.json"


def record(tool: str, args: dict, result: str) -> None:
    """Keep the step as the last target. Never raises."""
    if tool in _SKIP or tool.startswith("whatsapp"):
        return
    try:
        row = {"ts": time.time(), "tool": tool, "args": json.dumps(args, ensure_ascii=False)[:120],
               "result": " ".join(str(result).split())[:120]}
        tmp = _path().with_suffix(".tmp")
        tmp.write_text(json.dumps(row, ensure_ascii=False))
        os.replace(tmp, _path())
    except Exception:
        pass


def for_prompt(now: float | None = None) -> dict | str:
    """Value for `last_target` in the prompt Data: the last step when fresh, else the word "unknown"."""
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
    return {k: v for k, v in row.items() if k != "ts"}
