"""Kai hands v3: plate, tasks and calendar. Handlers write no log row, so no task or event text is logged."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from .brain import BrainStore
from .config import brain_root
from .hands_store import HandsError
from .plate import build_plate
from .task_model import CATEGORIES, Task

DENIED = "Calendar access is off for Kai"
TOP = 5


def _read_calendar(start_date: date, days: int) -> list:
    from .calendar_source import fetch_events_range
    return fetch_events_range(start_date, days)


def _create_event(title: str, start: datetime, end: datetime) -> str:
    from .calendar_write import create_event
    return create_event(title, start, end)


CALENDAR_READER = _read_calendar  # tests replace these three
EVENT_CREATOR = _create_event
NOW = datetime.now


def _is_denied(exc: Exception) -> bool:
    return type(exc).__name__ in ("CalendarAccessDenied", "CalendarWriteDenied")


def _clean_text(tool: str, value) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        raise HandsError(f"{tool}: text is empty")
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise HandsError(f"{tool}: text has control characters")
    return text


def _whole(tool: str, key: str, value, low: int, high: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise HandsError(f"{tool}: {key} must be a whole number from {low} to {high}")
    return value


def _iso(tool: str, value) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise HandsError(f"{tool}: time must be ISO, like 2026-11-20T15:30:00") from None


def _read(start_date: date, days: int) -> list:
    try:
        return CALENDAR_READER(start_date, days)
    except Exception as exc:
        if _is_denied(exc):
            raise HandsError(DENIED) from None
        raise


# ---- plate ----
def _short(text: str, limit: int = 60) -> str:
    """A banner holds about 200 characters, so each task gets one short line."""
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def plate(args: dict) -> str:
    now = NOW()
    store = BrainStore(brain_root())
    try:
        events, events_line = _read(now.date(), 1), None
    except HandsError as exc:
        events, events_line = [], str(exc)
    p = build_plate(store, brain_root(), events, now.date())
    tasks = [_short(t.text) for _, _, t in (p.overdue + p.due_today)[:TOP]]
    if events_line is None:
        ahead = [e for e in p.events if e.end > now]  # finished events drop; one in progress stays
        events_line = "; ".join(f"{e.start:%H:%M} {e.title}" for e in ahead[:TOP]) or "none"
    return f"Tasks: {'; '.join(tasks) or 'none'}\nEvents: {events_line}"


# ---- notes to Kai ----
def note_to_kai(args: dict) -> str:
    """Save feedback or a wish for Kai herself. The log study reads this file."""
    text = _clean_text("note_to_kai", args.get("text"))
    path = brain_root() / "kai" / "notes_to_kai.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(f"- {NOW():%Y-%m-%d %H:%M} {' '.join(text.split())}\n")
    return "Noted for Kai"


# ---- tasks ----
def add_task(args: dict) -> str:
    category = args.get("category")
    if category not in CATEGORIES:
        raise HandsError(f"add_task: category must be one of {', '.join(CATEGORIES)}")
    text = _clean_text("add_task", args.get("text"))
    due = None
    if "due" in args:
        try:
            due = date.fromisoformat(args["due"])
        except (TypeError, ValueError):
            raise HandsError("add_task: due must be a date like 2026-11-20") from None
    BrainStore(brain_root()).add(Task(text=text, due=due), category)
    return f"Added: {text}" + (f" (due {due.isoformat()})" if due else "")


# ---- calendar ----
def next_event(args: dict) -> str:
    days = _whole("next_event", "days", args.get("days"), 1, 7)
    now = NOW()
    events = sorted((e for e in _read(now.date(), days) if e.start >= now), key=lambda e: e.start)
    if not events:
        return f"No events in the next {days} days"
    return "\n".join(f"{e.start:%a %H:%M} {e.title}" for e in events[:3])


def add_event(args: dict) -> str:
    title = _clean_text("add_event", args.get("title"))
    minutes = _whole("add_event", "minutes", args.get("minutes"), 1, 1440)
    start = _iso("add_event", args.get("start"))
    if start.tzinfo is not None or start <= NOW():
        raise HandsError("add_event: start must be in the future")
    try:
        EVENT_CREATOR(title, start, start + timedelta(minutes=minutes))
    except Exception as exc:
        if _is_denied(exc):
            raise HandsError(DENIED) from None
        raise
    return f"Added: {title} {start:%a %H:%M}"
