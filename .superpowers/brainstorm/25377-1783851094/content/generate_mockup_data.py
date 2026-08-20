"""
One-off snapshot generator for the kai-panel-v6.html design-review mockup.

NOT part of agentic-os's real CLI/product surface — lives next to the mockup,
imports the real (already-working) plate-building code read-only, and dumps a
JSON snapshot of Suprasidh's actual overdue tasks / due-today tasks / calendar
week / project next-actions. Going stale is fine; re-run this script to refresh.

Usage:
    cd ~/agentic-os && uv run python \
      .superpowers/brainstorm/25377-1783851094/content/generate_mockup_data.py

Writes mockup-data.json next to this script. Does not modify any agentic-os
source, task files, or brain content — read-only snapshot.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from agentic_os.brain import BrainStore
from agentic_os.config import brain_root
from agentic_os.plate import build_plate
from agentic_os.projects_reader import read_next_actions

OUT_PATH = Path(__file__).parent / "mockup-data.json"


def _fetch_events(start: date, days: int):
    try:
        from agentic_os.calendar_source import CalendarAccessDenied, fetch_events_range

        try:
            return fetch_events_range(start, days=days)
        except CalendarAccessDenied:
            print("warning: calendar access not granted — events will be empty")
            return []
    except ImportError:
        print("warning: calendar unavailable (install the ui extra) — events will be empty")
        return []


def main() -> None:
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    week = [monday + timedelta(days=i) for i in range(7)]
    tomorrow = today + timedelta(days=1)

    # fetch far enough to always cover both the displayed week AND tomorrow —
    # tomorrow can fall outside `week` when today is a Sunday
    fetch_span = (max(week[-1], tomorrow) - monday).days + 1
    root = brain_root()
    store = BrainStore(root)
    span_events = _fetch_events(monday, fetch_span)
    todays_events = [e for e in span_events if e.start.date() == today]

    plate = build_plate(store, root, todays_events, today)

    def task_dict(cat: str, task, *, overdue: bool = False, due_soon: bool = False):
        d = {"text": task.text, "category": cat}
        if overdue and task.due:
            days = (today - task.due).days
            d["tag"] = f"{cat} · {days}d overdue"
        elif due_soon:
            d["tag"] = f"{cat} · due today"
        elif task.due:
            d["tag"] = f"{cat} · due {task.due.isoformat()}"
        else:
            d["tag"] = cat
        return d

    overdue = [task_dict(cat, t, overdue=True) for cat, _idx, t in plate.overdue]
    due_today = [task_dict(cat, t, due_soon=True) for cat, _idx, t in plate.due_today]

    # all open tasks (any category, any due date) bucketed by day, so the
    # left column can show "what's due" for any clicked date, not just today
    all_open = store.list(include_done=False)
    bucket_days = set(week) | {tomorrow}
    tasks_by_day: dict[str, list[dict]] = {d.isoformat(): [] for d in bucket_days}
    for cat, _idx, t in all_open:
        if t.due is None:
            continue
        key = t.due.isoformat()
        if key in tasks_by_day:
            tasks_by_day[key].append(task_dict(cat, t))

    events_by_day: dict[str, list[dict]] = {d.isoformat(): [] for d in bucket_days}
    for e in span_events:
        key = e.start.date().isoformat()
        if key in events_by_day:
            events_by_day[key].append(
                {
                    "title": e.title,
                    "start": e.start.strftime("%H:%M"),
                    "end": e.end.strftime("%H:%M"),
                    "calendar": e.calendar_name,
                }
            )

    days = {}
    for d in week:
        key = d.isoformat()
        days[key] = {
            "date": key,
            "weekday": d.strftime("%a"),
            "day_num": d.day,
            "is_today": d == today,
            "events": sorted(events_by_day[key], key=lambda e: e["start"]),
            "tasks": tasks_by_day[key],
        }

    tomorrow_key = tomorrow.isoformat()
    tomorrow_obj = {
        "date": tomorrow_key,
        "weekday": tomorrow.strftime("%a"),
        "day_num": tomorrow.day,
        "events": sorted(events_by_day[tomorrow_key], key=lambda e: e["start"]),
        "tasks": tasks_by_day[tomorrow_key],
    }
    tomorrow_count = len(tomorrow_obj["events"]) + len(tomorrow_obj["tasks"])

    project_actions = [
        {"name": title, "actions": actions}
        for _stem, title, actions in read_next_actions(root)
    ]

    snapshot = {
        "generated_at": date.today().isoformat(),
        "today": today.isoformat(),
        "week_start": monday.isoformat(),
        "week": [d.isoformat() for d in week],
        "tomorrow": tomorrow_obj,
        "tomorrow_count": tomorrow_count,
        "overdue": overdue,
        "due_today": due_today,
        "project_actions": project_actions,
        "days": days,
    }

    OUT_PATH.write_text(json.dumps(snapshot, indent=2))
    print(f"wrote {OUT_PATH} ({len(overdue)} overdue, {len(due_today)} due today, "
          f"{len(project_actions)} projects, {sum(len(v['events']) for v in days.values())} events this week)")


if __name__ == "__main__":
    main()
