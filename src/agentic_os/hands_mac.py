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
from .hands_store import HandsError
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
        raise HandsError(f"{tool}: {key} must be a whole number from {low} to {high}")
    return value


def _clean_text(tool: str, value) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        raise HandsError(f"{tool}: text is empty")
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise HandsError(f"{tool}: text has control characters")
    return text


# ---- mac_control ----
def _osa(script: str) -> None:
    _run(["osascript", "-e", script])


def _volume(value: str) -> str:
    if value in ("up", "down"):  # "louder" and "quieter": one notch of 10, never a jump to 0 or 100
        sign = "+" if value == "up" else "-"
        _osa("set v to (output volume of (get volume settings)) " + sign + " 10\n"
             "if v > 100 then set v to 100\nif v < 0 then set v to 0\nset volume output volume v")
        return f"volume {value}"
    if not re.fullmatch(r"[0-9]{1,3}", value) or int(value) > 100:
        raise HandsError("mac_control: volume needs a number from 0 to 100")
    _osa(f"set volume output volume {int(value)}")
    return f"volume {int(value)}"


def _dark_mode(value: str) -> str:
    if value not in _DARK:
        raise HandsError("mac_control: dark_mode needs on, off or toggle")
    _osa(f"tell application \"System Events\" to tell appearance preferences to set dark mode to {_DARK[value]}")
    return f"dark mode {value}"


def _brightness(value: str) -> str:
    m = re.fullmatch(r"(up|down)(?: ([1-8]))?", value)
    if not m:
        raise HandsError("mac_control: brightness needs up or down, then 1 to 8 steps")
    steps = int(m.group(2) or 1)
    _osa(f'tell application "System Events"\nrepeat {steps} times\nkey code {_KEYS[m.group(1)]}\n'
         "end repeat\nend tell")
    return f"brightness {m.group(1)} {steps}"


def _wifi(value: str) -> str:
    if value not in ("on", "off"):
        raise HandsError("mac_control: wifi needs on or off")
    _run(["networksetup", "-setairportpower", "en0", value])
    return f"wifi {value}"


def _screenshot(_value: str) -> str:
    _run(["screencapture", "-x", f"{Path.home()}/Desktop/kai-screenshot-{NOW():%Y%m%d-%H%M%S}.png"])
    return "screenshot saved to Desktop"


def _simple(argv_script: str, label: str):
    def go(_value: str) -> str:
        _osa(argv_script)
        return label
    return go


def _sleep_display(_value: str) -> str:
    _run(["pmset", "displaysleepnow"])
    return "display asleep"


_HANDLERS = {
    "volume": _volume,
    "mute": _simple("set volume output muted true", "muted"),
    "unmute": _simple("set volume output muted false", "unmuted"),
    "dark_mode": _dark_mode,
    "brightness": _brightness,
    "sleep_display": _sleep_display,
    "wifi": _wifi,
    "screenshot": _screenshot,
}


def mac_control(args: dict) -> str:
    action = args.get("action")
    if action not in ACTIONS:
        raise HandsError("mac_control: action is not allowed")
    value = args.get("value")
    return _HANDLERS[action](value if isinstance(value, str) else "")


# ---- timer and reminder ----
def _notify_in(message: str, minutes: int) -> None:
    _run([*_NOTIFIER, message, "-in", f"{minutes}m"])


def timer(args: dict) -> str:
    minutes = _int_in("timer", "minutes", args.get("minutes"), 1, 600)
    label = (args.get("label") or "").strip() or "Timer done"
    _notify_in(label, minutes)
    return f"timer set for {minutes} min"


def _future(tool: str, when) -> datetime:
    try:
        at = datetime.fromisoformat(when)
    except (TypeError, ValueError):
        raise HandsError(f"{tool}: time must be ISO, like 2026-11-20T15:30:00") from None
    if at.tzinfo is not None or at <= NOW():
        raise HandsError(f"{tool}: time must be in the future")
    return at


def reminder(args: dict) -> str:
    text = _clean_text("reminder", args.get("text"))
    at = _future("reminder", args.get("when"))
    delta = (at - NOW()).total_seconds()
    if delta <= _DAY_S:
        minutes = max(1, math.ceil(delta / 60))
        _notify_in(text, minutes)
        return f"reminder in {minutes} min: {text}"
    BrainStore(brain_root()).add(Task(text=text, due=at.date()), "personal")
    return f"reminder saved as a task for {at.date().isoformat()}: {text}"


# ---- shortcuts ----
def run_shortcut(args: dict) -> str:
    wanted = (args.get("name") or "").strip()
    listed = [ln.strip() for ln in (_run(["shortcuts", "list"]).stdout or "").splitlines() if ln.strip()]
    match = next((n for n in listed if wanted and n.lower() == wanted.lower()), None)
    if match is None:
        raise HandsError(f"no Shortcut named {wanted!r}")
    _run(["shortcuts", "run", match], timeout=60)
    return f"ran Shortcut {match}"
