from __future__ import annotations

import json
import subprocess
from datetime import date, datetime, time
from pathlib import Path

from .brain import BrainStore
from .calendar_types import CalendarEvent
from .plate import build_plate

DIGEST_STATE_FILENAME = "digest_state.json"


def load_last_fired(state_dir: Path) -> date | None:
    path = state_dir / DIGEST_STATE_FILENAME
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
        return date.fromisoformat(data["last_fired"])
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None


def save_last_fired(state_dir: Path, day: date) -> None:
    path = state_dir / DIGEST_STATE_FILENAME
    path.write_text(json.dumps({"last_fired": day.isoformat()}))


def should_fire(now: datetime, digest_time: time, last_fired: date | None) -> bool:
    if last_fired is not None and last_fired >= now.date():
        return False
    return now.time() >= digest_time


def build_digest_text(
    store: BrainStore, brain_root: Path, events: list[CalendarEvent], today: date
) -> str:
    plate = build_plate(store, brain_root, events, today)
    summary = (
        f"{len(plate.overdue)} overdue, {len(plate.due_today)} due today, "
        f"{len(plate.events)} events"
    )
    highlights = (
        [task.text for _, _, task in plate.overdue[:3]]
        + [task.text for _, _, task in plate.due_today[:3]]
        + [f"{event.start:%H:%M} {event.title}" for event in plate.events[:3]]
    )
    if not highlights:
        return summary
    return summary + " — " + "; ".join(highlights)


def _applescript_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def send_notification(title: str, body: str) -> None:
    script = (
        f"display notification {_applescript_string(body)} "
        f"with title {_applescript_string(title)}"
    )
    subprocess.run(["osascript", "-e", script], check=True, capture_output=True)
