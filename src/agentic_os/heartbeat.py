"""Loop A: the 30-min heartbeat. Pure orchestration, digest-state pattern —
zero LLM on the tick path (the single cheap brief call happens at most once
per day inside the 19:00-21:00 window). Urgent findings notify immediately,
deduped per finding per day. Event-driven urgency (up-next meetings) never
waits for the window."""
from __future__ import annotations

import json
import os
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .brief import run_brief
from .digest import send_notification
from .loops import expire_loops, sync_open_loops
from .noticer import scan
from .sessions import purge_old_sessions

TICK_MINUTES = 30
_STATE_FILE = "kai_state.json"
_DEFAULT_WINDOW = "19:00-21:00"


def load_state(state_dir: Path) -> dict:
    try:
        return json.loads((state_dir / _STATE_FILE).read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state_dir: Path, state: dict) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / _STATE_FILE).write_text(json.dumps(state))


def should_tick(now: datetime, state: dict) -> bool:
    last = state.get("last_tick")
    if not last:
        return True
    try:
        last_dt = datetime.fromisoformat(last)
    except (ValueError, TypeError):
        return True
    return now - last_dt >= timedelta(minutes=TICK_MINUTES)


def _parse_hhmm(value: str) -> time:
    hour, _, minute = value.partition(":")
    return time(int(hour), int(minute))


def in_brief_window(now: datetime) -> bool:
    raw = os.environ.get("KAI_BRIEF_WINDOW", _DEFAULT_WINDOW)
    start_s, _, end_s = raw.partition("-")
    try:
        start, end = _parse_hhmm(start_s), _parse_hhmm(end_s)
    except (ValueError, AttributeError):
        start_s, _, end_s = _DEFAULT_WINDOW.partition("-")
        start, end = _parse_hhmm(start_s), _parse_hhmm(end_s)
    return start <= now.time() <= end


def refresh_bands_daily(brain_root: Path, today: date, state: dict) -> None:
    """Recompute every project band from dates, once a day. Zero model calls."""
    if state.get("last_bands") == today.isoformat():
        return
    from .managers import refresh_bands

    try:
        refresh_bands(brain_root, today)
        state["last_bands"] = today.isoformat()
    except Exception:
        pass  # housekeeping must never block the tick


def run_tick(now: datetime, store, brain_root: Path, state_dir: Path, chain, events=()) -> None:
    state = load_state(state_dir)
    today: date = now.date()

    try:
        expire_loops(brain_root, today)
    except Exception:
        pass  # housekeeping must never block the tick

    refresh_bands_daily(brain_root, today, state)

    findings = scan(store, brain_root, now, events)
    non_event = [(f.key, f.text) for f in findings if not f.key.startswith("event-")]
    if non_event:
        sync_open_loops(brain_root, non_event)

    notified = state.get("notified", {})
    for f in findings:
        if f.urgent and notified.get(f.key) != today.isoformat():
            send_notification("Kai", f.text)
            notified[f.key] = today.isoformat()
    state["notified"] = notified

    if in_brief_window(now) and state.get("last_brief") != today.isoformat():
        if run_brief(chain, brain_root, state_dir, findings, today) is not None:
            state["last_brief"] = today.isoformat()

    # Best-effort housekeeping: purge session transcripts older than 7 days.
    # purge_old_sessions() never raises on its own, but wrap it anyway — a
    # tick's job is to degrade gracefully on ANY failure here, not just the
    # ones we happened to anticipate.
    try:
        purge_old_sessions(brain_root, today)
    except Exception:
        pass

    state["last_tick"] = now.isoformat()
    save_state(state_dir, state)
