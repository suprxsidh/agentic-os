"""Smart-reminder store: `~/brain/kai/nudges.json` plus sync with task lines.

Spec: docs/superpowers/specs/2026-11-28-smart-reminders-design.md (block N2).
A nudge row is keyed by an id. The task line in `~/brain/tasks/<file>.md`
carries the same id as a plain tag, `#nudge-<4 hex>`. No clock reads here:
every function that needs a date takes `today`.
"""
from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .brain import BrainStore, _atomic_write
from .task_model import CATEGORIES, Task, parse_line, to_line

TAG_PREFIX = "nudge-"
STATES = ("active", "done", "dropped")
EFFORTS = ("S", "M", "L")

DEFAULT_SETTINGS: dict = {
    "day_start": "09:00",
    "day_end": "23:30",
    "quiet": [{"days": ["mon", "tue", "wed", "thu", "fri"], "from": "11:00", "to": "17:00"}],
    "max_per_day": 2,
    "undated_gaps": [3, 4],
    "max_gap": {"S": 14, "M": 10, "L": 7},
}


def _store_path(brain: Path) -> Path:
    return Path(brain) / "kai" / "nudges.json"


def _settings_path(brain: Path) -> Path:
    return Path(brain) / "kai" / "nudge_settings.json"


def load_settings(brain: Path) -> dict:
    """Defaults, overridden key by key by `nudge_settings.json`. Bad file = defaults."""
    out = json.loads(json.dumps(DEFAULT_SETTINGS))
    try:
        data = json.loads(_settings_path(brain).read_text())
    except (OSError, ValueError):
        return out
    if isinstance(data, dict):
        for key in out:
            if key in data:
                out[key] = data[key]
    return out


def load_all(brain: Path) -> dict[str, dict]:
    """All rows, key = id. A missing or broken file reads as empty."""
    try:
        data = json.loads(_store_path(brain).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)}


def save_all(brain: Path, rows: dict[str, dict]) -> None:
    p = _store_path(brain)
    p.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(p, json.dumps(rows, indent=2, sort_keys=True) + "\n")


def get(brain: Path, nudge_id: str) -> dict | None:
    return load_all(brain).get(nudge_id)


def new_id(existing: set[str] | dict) -> str:
    """4 hex characters, not in `existing`."""
    taken = set(existing)
    while True:
        nid = secrets.token_hex(2)
        if nid not in taken:
            return nid


def tag_for(nudge_id: str) -> str:
    return f"{TAG_PREFIX}{nudge_id}"


def id_from_tags(tags: list[str]) -> str | None:
    for t in tags:
        if t.startswith(TAG_PREFIX) and len(t) > len(TAG_PREFIX):
            return t[len(TAG_PREFIX):]
    return None


def add(
    brain: Path,
    *,
    text: str,
    deadline: date,
    today: date,
    category: str = "personal",
    fuzzy: str = "",
    effort: str = "M",
    first_step: str = "",
    extra_tags: list[str] | None = None,
) -> tuple[str, dict]:
    """Write the tagged task line and the store row. Returns (id, row)."""
    if category not in CATEGORIES:
        raise ValueError(f"unknown category: {category!r}")
    if effort not in EFFORTS:
        raise ValueError(f"unknown effort: {effort!r}")
    rows = load_all(brain)
    nid = new_id(rows)
    tags = [t for t in (extra_tags or []) if t != tag_for(nid)] + [tag_for(nid)]
    BrainStore(Path(brain)).add(
        Task(text=text, due=deadline, tags=tags), category
    )
    row = {
        "file": category,
        "start": today.isoformat(),
        "deadline": deadline.isoformat(),
        "fuzzy": fuzzy,
        "effort": effort,
        "first_step": first_step,
        "sent": [],
        "ignored_run": 0,
        "snooze_until": None,
        "state": "active",
    }
    rows[nid] = row
    save_all(brain, rows)
    return nid, row


@dataclass
class _Found:
    category: str
    line_index: int
    task: Task


def _task_path(brain: Path, category: str) -> Path:
    return Path(brain) / "tasks" / f"{category}.md"


def _find_line(brain: Path, nudge_id: str, prefer: str | None) -> _Found | None:
    """Find the task line by tag. Tries the row's file first, then the others."""
    order = ([prefer] if prefer in CATEGORIES else []) + [
        c for c in CATEGORIES if c != prefer
    ]
    want = tag_for(nudge_id)
    for cat in order:
        try:
            lines = _task_path(brain, cat).read_text().splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines):
            task = parse_line(line)
            if task is not None and want in task.tags:
                return _Found(cat, i, task)
    return None


def _rewrite_line(brain: Path, found: _Found, task: Task) -> None:
    p = _task_path(brain, found.category)
    lines = p.read_text().splitlines()
    lines[found.line_index] = to_line(task)
    _atomic_write(p, "\n".join(lines) + "\n")


def _is_dropped_text(text: str) -> bool:
    return text.startswith("DROPPED (")


@dataclass
class Change:
    id: str
    kind: str  # done | dropped | replan | moved
    detail: str = ""


def sync(brain: Path) -> list[Change]:
    """Read task lines and update active rows. Safe to run every tick.

    - line `[x]` -> state done (or dropped, if the text starts `DROPPED (`)
    - line gone, or tag removed -> dropped
    - new `!date` -> deadline updated, `replan` reported
    - line moved to another file -> `file` updated
    """
    rows = load_all(brain)
    changes: list[Change] = []
    dirty = False
    for nid, row in rows.items():
        if row.get("state", "active") != "active":
            continue
        found = _find_line(brain, nid, row.get("file"))
        if found is None:
            row["state"] = "dropped"
            changes.append(Change(nid, "dropped", "line gone"))
            dirty = True
            continue
        if found.category != row.get("file"):
            row["file"] = found.category
            changes.append(Change(nid, "moved", found.category))
            dirty = True
        if found.task.done:
            if _is_dropped_text(found.task.text):
                row["state"] = "dropped"
                changes.append(Change(nid, "dropped", "marked dropped"))
            else:
                row["state"] = "done"
                changes.append(Change(nid, "done"))
            dirty = True
            continue
        due = found.task.due
        if due is None:
            row["state"] = "dropped"
            changes.append(Change(nid, "dropped", "no date"))
            dirty = True
        elif due.isoformat() != row.get("deadline"):
            row["deadline"] = due.isoformat()
            row["snooze_until"] = None
            changes.append(Change(nid, "replan", due.isoformat()))
            dirty = True
    if dirty:
        save_all(brain, rows)
    return changes


def _update(brain: Path, nudge_id: str, fn) -> dict:
    rows = load_all(brain)
    if nudge_id not in rows:
        raise KeyError(nudge_id)
    fn(rows[nudge_id])
    save_all(brain, rows)
    return rows[nudge_id]


def record_sent(brain: Path, nudge_id: str, day: date, card: str) -> dict:
    """Log a sent nudge. `answer` stays None until a tap."""
    def f(row: dict) -> None:
        row.setdefault("sent", []).append(
            {"date": day.isoformat(), "card": card, "answer": None}
        )
    return _update(brain, nudge_id, f)


def count_ignored(brain: Path, nudge_id: str) -> int:
    """Set `ignored_run` from the sent list: unanswered cards at the end,
    not counting the newest one (it may still be in flight)."""
    def f(row: dict) -> None:
        sent = row.get("sent", [])
        run = 0
        for entry in reversed(sent[:-1]):
            if entry.get("answer") is None:
                run += 1
            else:
                break
        row["ignored_run"] = run
    return _update(brain, nudge_id, f)["ignored_run"]


def answer_card(
    brain: Path, nudge_id: str, card: str, answer: str, today: date, now_hour: int = 0
) -> dict:
    """Apply a tap: done, snooze, or drop. Any tap resets `ignored_run`.

    Snooze: 3 or more days left = 1 day later. Else 3 hours later is the
    caller's job (a date cannot hold hours), so we store the same day and
    `snooze_hours`. Never past the deadline.
    """
    if answer not in ("done", "snooze", "drop"):
        raise ValueError(f"unknown answer: {answer!r}")

    def f(row: dict) -> None:
        for entry in row.get("sent", []):
            if entry.get("card") == card:
                entry["answer"] = answer
                break
        row["ignored_run"] = 0

    row = _update(brain, nudge_id, f)
    if answer == "done":
        return mark_done(brain, nudge_id)
    if answer == "drop":
        return mark_dropped(brain, nudge_id, today)
    return snooze(brain, nudge_id, today)


def snooze(brain: Path, nudge_id: str, today: date) -> dict:
    def f(row: dict) -> None:
        deadline = date.fromisoformat(row["deadline"])
        left = (deadline - today).days
        if left >= 3:
            until = date.fromordinal(today.toordinal() + 1)
            row["snooze_hours"] = 0
        else:
            until = today
            row["snooze_hours"] = 3
        row["snooze_until"] = min(until, deadline).isoformat()
    return _update(brain, nudge_id, f)


def mark_done(brain: Path, nudge_id: str) -> dict:
    row = get(brain, nudge_id)
    if row is None:
        raise KeyError(nudge_id)
    found = _find_line(brain, nudge_id, row.get("file"))
    if found is not None:
        found.task.done = True
        _rewrite_line(brain, found, found.task)
    return _update(brain, nudge_id, lambda r: r.__setitem__("state", "done"))


def mark_dropped(brain: Path, nudge_id: str, today: date) -> dict:
    row = get(brain, nudge_id)
    if row is None:
        raise KeyError(nudge_id)
    found = _find_line(brain, nudge_id, row.get("file"))
    if found is not None:
        task = found.task
        if not _is_dropped_text(task.text):
            task.text = f"DROPPED ({today.isoformat()}, not needed) {task.text}"
        task.done = True
        _rewrite_line(brain, found, task)
    return _update(brain, nudge_id, lambda r: r.__setitem__("state", "dropped"))


def active(brain: Path) -> dict[str, dict]:
    return {k: v for k, v in load_all(brain).items() if v.get("state") == "active"}
