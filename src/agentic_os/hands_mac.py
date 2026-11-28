"""Kai hands v3: Mac controls, timers, reminders and Shortcuts.

Every outside command goes through RUNNER (tests replace it). Every model-supplied name is checked
against an allowlist before any command runs. Handlers write no log row.
"""
from __future__ import annotations

import math
import re
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

from .brain import BrainStore
from .config import brain_root
from . import nudge_plan, nudges
from .hands_store import ArgError, HandsError
from .task_model import Task


def _default_run(argv: list[str], timeout: float = 10) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL)


RUNNER = _default_run  # tests replace these two
NOW = datetime.now

ACTIONS = ("volume", "mute", "unmute", "dark_mode", "brightness", "sleep_display", "wifi", "screenshot")
_DARK = {"on": "true", "off": "false", "toggle": "not dark mode"}
_KEYS = {"up": 144, "down": 145}
_NOTIFIER = ["terminal-notifier", "-title", "Kai", "-message"]
_DAY_S = 86400


def _run(argv: list[str], timeout: float = 10) -> subprocess.CompletedProcess:
    try:
        r = RUNNER(argv, timeout)
    except subprocess.TimeoutExpired:
        raise HandsError(f"{argv[0]} timed out") from None
    except OSError as exc:
        raise HandsError(f"could not run {argv[0]}: {exc.strerror or exc}") from None
    if r.returncode != 0:
        text = (r.stderr or r.stdout or "").strip()
        raise HandsError(f"{argv[0]} failed: {text.splitlines()[0] if text else f'exit code {r.returncode}'}")
    return r


def _int_in(tool: str, key: str, value, low: int, high: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise ArgError(f"{tool}: {key} must be a whole number from {low} to {high}")
    return value


def _clean_text(tool: str, value) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        raise ArgError(f"{tool}: text is empty")
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise ArgError(f"{tool}: text has control characters")
    return text


# ---- mac_control ----
def _osa(script: str) -> None:
    _run(["osascript", "-e", script])


def _osa_out(script: str) -> str:
    return _run(["osascript", "-e", script]).stdout or ""


def _before_after(out: str, names: dict[str, str]) -> tuple[str, str] | None:
    """Parse "old,new" from a state script. names maps the raw word to a plain one. None when unreadable."""
    parts = [p.strip() for p in out.split(",")]
    if len(parts) != 2 or not all(p.isascii() and p.isalnum() for p in parts):
        return None
    return names.get(parts[0].lower(), parts[0]), names.get(parts[1].lower(), parts[1])


def _with_states(label: str, got: tuple[str, str] | None) -> str:
    """One result format for every state tool: "<what happened> (<before> to <after>)"."""
    return f"{label} ({got[0]} to {got[1]})" if got else f"{label} (before value not readable)"


VOLUME_NOTCH = 10  # points of volume per step
VOLUME_MAX_STEPS = 10


def parse_relative(tool: str, what: str, value, max_steps: int, steps=None) -> tuple[str, int] | None:
    """value is "up" or "down"; the model gives the count in the separate steps field (1..max_steps,
    default 1). None when value is not up or down."""
    if value not in ("up", "down"):
        return None
    count = 1 if steps is None else steps
    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= max_steps:
        raise ArgError(f"{tool}: {what} steps must be 1 to {max_steps}")
    return value, count


def _volume(value: str, steps=None) -> str:
    rel = parse_relative("mac_control", "volume", value, VOLUME_MAX_STEPS, steps)
    if rel:  # "louder", "up twice": direction plus steps, each step one notch. Never a jump to 0 or 100.
        direction, steps = rel
        delta = VOLUME_NOTCH * steps * (1 if direction == "up" else -1)
        out = _run(["osascript", "-e",
                    "set old to output volume of (get volume settings)\n"
                    f"set v to old + ({delta})\n"
                    "if v > 100 then set v to 100\nif v < 0 then set v to 0\n"
                    "set volume output volume v\nreturn (old as text) & \",\" & (v as text)"]).stdout or ""
        text = f"volume {direction} {steps}"
        m = re.fullmatch(r"\s*([0-9]+),([0-9]+)\s*", out)
        if m:
            old, new = int(m.group(1)), int(m.group(2))
            text += f" ({old} to {new})"
            if new != old + delta:
                text += f", stopped at {new}: the limit is {'100' if new == 100 else '0'}"
        return text
    if not re.fullmatch(r"[0-9]{1,3}", value) or int(value) > 100:
        raise ArgError("mac_control: volume needs a number from 0 to 100, or up or down then 1 to "
                       f"{VOLUME_MAX_STEPS} steps")
    out = _osa_out("set old to output volume of (get volume settings)\n"
                   f"set volume output volume {int(value)}\nreturn (old as text) & \",\" & {int(value)}")
    return _with_states(f"volume {int(value)}", _before_after(out, {}))


def _dark_mode(value: str) -> str:
    if value not in _DARK:
        raise ArgError("mac_control: dark_mode needs on, off or toggle")
    out = _osa_out('tell application "System Events" to tell appearance preferences\n'
                   f"set old to dark mode\nset dark mode to {_DARK[value]}\n"
                   'return (old as text) & "," & (dark mode as text)\nend tell')
    return _with_states(f"dark mode {value}", _before_after(out, _ON_OFF))


def _brightness(value: str, steps=None) -> str:
    rel = parse_relative("mac_control", "brightness", value, 8, steps)
    if not rel:
        raise ArgError("mac_control: brightness needs up or down, then 1 to 8 steps")
    direction, steps = rel
    _osa(f'tell application "System Events"\nrepeat {steps} times\nkey code {_KEYS[direction]}\n'
         "end repeat\nend tell")
    undo = "down" if direction == "up" else "up"
    return f"brightness {direction} {steps} (level not readable; undo is {undo} {steps})"


def _wifi(value: str) -> str:
    if value not in ("on", "off"):
        raise ArgError("mac_control: wifi needs on or off")
    _run(["networksetup", "-setairportpower", "en0", value])
    return f"wifi {value}"


def _screenshot(_value: str) -> str:
    _run(["screencapture", "-x", f"{Path.home()}/Desktop/kai-screenshot-{NOW():%Y%m%d-%H%M%S}.png"])
    return "screenshot saved to Desktop"


_ON_OFF = {"true": "on", "false": "off"}
_MUTE_WORDS = {"true": "muted", "false": "unmuted"}


def _mute(state: str, label: str):
    def go(_value: str) -> str:
        out = _osa_out("set old to output muted of (get volume settings)\n"
                       f"set volume output muted {state}\n"
                       'return (old as text) & "," & (output muted of (get volume settings) as text)')
        return _with_states(label, _before_after(out, _MUTE_WORDS))
    return go


def _sleep_display(_value: str) -> str:
    _run(["pmset", "displaysleepnow"])
    return "display asleep"


_HANDLERS = {
    "volume": _volume,
    "mute": _mute("true", "muted"),
    "unmute": _mute("false", "unmuted"),
    "dark_mode": _dark_mode,
    "brightness": _brightness,
    "sleep_display": _sleep_display,
    "wifi": _wifi,
    "screenshot": _screenshot,
}


def mac_control(args: dict) -> str:
    action = args.get("action")
    if action not in ACTIONS:
        raise ArgError("mac_control: action is not allowed")
    value = args.get("value")
    value = value if isinstance(value, str) else ""
    if action in ("volume", "brightness"):
        return _HANDLERS[action](value, args.get("steps"))
    return _HANDLERS[action](value)


# ---- timer and reminder ----
def _notify_in(message: str, delay: str) -> None:
    _run([*_NOTIFIER, message, "-in", delay])


def timer(args: dict) -> str:
    """minutes and/or seconds, added together. Whole minutes keep the "<n>m" argument; anything else
    is sent in seconds. Nothing is rounded."""
    mins, secs = args.get("minutes"), args.get("seconds")
    if mins is None and secs is None:
        raise ArgError("timer: give minutes (1 to 600), seconds (1 to 36000), or both")
    total = 0
    if mins is not None:
        total += 60 * _int_in("timer", "minutes", mins, 1, 600)
    if secs is not None:
        total += _int_in("timer", "seconds", secs, 1, 36000)
    if total > 36000:
        raise ArgError("timer: total must be 10 hours or less")
    label = (args.get("label") or "").strip() or "Timer done"
    _notify_in(label, f"{total // 60}m" if total % 60 == 0 else f"{total}s")
    m, s = divmod(total, 60)
    return f"timer set for {m} min" + (f" {s} s" if s else "") if m else f"timer set for {s} s"


def _future(tool: str, when) -> datetime:
    try:
        at = datetime.fromisoformat(when)
    except (TypeError, ValueError):
        raise ArgError(f"{tool}: time must be ISO, like 2026-11-20T15:30:00") from None
    if at.tzinfo is not None or at <= NOW():
        raise ArgError(f"{tool}: time must be in the future")
    return at


def _day(tool: str, key: str, value) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ArgError(f"{tool}: {key} must be an ISO date, like 2026-12-31") from None


def _fmt_day(day: date) -> str:
    return f"{day.day} {day:%b}"


def _smart_reminder(text: str, args: dict) -> str:
    """Fuzzy deadline: a tagged task line plus a nudges row. Code computes every date."""
    today = NOW().date()
    deadline = _day("reminder", "deadline", args.get("deadline"))
    if deadline < today:
        raise ArgError("reminder: deadline must be today or later")
    effort = args.get("effort") or "M"
    if effort not in nudges.EFFORTS:
        raise ArgError("reminder: effort must be S, M or L")
    first_step = (args.get("first_step") or "").strip()
    if any(ord(c) < 32 or ord(c) == 127 for c in first_step):
        raise ArgError("reminder: first_step has control characters")
    brain = brain_root()
    due = nudge_plan.plan(today, deadline, effort, nudges.load_settings(brain))
    nudges.add(brain, text=text, deadline=deadline, today=today, effort=effort, first_step=first_step)
    first = next((d for d in due if d >= today), None)
    tail = f"; first nudge {_fmt_day(first)}" if first else ""
    return f"Saved. Deadline {_fmt_day(deadline)}{tail}."


def reminder(args: dict) -> str:
    text = _clean_text("reminder", args.get("text"))
    when = args.get("when")
    if args.get("deadline") is not None:
        # an exact time within 24 h keeps the notification path
        if when is None or _future("reminder", when) - NOW() > timedelta(seconds=_DAY_S):
            return _smart_reminder(text, args)
    at = _future("reminder", when)
    delta = (at - NOW()).total_seconds()
    if delta <= _DAY_S:
        minutes = max(1, math.ceil(delta / 60))
        _notify_in(text, f"{minutes}m")
        note = " (rounded up to the next whole minute)" if delta % 60 else ""
        return f"reminder in {minutes} min{note}: {text}"
    BrainStore(brain_root()).add(Task(text=text, due=at.date()), "personal")
    lost = f"; the time {at:%H:%M} is NOT kept, tasks hold a date only" if (at.hour or at.minute) else ""
    return f"reminder saved as a task for {at.date().isoformat()}{lost}: {text}"


# ---- shortcuts ----
def run_shortcut(args: dict) -> str:
    wanted = (args.get("name") or "").strip()
    listed = [ln.strip() for ln in (_run(["shortcuts", "list"]).stdout or "").splitlines() if ln.strip()]
    match = next((n for n in listed if wanted and n.lower() == wanted.lower()), None)
    if match is None:
        raise ArgError(f"no Shortcut named {wanted!r}")
    _run(["shortcuts", "run", match], timeout=60)
    return f"ran Shortcut {match}"
