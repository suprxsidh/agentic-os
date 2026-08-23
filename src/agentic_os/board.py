# src/agentic_os/board.py
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .brain import BrainStore
from .calendar_types import CalendarEvent
from .projects_reader import read_next_actions
from .task_model import Task

_SPAN_START = time(8, 0)
_SPAN_END = time(20, 0)
_WEEK_DAYS = 7


@dataclass
class TimelineEntry:
    kind: str              # "event" or "free"
    start: datetime
    end: datetime
    title: str             # "" when kind == "free"
    calendar_name: str     # "" when kind == "free"


@dataclass
class WeekDay:
    date: date
    label: str          # "Today" / "Tmrw" / weekday short name
    event_count: int


@dataclass
class BoardModel:
    timeline: list[TimelineEntry]
    span_start: datetime
    span_end: datetime
    calendar_error: bool
    overdue: list[tuple[str, int, Task]]
    due_today: list[tuple[str, int, Task]]
    upcoming: list[tuple[str, int, Task]]   # due within the next 7 days
    project_actions: list[tuple[str, str, list[str]]]   # (stem, title, actions) — visible only
    all_projects: list[tuple[str, str, bool]]           # (stem, title, hidden) — full roster
    week: list[WeekDay]
    tomorrow_peek: str
    week_error: bool


def _build_timeline(
    events: list[CalendarEvent], today: date
) -> tuple[list[TimelineEntry], datetime, datetime]:
    span_start = datetime.combine(today, _SPAN_START)
    span_end = datetime.combine(today, _SPAN_END)
    ordered = sorted(events, key=lambda e: e.start)
    if ordered:
        span_start = min(span_start, ordered[0].start)
        span_end = max(span_end, max(e.end for e in ordered))

    timeline: list[TimelineEntry] = []
    cursor = span_start
    for e in ordered:
        if e.start > cursor:
            timeline.append(
                TimelineEntry("free", cursor, e.start, "", "")
            )
        timeline.append(
            TimelineEntry("event", e.start, e.end, e.title, e.calendar_name)
        )
        cursor = max(cursor, e.end)
    if cursor < span_end:
        timeline.append(TimelineEntry("free", cursor, span_end, "", ""))
    return timeline, span_start, span_end


def _build_week_strip(week_events: list[CalendarEvent], today: date) -> list[WeekDay]:
    """Today + next 6 days, each with an event count — the week-strip peek so
    seeing tomorrow (or any day this week) doesn't cost an LLM round-trip via
    list_events just to check."""
    counts: dict[date, int] = {today + timedelta(days=i): 0 for i in range(_WEEK_DAYS)}
    for e in week_events:
        d = e.start.date()
        if d in counts:
            counts[d] += 1
    out = []
    for i in range(_WEEK_DAYS):
        d = today + timedelta(days=i)
        label = "Today" if i == 0 else "Tmrw" if i == 1 else d.strftime("%a")
        out.append(WeekDay(date=d, label=label, event_count=counts[d]))
    return out


def _tomorrow_peek(week_events: list[CalendarEvent], today: date) -> str:
    tomorrow = today + timedelta(days=1)
    tmrw_events = sorted(
        (e for e in week_events if e.start.date() == tomorrow), key=lambda e: e.start
    )
    if not tmrw_events:
        return "free all day"
    first = tmrw_events[0]
    if len(tmrw_events) == 1:
        return f"1 event — {first.title} at {first.start:%H:%M}"
    return f"{len(tmrw_events)} events — first: {first.title} at {first.start:%H:%M}"


def build_board(
    store: BrainStore,
    brain_root: Path,
    events: list[CalendarEvent],
    today: date,
    calendar_error: bool = False,
    week_events: list[CalendarEvent] | None = None,
    week_error: bool = False,
    hidden_projects: frozenset[str] = frozenset(),
) -> BoardModel:
    open_tasks = store.list(include_done=False)
    overdue = [
        (cat, idx, t) for cat, idx, t in open_tasks
        if t.due is not None and t.due < today
    ]
    due_today = [
        (cat, idx, t) for cat, idx, t in open_tasks
        if t.due is not None and t.due == today
    ]
    horizon = today + timedelta(days=7)
    upcoming = sorted(
        (
            (cat, idx, t) for cat, idx, t in open_tasks
            if t.due is not None and today < t.due <= horizon
        ),
        key=lambda item: item[2].due,
    )
    timeline, span_start, span_end = _build_timeline(events, today)
    all_project_rows = read_next_actions(brain_root)
    week_events = week_events or []
    return BoardModel(
        timeline=timeline,
        span_start=span_start,
        span_end=span_end,
        calendar_error=calendar_error,
        overdue=overdue,
        due_today=due_today,
        upcoming=upcoming,
        project_actions=[
            (stem, title, actions)
            for stem, title, actions in all_project_rows
            if stem not in hidden_projects
        ],
        all_projects=[
            (stem, title, stem in hidden_projects)
            for stem, title, _actions in all_project_rows
        ],
        week=_build_week_strip(week_events, today),
        tomorrow_peek=_tomorrow_peek(week_events, today),
        week_error=week_error,
    )
