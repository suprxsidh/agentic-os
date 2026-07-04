from __future__ import annotations

import json
from datetime import date, datetime, time
from pathlib import Path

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
