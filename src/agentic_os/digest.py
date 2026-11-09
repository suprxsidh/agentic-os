from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import date, datetime, time
from pathlib import Path
from urllib.parse import quote

from .applescript import applescript_string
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


_FALLBACK_BINARIES = (
    "/opt/homebrew/bin/terminal-notifier",
    "/usr/local/bin/terminal-notifier",
)
_PROJECT_TITLE = re.compile(r"^Kai: (.+)$")
_warned_missing = False


def _find_terminal_notifier() -> str | None:
    found = shutil.which("terminal-notifier")
    if found:
        return found
    for path in _FALLBACK_BINARIES:
        if os.path.exists(path):
            return path
    return None


def _link_for_title(title: str) -> str:
    match = _PROJECT_TITLE.match(title)
    if match:
        return "kairoom://" + quote(match.group(1), safe="")
    return "kairoom://room"


def notification_command(title: str, body: str) -> list[str] | None:
    binary = _find_terminal_notifier()
    if binary is None:
        return None
    return [binary, "-title", title, "-message", body, "-open", _link_for_title(title)]


def send_notification(title: str, body: str) -> None:
    global _warned_missing
    command = notification_command(title, body)
    if command is not None:
        subprocess.run(command, check=True, capture_output=True, stdin=subprocess.DEVNULL)
        return
    if not _warned_missing:
        _warned_missing = True
        print(
            "digest: terminal-notifier not found, using osascript (banners will not open the app)",
            flush=True,
        )
    script = (
        f"display notification {applescript_string(body)} "
        f"with title {applescript_string(title)}"
    )
    subprocess.run(["osascript", "-e", script], check=True, capture_output=True)
