"""Smart-reminder delivery: pick due nudges, write the line, banner, buzz.

Spec: docs/superpowers/specs/2026-11-28-smart-reminders-design.md (block N4).
No clock reads: every function takes `now`. Side effects (model, phone card,
banner, ntfy) are injected so tests run with stubs. The tick call is N5, the
phone card is N6, the ntfy text allowlist is N9.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from . import nudge_plan, nudges

MAX_LINE_CHARS = 120
IGNORED_BUZZ_AT = 2
NUDGE_TEXT = "Kai has a reminder"  # fixed ntfy text; never carries task words
BANNER_TITLE = "Kai reminder"
KIND_NUDGE = "nudge"
KIND_OVERDUE = "nudge_overdue"

_SYSTEM = (
    "You write one short reminder line for a person's own task. "
    "Say the single next step to take. Plain words. One line, "
    f"{MAX_LINE_CHARS} characters at most. No quotes, no greeting, no days-left count."
)


@dataclass
class Pick:
    id: str
    row: dict
    kind: str  # nudge | nudge_overdue
    days_left: int  # negative once the deadline has passed
    text: str = ""  # task line text, may be empty


def _sent_days(row: dict) -> list[date]:
    out: list[date] = []
    for entry in row.get("sent", []) or []:
        try:
            out.append(date.fromisoformat(str(entry.get("date"))))
        except (TypeError, ValueError):
            continue
    return out


def _sent_on(rows: dict[str, dict], day: date) -> int:
    return sum(1 for r in rows.values() for d in _sent_days(r) if d == day)


def _parse(text) -> date | None:
    try:
        return date.fromisoformat(str(text))
    except (TypeError, ValueError):
        return None


def _is_due(row: dict, today: date, settings: dict) -> str | None:
    """Return kind when this row owes a nudge today, else None."""
    snooze = _parse(row.get("snooze_until"))
    if snooze is not None and snooze > today:
        return None
    start = _parse(row.get("start")) or today
    deadline = _parse(row.get("deadline"))
    sent = _sent_days(row)
    last = max(sent) if sent else None
    if last == today:
        return None  # one nudge per task per day
    if deadline is not None and deadline < today:
        if last is None or last <= deadline:
            return KIND_OVERDUE
        # after the overdue card: undated cadence, counted from the last card
        dates = nudge_plan.plan(last, None, settings=settings)
        return KIND_NUDGE if dates and dates[0] <= today else None
    dates = nudge_plan.plan(start, deadline, row.get("effort", "M"), settings)
    # missed nudges merge into one: any plan date reached and newer than the last card
    owed = [d for d in dates if d <= today and (last is None or d > last)]
    return KIND_NUDGE if owed else None


def pick(brain: Path, now: datetime, settings: dict | None = None) -> list[Pick]:
    """Due nudges, nearest deadline first, capped by `max_per_day` minus today's sends.

    Empty outside allowed hours (day hours, quiet window)."""
    settings = settings if settings is not None else nudges.load_settings(brain)
    if not nudge_plan.is_allowed(now, settings):
        return []
    today = now.date()
    rows = nudges.active(brain)
    room = int(settings.get("max_per_day", 2)) - _sent_on(nudges.load_all(brain), today)
    if room <= 0:
        return []
    due: list[Pick] = []
    for nid, row in rows.items():
        kind = _is_due(row, today, settings)
        if kind is None:
            continue
        deadline = _parse(row.get("deadline"))
        left = (deadline - today).days if deadline else 0
        found = nudges._find_line(brain, nid, row.get("file"))
        text = found.task.text if found is not None else ""
        due.append(Pick(nid, row, kind, left, text))
    due.sort(key=lambda p: (_parse(p.row.get("deadline")) or date.max, p.id))
    return due[:room]


def _days_left_text(p: Pick) -> str:
    n = p.days_left
    if p.kind == KIND_OVERDUE:
        late = -n
        return f"{late} day{'s' if late != 1 else ''} late"
    if not p.row.get("deadline"):
        return ""
    if n == 0:
        return "due today"
    return f"{n} day{'s' if n != 1 else ''} left"


def write_line(p: Pick, chain, *, private: bool = False) -> str:
    """One next-step line plus the days-left tag. Model failure or `private`
    (work tasks never reach a provider) falls back to `first_step`."""
    step = str(p.row.get("first_step") or "").strip()
    fallback = step or str(p.row.get("fuzzy") or "").strip() or p.text.strip() or "Check this task."
    line = ""
    if not private and chain is not None:
        user = (
            f"Task: {p.text}\nHis words: {p.row.get('fuzzy', '')}\n"
            f"First step he noted: {step}\nWrite the reminder line."
        )
        try:
            from .providers import ChatMessage

            reply = str(chain.complete("cheap", _SYSTEM, [ChatMessage("user", user)]) or "")
            first = next((ln.strip() for ln in reply.splitlines() if ln.strip()), "")
            line = first.strip("\"' ")
        except Exception:  # any provider failure degrades to the stored step
            line = ""
    line = (line or fallback)[:MAX_LINE_CHARS].rstrip()
    tag = _days_left_text(p)
    return f"{line} ({tag})" if tag else line


def banner(text: str, *, present: bool, notify: Callable[[str, str], None]) -> bool:
    """Mac banner only when he is present. True when shown."""
    if not present:
        return False
    try:
        notify(BANNER_TITLE, text)
    except Exception:
        return False
    return True


def buzz(brain: Path, nudge_id: str, today: date, alert: Callable[[str], bool]) -> bool:
    """Phone buzz: after 2 ignored in a row, once a day at most. Fixed text only."""
    row = nudges.get(brain, nudge_id)
    if row is None or int(row.get("ignored_run", 0)) < IGNORED_BUZZ_AT:
        return False
    rows = nudges.load_all(brain)
    if any(r.get("last_buzz") == today.isoformat() for r in rows.values()):
        return False  # once a day across all nudges
    try:
        sent = bool(alert(NUDGE_TEXT))
    except Exception:
        return False
    if sent:
        nudges._update(brain, nudge_id, lambda r: r.__setitem__("last_buzz", today.isoformat()))
    return sent


@dataclass
class Sent:
    id: str
    kind: str
    line: str
    card: str
    banner: bool
    buzzed: bool


def send_due(
    brain: Path,
    now: datetime,
    chain=None,
    *,
    send_card: Callable[[str, str, str], str | None] | None = None,
    notify: Callable[[str, str], None] | None = None,
    present: Callable[[], bool] | None = None,
    alert: Callable[[str], bool] | None = None,
) -> list[Sent]:
    """Send every due nudge. `send_card(kind, id, line)` returns a card id
    (N6 supplies it); without it a local id is used. Never raises on a
    single nudge failing."""
    today = now.date()
    out: list[Sent] = []
    for p in pick(brain, now):
        try:
            private = p.row.get("file") == "work"
            line = write_line(p, chain, private=private)
            card = None
            if send_card is not None:
                card = send_card(p.kind, p.id, line)
            card = card or f"{p.kind}-{p.id}-{today.isoformat()}"
            nudges.record_sent(brain, p.id, today, card)
            nudges.count_ignored(brain, p.id)
            shown = banner(
                line,
                present=bool(present()) if present is not None else False,
                notify=notify or (lambda t, b: None),
            )
            buzzed = buzz(brain, p.id, today, alert) if alert is not None else False
            out.append(Sent(p.id, p.kind, line, card, shown, buzzed))
        except Exception as exc:  # one bad row must not block the rest
            print(f"nudge_send: {p.id} failed: {type(exc).__name__}", flush=True)
    return out
