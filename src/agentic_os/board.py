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


@dataclass
class TimelineEntry:
    kind: str              # "event" or "free"
    start: datetime
    end: datetime
    title: str             # "" when kind == "free"
    calendar_name: str     # "" when kind == "free"


@dataclass
class BoardModel:
    timeline: list[TimelineEntry]
    span_start: datetime
    span_end: datetime
    calendar_error: bool
    overdue: list[tuple[str, int, Task]]
    due_today: list[tuple[str, int, Task]]
    upcoming: list[tuple[str, int, Task]]   # due within the next 7 days
    project_actions: list[tuple[str, list[str]]]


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


def build_board(
    store: BrainStore,
    brain_root: Path,
    events: list[CalendarEvent],
    today: date,
    calendar_error: bool = False,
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
    return BoardModel(
        timeline=timeline,
        span_start=span_start,
        span_end=span_end,
        calendar_error=calendar_error,
        overdue=overdue,
        due_today=due_today,
        upcoming=upcoming,
        project_actions=[
            (title, actions)
            for _stem, title, actions in read_next_actions(brain_root)
        ],
    )
