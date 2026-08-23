from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

CATEGORIES: tuple[str, ...] = ("personal", "work", "freelance")

# Defer-chip targets (panel task-row buttons: "roll to today/tomorrow/Saturday").
DEFER_TARGETS: tuple[str, ...] = ("today", "tomorrow", "saturday")
_SATURDAY = 5  # date.weekday(): Monday=0 ... Sunday=6

_LINE_RE = re.compile(r"^- \[( |x)\] (.+)$")
_DUE_RE = re.compile(r"!(\d{4}-\d{2}-\d{2})")
_CLIENT_RE = re.compile(r"@([\w-]+)")
_TAG_RE = re.compile(r"#([\w-]+)")


@dataclass
class Task:
    text: str
    done: bool = False
    due: date | None = None
    clients: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)


def parse_line(line: str) -> Task | None:
    m = _LINE_RE.match(line.strip())
    if not m:
        return None
    body = m.group(2)
    due_m = _DUE_RE.search(body)
    text = _TAG_RE.sub("", _CLIENT_RE.sub("", _DUE_RE.sub("", body)))
    return Task(
        text=re.sub(r"\s+", " ", text).strip(),
        done=m.group(1) == "x",
        due=date.fromisoformat(due_m.group(1)) if due_m else None,
        clients=_CLIENT_RE.findall(body),
        tags=_TAG_RE.findall(body),
    )


def to_line(task: Task) -> str:
    parts = [f"- [{'x' if task.done else ' '}] {task.text}"]
    if task.due:
        parts.append(f"!{task.due.isoformat()}")
    parts.extend(f"@{c}" for c in task.clients)
    parts.extend(f"#{t}" for t in task.tags)
    return " ".join(parts)


def resolve_defer_date(when: str, today: date) -> date:
    """Resolve a defer-chip target ('today'/'tomorrow'/'saturday') to a
    concrete date relative to `today`. Saturday always means the *next*
    Saturday — if today already is one, that rolls a full week out rather
    than being a no-op indistinguishable from "today". Raises ValueError on
    an unknown target (chip payloads are UI-controlled, but never trust a
    postMessage body blindly)."""
    if when == "today":
        return today
    if when == "tomorrow":
        return today + timedelta(days=1)
    if when == "saturday":
        days_ahead = (_SATURDAY - today.weekday()) % 7
        return today + timedelta(days=days_ahead or 7)
    raise ValueError(f"unknown defer target: {when!r} (expected one of {DEFER_TARGETS})")
