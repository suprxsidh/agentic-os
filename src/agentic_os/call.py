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


# ---- live call (block B5) ----------------------------------------------------------
# One call at a time. State: <dir>/call_session.json. The log keeps timings and counts, never words.
SILENCE_ENDS = 2           # 20 s of silence, twice
BYE = "That's all. Bye."
LOST = "I lost the thread. Bye."
LATER = "Kai will ask later. Bye."
OUTCOMES = ("answered", "declined", "missed", "ended")
_AWAKE: dict = {"proc": None}


def _session_path(root: Path) -> Path:
    return _dir(root) / "call_session.json"


def _load_session(root: Path) -> dict | None:
    try:
        s = json.loads(_session_path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return s if isinstance(s, dict) and isinstance(s.get("items"), list) else None


def _save_session(root: Path, s: dict) -> None:
    d = _dir(root)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "call_session.json.tmp"
    tmp.write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, _session_path(root))


def _drop_session(root: Path) -> None:
    try:
        _session_path(root).unlink()
    except OSError:
        pass


def awake_start(spawner=None) -> bool:
    """Keep the Mac awake for the longest call (`caffeinate -i`, ends by itself). True when running."""
    awake_stop()
    try:
        import subprocess
        spawn = spawner or (lambda argv: subprocess.Popen(argv, stdin=subprocess.DEVNULL,
                                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        _AWAKE["proc"] = spawn(["/usr/bin/caffeinate", "-i", "-t", str(MAX_MINUTES * 60 + 30)])
    except Exception:
        _AWAKE["proc"] = None
    return _AWAKE["proc"] is not None


def awake_stop() -> None:
    p, _AWAKE["proc"] = _AWAKE["proc"], None
    if p is not None:
        try:
            p.terminate()
        except Exception:
            pass


def _question(root: Path, item_id: str) -> str:
    it = inbox.get(root, item_id) or {}
    q = " ".join(str(it.get("question", "")).split())
    return q or "I have a question."


def start_session(root: Path, item_ids: list[str], now: datetime | None = None,
                  spawner=None) -> dict:
    """Open a call: remember the items, keep the Mac awake. Returns {"call": id, "items": n}."""
    t = _now(now)
    cid = t.strftime("%H%M%S") + format(int(t.timestamp()) % 4096, "03x")
    _save_session(root, {"id": cid, "items": list(item_ids), "idx": 0, "answered": 0, "silent": 0,
                         "started": t.strftime(_FMT)})
    awake_start(spawner)
    return {"call": cid, "items": len(item_ids)}


def _finish(root: Path, s: dict, say: str, now: datetime) -> dict:
    """Hang up: log one outcome, stop the awake guard, drop the session."""
    record_call(root, "answered" if s.get("answered") else "ended", now)
    awake_stop()
    _drop_session(root)
    return {"say": say, "end": True, "call": s.get("id")}


def _match_option(item: dict, text: str) -> str | None:
    """Option key when exactly one option label appears as whole words in what he said."""
    low = " " + " ".join("".join(c if c.isalnum() else " " for c in text.lower()).split()) + " "
    hits = [k for k, v in (item.get("options") or {}).items()
            if v.strip() and " " + v.strip().lower() + " " in low]
    return hits[0] if len(hits) == 1 else None


def default_judge(text: str) -> bool:
    """True when hands ran end_call for this text: the model judges the meaning, no word list."""
    from . import hands_tools, phone_link
    out = phone_link.run_command_spoken(text)
    return bool(out[0]) and hands_tools.CALL_END_MARK in str(out[1])


def turn(root: Path, call_id: str, text: str | None = None, first: bool = False,
         now: datetime | None = None, judge: Callable[[str], bool] | None = None) -> dict:
    """One call turn from the phone. Returns {"say", "end", "call"}."""
    t = _now(now)
    s = _load_session(root)
    if first and not call_id and s is not None:  # the ring text carries no id: the phone learns it from this reply
        call_id = str(s.get("id"))
    if s is None or s.get("id") != call_id:
        awake_stop()
        return {"say": LOST, "end": True, "call": call_id}
    started = _parse(s.get("started")) or t
    if t - started > timedelta(minutes=MAX_MINUTES):
        return _finish(root, s, "Time is up. " + BYE, t)
    items = s["items"]
    idx = int(s.get("idx", 0))
    if idx >= len(items):
        return _finish(root, s, BYE, t)
    if first:
        return {"say": _question(root, items[idx]), "end": False, "call": call_id}
    words = (text or "").strip()
    if not words:
        s["silent"] = int(s.get("silent", 0)) + 1
        if s["silent"] >= SILENCE_ENDS:
            return _finish(root, s, LATER, t)
        _save_session(root, s)
        return {"say": _question(root, items[idx]), "end": False, "call": call_id}
    s["silent"] = 0
    item = inbox.get(root, items[idx]) or {}
    choice = _match_option(item, words) if item.get("options") else None
    res = None
    if choice:
        res = inbox.answer(root, items[idx], choice, "call", t)
    else:  # free words: first ask whether he means to hang up, so "I am done" is never saved as an answer
        try:
            ends = (judge or default_judge)(words)
        except Exception:
            ends = False
        if ends:
            return _finish(root, s, BYE, t)
        if not item.get("options"):
            res = inbox.answer(root, items[idx], words, "call", t)
    if res is not None and res["ok"]:
        s["answered"] = int(s.get("answered", 0)) + 1
        s["idx"] = idx + 1
        if s["idx"] >= len(items):
            return _finish(root, s, "Got it. " + BYE, t)
        _save_session(root, s)
        return {"say": "Got it. " + _question(root, items[s["idx"]]), "end": False, "call": call_id}
    _save_session(root, s)
    return {"say": "Sorry, which one? " + _question(root, items[idx]), "end": False, "call": call_id}


def ring(root: Path, now: datetime | None = None, env: Env | None = None, sender=None,
         spawner=None) -> dict:
    """Decide, open the session, keep the Mac awake, send the signed ring. Not wired to any timer yet:
    the caller (a later block) chooses when. If the ring cannot be sent the session is dropped."""
    d = decide(root, now, env)
    if not d["call"]:
        return d
    if sender is None:
        from . import ntfy
        sender = ntfy.alert_call
    info = start_session(root, d["items"], now, spawner)
    try:
        sent = bool(sender())
    except Exception:
        sent = False
    if not sent:
        awake_stop()
        _drop_session(root)
        return _no("ring not sent")
    return {**d, "call_id": info["call"]}


def outcome(root: Path, call_id: str | None, result: str, now: datetime | None = None) -> bool:
    """The phone reports how a ring or call ended. declined/missed are logged (the rules then
    hold calls for 3 h; two declines end the day). A live call's own end is logged by turn()."""
    if result not in OUTCOMES:
        return False
    s = _load_session(root)
    if result in ("declined", "missed"):
        record_call(root, result, now)
        awake_stop()
        _drop_session(root)
        return True
    if s is not None and s.get("id") == call_id:  # the red button, or the app closed mid-call
        _finish(root, s, "", _now(now))
        return True
    return False
