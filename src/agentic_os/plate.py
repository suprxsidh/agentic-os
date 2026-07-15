from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .brain import BrainStore
from .calendar_types import CalendarEvent
from .projects_reader import read_next_actions
from .task_model import Task


@dataclass
class Plate:
    overdue: list[tuple[str, int, Task]]
    due_today: list[tuple[str, int, Task]]
    events: list[CalendarEvent]
    project_actions: list[tuple[str, list[str]]]


def build_plate(
    store: BrainStore, brain_root: Path, events: list[CalendarEvent], today: date
) -> Plate:
    open_tasks = store.list(include_done=False)

    overdue = []
    due_today = []
    for cat, idx, task in open_tasks:
        if task.due is None:
            continue
        if task.due < today:
            overdue.append((cat, idx, task))
        elif task.due == today:
            due_today.append((cat, idx, task))

    sorted_events = sorted(events, key=lambda e: e.start)
    # keep stems here: Kai completes project actions by stem (file lookup)
    project_actions = [
        (stem, actions) for stem, _title, actions in read_next_actions(brain_root)
    ]

    return Plate(
        overdue=overdue,
        due_today=due_today,
        events=sorted_events,
        project_actions=project_actions,
    )


def _render_tasks(tasks: list[tuple[str, int, Task]]) -> str:
    if not tasks:
        return " (none)\n"
    lines = []
    for cat, idx, task in tasks:
        due_str = f" due {task.due.isoformat()}" if task.due else ""
        lines.append(f" {idx}. {task.text} ({cat}){due_str}\n")
    return "".join(lines)


def _render_events(events: list[CalendarEvent]) -> str:
    if not events:
        return " (none)\n"
    lines = []
    for e in events:
        lines.append(f" {e.start:%H:%M}-{e.end:%H:%M} {e.title} ({e.calendar_name})\n")
    return "".join(lines)


def _render_project_actions(project_actions: list[tuple[str, list[str]]]) -> str:
    if not project_actions:
        return " (none)\n"
    lines = []
    for name, actions in project_actions:
        lines.append(f" {name}:\n")
        for i, action in enumerate(actions, start=1):
            lines.append(f" {i}. {action}\n")
    return "".join(lines)


def render_plate(plate: Plate, today: date) -> str:
    parts = [f"=== What's on your plate ({today.isoformat()}) ===\n\n"]
    parts.append("Overdue:\n")
    parts.append(_render_tasks(plate.overdue))
    parts.append("\nDue today:\n")
    parts.append(_render_tasks(plate.due_today))
    parts.append("\nCalendar:\n")
    parts.append(_render_events(plate.events))
    parts.append("\nProject next actions:\n")
    parts.append(_render_project_actions(plate.project_actions))
    return "".join(parts)
