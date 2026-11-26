"""Small JSON files for Kai hands: the one open question and learned aliases. Writes are atomic."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import private_io
from .config import brain_root

PENDING_TTL_S = 120


class HandsError(Exception):
    pass


class ArgError(HandsError):
    """A step's arguments are bad (missing, wrong type, unknown value). One retry with the error text may fix it."""

    def __init__(self, message: str, step: dict | None = None):
        super().__init__(message)
        self.step = step


def _kai_file(env_name: str, default: str) -> Path:
    return Path(os.environ.get(env_name) or brain_root() / "kai" / default).expanduser()


def _read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _write_json(path: Path, data) -> None:
    """Write to a temp file in the same folder, then rename over the target."""
    private_io.write_private(path, json.dumps(data, indent=1))


def set_pending(question: str, now: float | None = None, payload: dict | None = None,
                waiting_tool: str | None = None, options: list[str] | None = None) -> None:
    """Save the open question. waiting_tool is the tool that asked; options are the choices it offers (set by the tool)."""
    _expire_to_inbox(_read_json(_kai_file("HANDS_PENDING_FILE", "hands_pending.json")), now)
    data = {"question": question, "asked_at": now if now is not None else time.time()}
    if payload is not None:
        data["payload"] = payload
    if waiting_tool:
        data["waiting_tool"] = waiting_tool
    if options:
        data["options"] = [str(o) for o in options][:8]
    _write_json(_kai_file("HANDS_PENDING_FILE", "hands_pending.json"), data)


def attach_to_pending(key: str, value, now: float | None = None) -> bool:
    """Add one key to the open question's payload (the question and its age stay). False when no fresh
    question is open, so the caller can say the value was not kept."""
    path = _kai_file("HANDS_PENDING_FILE", "hands_pending.json")
    data = _read_json(path)
    if not _fresh(data, now):
        return False
    payload = data.get("payload") if isinstance(data.get("payload"), dict) else {}
    data["payload"] = {**payload, key: value}
    _write_json(path, data)
    return True


def _ttl(data) -> float:
    """Seconds a pending question lives: 120, or the payload's own `ttl` (a build question: up to 1 hour)."""
    pay = data.get("payload") if isinstance(data, dict) else None
    try:
        t = float(pay.get("ttl")) if isinstance(pay, dict) and "ttl" in pay else PENDING_TTL_S
    except (TypeError, ValueError):
        return PENDING_TTL_S
    return min(max(t, PENDING_TTL_S), 3600.0)


def _fresh(data, now: float | None):
    """Return (question, asked_at) of a pending dict if under its TTL (120 s unless the payload says more), else None."""
    if not isinstance(data, dict) or not isinstance(data.get("question"), str):
        return None
    now = now if now is not None else time.time()
    try:
        asked = float(data.get("asked_at", 0))
    except (TypeError, ValueError):
        return None
    return (data["question"], asked) if 0 <= now - asked <= _ttl(data) else None


INBOX_PROJECT = "kai-hands"


def _expire_to_inbox(data, now: float | None) -> str | None:
    """If `data` is a pending question past its TTL, queue the question text in the Kai inbox.
    Returns the inbox id, or None (not expired, no question, or the inbox refused). Never raises:
    a failed inbox write must not break a hands turn."""
    if not isinstance(data, dict) or not isinstance(data.get("question"), str) or not data["question"].strip():
        return None
    now = now if now is not None else time.time()
    try:
        age = now - float(data.get("asked_at", 0))
    except (TypeError, ValueError):
        return None
    if age <= _ttl(data):
        return None
    try:
        from . import inbox
        return inbox.add(brain_root(), INBOX_PROJECT, "doubt", data["question"], size="big", run="hands-expired")
    except Exception:
        return None


def expire_pending(now: float | None = None) -> str | None:
    """Move an unanswered, expired question to the inbox and clear the file. Returns the inbox id.
    A file whose question was already taken (payload only) or is still fresh is left alone."""
    path = _kai_file("HANDS_PENDING_FILE", "hands_pending.json")
    iid = _expire_to_inbox(_read_json(path), now)
    if iid:
        path.unlink(missing_ok=True)
    return iid


def take_pending_full(now: float | None = None) -> tuple[str, float] | None:
    """Return (question, asked_at) if under 120 s old. One question at a time.

    The file is cleared, except a saved payload stays so a later take_pending_payload finds it.
    An expired question is moved to the inbox instead of being dropped.
    """
    path = _kai_file("HANDS_PENDING_FILE", "hands_pending.json")
    data = _read_json(path)
    got = _fresh(data, now)
    if not got:
        _expire_to_inbox(data, now)
    if got and isinstance(data.get("payload"), dict):
        _write_json(path, {"asked_at": got[1], "payload": data["payload"],
                           **{k: data[k] for k in ("waiting_tool", "options") if k in data}})
    else:
        path.unlink(missing_ok=True)
    return got


def take_pending_payload(now: float | None = None) -> dict | None:
    """Return the saved payload if under 120 s old. Always clears the file."""
    path = _kai_file("HANDS_PENDING_FILE", "hands_pending.json")
    data = _read_json(path)
    path.unlink(missing_ok=True)
    if not isinstance(data, dict) or not isinstance(data.get("payload"), dict):
        return None
    now = now if now is not None else time.time()
    try:
        asked = float(data.get("asked_at", 0))
    except (TypeError, ValueError):
        return None
    return data["payload"] if 0 <= now - asked <= _ttl(data) else None


def peek_sendable_question(now: float | None = None) -> str | None:
    """The open question when it holds a ready WhatsApp message (number, text, name). Clears nothing."""
    data = _read_json(_kai_file("HANDS_PENDING_FILE", "hands_pending.json"))
    got = _fresh(data, now)
    payload = data.get("payload") if isinstance(data, dict) else None
    ok = isinstance(payload, dict) and (all(payload.get(k) for k in ("number", "text", "name"))
                                        or isinstance(payload.get("claude"), dict))
    return got[0] if got and ok else None


def peek_payload(now: float | None = None) -> dict | None:
    """The saved payload when it is under 120 s old. Clears nothing."""
    data = _read_json(_kai_file("HANDS_PENDING_FILE", "hands_pending.json"))
    payload = data.get("payload") if isinstance(data, dict) else None
    if not isinstance(payload, dict):
        return None
    now = now if now is not None else time.time()
    try:
        return payload if 0 <= now - float(data.get("asked_at", 0)) <= PENDING_TTL_S else None
    except (TypeError, ValueError):
        return None


def peek_pending_meta(now: float | None = None) -> dict:
    """{waiting_tool, options} of the open question when fresh, else {}. Clears nothing."""
    data = _read_json(_kai_file("HANDS_PENDING_FILE", "hands_pending.json"))
    if not isinstance(data, dict):
        return {}
    now = now if now is not None else time.time()
    try:
        if not 0 <= now - float(data.get("asked_at", 0)) <= PENDING_TTL_S:
            return {}
    except (TypeError, ValueError):
        return {}
    out = {}
    if isinstance(data.get("waiting_tool"), str):
        out["waiting_tool"] = data["waiting_tool"]
    if isinstance(data.get("options"), list):
        out["options"] = [o for o in data["options"] if isinstance(o, str)]
    return out


def take_pending(now: float | None = None) -> str | None:
    got = take_pending_full(now)
    return got[0] if got else None


def load_aliases() -> dict:
    data = _read_json(_kai_file("HANDS_ALIAS_FILE", "hands_aliases.json"))
    return data if isinstance(data, dict) else {}


def get_alias(name: str) -> str | None:
    return load_aliases().get(name.strip().lower())


def set_alias(name: str, value: str) -> None:
    aliases = load_aliases()
    aliases[name.strip().lower()] = value
    _write_json(_kai_file("HANDS_ALIAS_FILE", "hands_aliases.json"), aliases)
