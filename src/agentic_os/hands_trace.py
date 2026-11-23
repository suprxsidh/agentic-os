"""One complete log row per spoken command (schema 2): what was heard, which tools ran with which
arguments, what each returned, how long each took, how it ended. Local file only. Never raises.

WhatsApp text, names and numbers are redacted: tool names and a text length stay.
Rows have kind "result". Older rows (no kind) only hold the model decision.
"""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path

from .config import brain_root

SCHEMA = 2
REDACTED = "[whatsapp redacted]"
_WA_TOOLS = ("whatsapp_send", "confirm", "remember_name")
_MSG_WORDS = re.compile(r"\b(message|text|tell|send|whatsapp|say)\b", re.I)  # privacy only, never routing
_state: dict = {}


def _version() -> str:
    try:
        from . import code_version

        return code_version.recorded()  # no git in this short-lived process
    except Exception:
        return "unknown"


def _path() -> Path:
    return Path(os.environ.get("HANDS_LOG") or Path(brain_root()) / "kai" / "hands_log.jsonl").expanduser()


def name_id(name: str) -> str:
    """A short stable id for a contact name, so logs can count repeats without holding the name."""
    import hashlib

    return hashlib.sha256(name.strip().lower().encode()).hexdigest()[:8]


def start(text: str, source: str | None = None) -> None:
    _state.clear()
    _state.update({"cmd": uuid.uuid4().hex[:8], "t0": time.monotonic(), "ts": round(time.time(), 1),
                   "text": text, "source": source or os.environ.get("HANDS_SOURCE", "voice"),
                   "steps": [], "notes": {}})


def note(**kv) -> None:
    if _state:
        _state["notes"].update(kv)


def mark_private() -> None:
    """The row must not keep his text (a WhatsApp tool was tried, even if the reply failed parsing)."""
    if _state:
        _state["wa"] = True


def step(tool: str, args: dict, result: str | None, ok: bool, ms: int, error: str | None = None,
         status: str | None = None) -> None:
    """status: done, partial (ran, but not all the way), unverified (ran, nothing checks it), failed."""
    if not _state:
        return
    wa = tool in _WA_TOOLS
    if wa:
        n = len(str(args["text"])) if "text" in args else None
        args = {"answer": args["answer"]} if "answer" in args else {}
        if n is not None:
            args["text_len"] = n  # the message itself, its recipient and number are never logged
        result, error = (REDACTED if result else result), (REDACTED if error else error)
        _state["wa"] = True
    _state["steps"].append({"tool": tool, "args": args, "ok": ok, "ms": ms,
                            "result": (result or "")[:300], **({"error": error[:300]} if error else {}),
                            **({"status": status} if status else {})})


def _text_for_log() -> str:
    text = _state["text"]
    if _state.get("wa"):
        return REDACTED
    if not _state["steps"] and _state["notes"].get("outcome") in ("model_failed", "could_not_decide"):
        return REDACTED  # failed before we knew what it was: it may be a message, so keep nothing
    return text


def finish(rc: int) -> None:
    """Write the row. Call once per command, after the work."""
    if not _state:
        return
    try:
        notes = _state["notes"]
        row = {"kind": "result", "schema": SCHEMA, "cmd": _state["cmd"], "ts": _state["ts"],
               "source": _state["source"], "version": _version(), "text": _text_for_log(), "rc": rc,
               "total_ms": int((time.monotonic() - _state["t0"]) * 1000), "steps": _state["steps"], **notes}
        path = _path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(json.dumps(row) + "\n")
    except Exception:
        pass
    finally:
        _state.clear()
