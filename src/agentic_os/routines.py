"""Kai routines: gating logic for the "office morning" routine.
Pure functions plus tiny file I/O. Learned office MACs and the journal live in
~/brain (portable Kai mind); per-day flags (ran/cancelled) live in state_dir."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from .office import normalize_token

STATE_FILE = "routines_state.json"


@dataclass(frozen=True)
class Decision:
    run: bool
    reason: str


def is_workday(now: datetime) -> bool:
    return now.weekday() < 5


def at_office(current: dict[str, str], known: set[str]) -> bool:
    return any(m in known for m in current.values())


def marker_says_today(text: str | None, today: date) -> bool:
    return bool(text) and text.strip() == today.isoformat()


def decide(now: datetime, at_office: bool, marker: str | None, state: dict) -> Decision:
    today = now.date()
    if not is_workday(now):
        return Decision(False, "not-workday")
    if not at_office:
        return Decision(False, "not-office")
    if marker_says_today(marker, today):
        return Decision(False, "marker-today")
    if state.get("ran") == today.isoformat():
        return Decision(False, "ran-today")
    if state.get("cancelled") == today.isoformat():
        return Decision(False, "cancelled-today")
    return Decision(True, "go")


def load_state(state_dir: Path) -> dict:
    try:
        data = json.loads((state_dir / STATE_FILE).read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def mark(state_dir: Path, key: str, day: date) -> None:
    state = load_state(state_dir)
    state[key] = day.isoformat()
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / STATE_FILE).write_text(json.dumps(state))


def _office_path(brain_root: Path) -> Path:
    return brain_root / "kai" / "office-macs.txt"


def load_office_macs(brain_root: Path) -> set[str]:
    try:
        lines = _office_path(brain_root).read_text().splitlines()
    except OSError:
        return set()
    return {m for ln in lines if (m := normalize_token(ln.split("#")[0].strip()))}


def learn_office(brain_root: Path, current: dict[str, str]) -> set[str]:
    known = load_office_macs(brain_root)
    new = {normalize_token(m) for m in current.values()} - {None} - known
    if new:
        path = _office_path(brain_root)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            for mac in sorted(new):
                f.write(f"{mac}  # office gateway, learned {date.today().isoformat()}\n")
    return known | new


def journal(brain_root: Path, now: datetime, line: str) -> None:
    path = brain_root / "kai" / "journal" / f"{now.date().isoformat()}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(f"# {now.date().isoformat()} ({now:%A})\n")
    with path.open("a") as f:
        f.write(f"- {now:%H:%M} {line}\n")
