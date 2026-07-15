from __future__ import annotations

import re
from datetime import date, timedelta

from .task_model import CATEGORIES, Task

_WEEKDAYS = {
    name: i
    for i, name in enumerate(
        ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    )
}


def _next_weekday(today: date, target: int) -> date:
    delta = (target - today.weekday()) % 7
    return today + timedelta(days=delta or 7)


def parse_capture(raw: str, today: date) -> tuple[Task, str]:
    """Deterministically parse a capture string. Returns (task, category)."""
    body = raw.strip()
    due: date | None = None

    iso = re.search(r"!(\d{4}-\d{2}-\d{2})", body)
    if iso:
        due = date.fromisoformat(iso.group(1))
        body = body.replace(iso.group(0), "")
    elif re.search(r"\b(today|tonight)\b", body, re.I):
        due = today
        body = re.sub(r"!?\b(by\s+)?(today|tonight)\b", "", body, flags=re.I)
    elif re.search(r"\btomorrow\b", body, re.I):
        due = today + timedelta(days=1)
        body = re.sub(r"!?\b(by\s+)?tomorrow\b", "", body, flags=re.I)
    else:
        for name, idx in _WEEKDAYS.items():
            if re.search(rf"\b{name}\b", body, re.I):
                due = _next_weekday(today, idx)
                body = re.sub(rf"!?\b(by\s+|on\s+)?{name}\b", "", body, flags=re.I)
                break

    clients = re.findall(r"@([\w-]+)", body)
    tags = re.findall(r"#([\w-]+)", body)
    body = re.sub(r"[@#][\w-]+", "", body)

    category = "personal"
    cat_tags = [t for t in tags if t in CATEGORIES]
    if cat_tags:
        category = cat_tags[0]
        tags = [t for t in tags if t not in CATEGORIES]
    elif clients:
        category = "freelance"

    text = re.sub(r"\s+", " ", body).strip(" ,.")
    return Task(text=text, due=due, clients=clients, tags=tags), category


_CAPTURE_MARKER_RE = re.compile(
    r"!(\d{4}-\d{2}-\d{2}|today|tonight|tomorrow"
    r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b"
    r"|[@#][\w-]+",
    re.I,
)


def looks_like_capture(raw: str) -> bool:
    """True iff the text carries explicit capture grammar: a !date token,
    @client, or #tag. Bare date words don't count — as a router signal they
    would hijack ordinary sentences ("what's on tomorrow")."""
    return bool(_CAPTURE_MARKER_RE.search(raw))
