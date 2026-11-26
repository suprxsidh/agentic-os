"""Kai call rules and question picker (spec: docs/superpowers/specs/2026-11-26-kai-call-design.md).

Pure rules in code, zero model calls. This block only DECIDES whether Kai should call and
which inbox items she would ask. It rings nothing (ring text is block B3).

State file: ~/brain/kai/calls.json (env KAI_CALL_DIR overrides the folder):
  {"calls": [{"at": ISO, "outcome": "answered|declined|missed|ended"}]}
Times are naive local ISO strings, same as inbox.py.

Public API:
  decide(root, now=None, env=None) -> dict  {"call": bool, "reason": str, "items": [ids]}
  pick(root, now=None) -> list[dict]        call-worthy items, at most MAX_QUESTIONS
  record_call(root, outcome, now=None)      log one call result
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from . import inbox, managers

QUIET_START = (0, 30)  # 00:30
QUIET_END = (7, 30)    # 07:30
MAX_CALLS_DAY = 2
GAP_HOURS = 3
MAX_QUESTIONS = 3
MAX_MINUTES = 5
BIG_WAIT_HOURS = 2     # big item unanswered this long
SMALL_AGE_HOURS = 24   # small doubts older than this count
SMALL_MIN_COUNT = 3    # need this many old small doubts
DECLINES_END_DAY = 2
CALENDAR_BUFFER_MIN = 10  # an event starting within this long counts as "now"
_FMT = "%Y-%m-%dT%H:%M:%S"


# ---- state -------------------------------------------------------------------------
def _dir(root: Path) -> Path:
    env = os.environ.get("KAI_CALL_DIR")
    return Path(env) if env else Path(root) / "kai"


def _path(root: Path) -> Path:
    return _dir(root) / "calls.json"


def _calls(root: Path) -> list[dict]:
    try:
        data = json.loads(_path(root).read_text(encoding="utf-8"))
        rows = data["calls"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    if not isinstance(rows, list):
        return []
    return [r for r in rows if isinstance(r, dict) and _parse(r.get("at")) is not None]


def _parse(s) -> datetime | None:
    try:
        return datetime.strptime(str(s), _FMT)
    except ValueError:
        return None


def _now(now: datetime | None) -> datetime:
    return (now or datetime.now()).replace(microsecond=0)


def record_call(root: Path, outcome: str, now: datetime | None = None) -> None:
    """Log one call result: answered, declined, missed or ended."""
    rows = _calls(root)
    rows.append({"at": _now(now).strftime(_FMT), "outcome": outcome})
    d = _dir(root)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "calls.json.tmp"
    tmp.write_text(json.dumps({"calls": rows[-200:]}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, _path(root))


# ---- picker ------------------------------------------------------------------------
def _callable(root: Path, item: dict) -> bool:
    """Hobby project only; EEN and freelance never reach a call."""
    p = item.get("project")
    if not p or p in managers.FREELANCE:
        return False
    try:
        return not managers.is_een(root, p)
    except Exception:
        return False  # cannot tell: stay out


def pick(root: Path, now: datetime | None = None) -> list[dict]:
    """Call-worthy pending items, best first, at most MAX_QUESTIONS.

    Order: build doubts that block a job, then big items waiting over 2 h, then small
    doubts over 24 h old (only when 3 or more qualify). The age clock starts at `created`
    because the inbox keeps no notification time.
    """
    t = _now(now)
    items = [i for i in inbox.pending(root) if _callable(root, i)]

    def age(i: dict) -> timedelta:
        c = _parse(i.get("created"))
        return t - c if c else timedelta(0)

    build = [i for i in items if i.get("kind") == "doubt" and i.get("run")]
    big = [i for i in items if i.get("size") == "big" and i not in build
           and age(i) >= timedelta(hours=BIG_WAIT_HOURS)]
    small = [i for i in items if i.get("size") == "small" and i not in build
             and age(i) >= timedelta(hours=SMALL_AGE_HOURS)]
    if len(small) < SMALL_MIN_COUNT:
        small = []
    out: list[dict] = []
    for group in (build, big, small):
        out.extend(sorted(group, key=lambda i: str(i.get("created"))))
    return out[:MAX_QUESTIONS]


# ---- rules -------------------------------------------------------------------------
@dataclass
class Env:
    """Live checks the rules need. Tests pass fakes; the CLI passes real ones."""
    room_open: Callable[[], bool]
    mac_in_use: Callable[[], bool]
    calendar_busy: Callable[[datetime], bool]


def _minutes(t: datetime) -> int:
    return t.hour * 60 + t.minute


def in_quiet_hours(t: datetime) -> bool:
    return QUIET_START[0] * 60 + QUIET_START[1] <= _minutes(t) < QUIET_END[0] * 60 + QUIET_END[1]


def _no(reason: str) -> dict:
    return {"call": False, "reason": reason, "items": []}


def decide(root: Path, now: datetime | None = None, env: Env | None = None) -> dict:
    """Should Kai call now? Cheap checks first, live checks last. Never raises."""
    t = _now(now)
    env = env or default_env()
    if in_quiet_hours(t):
        return _no("quiet hours (00:30 to 07:30)")
    rows = _calls(root)
    today = [r for r in rows if _parse(r["at"]).date() == t.date()]
    if len(today) >= MAX_CALLS_DAY:
        return _no(f"{MAX_CALLS_DAY} calls today already")
    if sum(1 for r in today if r.get("outcome") == "declined") >= DECLINES_END_DAY:
        return _no("2 declines today: no more calls today")
    if rows:
        last = max(_parse(r["at"]) for r in rows)
        if t - last < timedelta(hours=GAP_HOURS):
            return _no(f"{GAP_HOURS} h gap since the last call")
    items = pick(root, t)
    if not items:
        return _no("nothing call-worthy")
    for label, check in (("room open", env.room_open), ("Mac in use", env.mac_in_use)):
        try:
            if check():
                return _no(label)
        except Exception:
            return _no(f"{label} check failed")
    try:
        if env.calendar_busy(t):
            return _no("calendar event now")
    except Exception:
        return _no("calendar unreadable")  # cannot verify: do not ring
    return {"call": True, "reason": "ok", "items": [i["id"] for i in items]}


def default_env() -> Env:
    from . import ntfy
    from .ui.scheduler import room_is_open

    def busy(t: datetime) -> bool:
        from .calendar_source import fetch_todays_events

        for e in fetch_todays_events(t.date()):
            if e.start - timedelta(minutes=CALENDAR_BUFFER_MIN) <= t < e.end:
                return True
        return False

    return Env(room_open=room_is_open,
               mac_in_use=lambda: not ntfy.mac_is_idle(),
               calendar_busy=busy)
