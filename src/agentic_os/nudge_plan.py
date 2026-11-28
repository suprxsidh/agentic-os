"""Smart-reminder schedule: pure functions, no model, no clock reads.

Spec: docs/superpowers/specs/2026-11-28-smart-reminders-design.md (block N1).
All datetimes are naive local time. The caller passes "now" in.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

DEFAULT_SETTINGS: dict = {
    "day_start": "09:00",
    "day_end": "23:30",
    "quiet": [
        {
            "days": ["mon", "tue", "wed", "thu", "fri"],
            "from": "11:00",
            "to": "17:00",
        }
    ],
    "max_per_day": 2,
    "undated_gaps": [3, 4],
    "max_gap": {"S": 14, "M": 10, "L": 7},
}

_DAY_NAMES = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
UNDATED_HORIZON_DAYS = 60


def _setting(settings: dict | None, key: str):
    if settings and key in settings:
        return settings[key]
    return DEFAULT_SETTINGS[key]


def _hm(text: str) -> time:
    hour, minute = text.split(":")
    return time(int(hour), int(minute))


def max_gap(effort: str, settings: dict | None = None) -> int:
    """Longest allowed gap in days between nudges. Unknown effort counts as M."""
    table = _setting(settings, "max_gap")
    if isinstance(table, int):
        return table
    return int(table.get(str(effort).upper(), table.get("M", 10)))


def plan(
    start: date,
    deadline: date | None,
    effort: str = "M",
    settings: dict | None = None,
    horizon_days: int = UNDATED_HORIZON_DAYS,
) -> list[date]:
    """Nudge dates, oldest first.

    Dated: a nudge where days-left = d0 // 2**k (k = 1, 2, ... down to 0),
    then gaps over the max gap get a fill nudge at start-of-gap + G.
    Undated: gaps cycle through `undated_gaps`, up to `horizon_days`.
    A deadline before start gives an empty list.
    """
    if deadline is None:
        gaps = [int(g) for g in _setting(settings, "undated_gaps")] or [3, 4]
        out: list[date] = []
        offset, i = 0, 0
        while True:
            offset += gaps[i % len(gaps)]
            if offset > horizon_days:
                break
            out.append(start + timedelta(days=offset))
            i += 1
        return out

    d0 = (deadline - start).days
    if d0 < 0:
        return []
    left_values: set[int] = {0}
    k = 1
    while d0 // (2**k) > 0:
        left_values.add(d0 // (2**k))
        k += 1
    days = {deadline - timedelta(days=n) for n in left_values}
    limit = max_gap(effort, settings)
    ordered = sorted(days)
    filled: list[date] = []
    prev = start
    for day in ordered:
        while (day - prev).days > limit:
            prev = prev + timedelta(days=limit)
            filled.append(prev)
        filled.append(day)
        prev = day
    return sorted(set(filled))


def is_quiet(moment: datetime, settings: dict | None = None) -> bool:
    """True inside a quiet window (day-of-week + from/to, end exclusive)."""
    name = _DAY_NAMES[moment.weekday()]
    clock = moment.time().replace(second=0, microsecond=0)
    for window in _setting(settings, "quiet"):
        if name in [d.lower() for d in window["days"]]:
            if _hm(window["from"]) <= clock < _hm(window["to"]):
                return True
    return False


def is_allowed(moment: datetime, settings: dict | None = None) -> bool:
    """True when a nudge may go out: inside day hours and not quiet."""
    clock = moment.time().replace(second=0, microsecond=0)
    if clock < _hm(_setting(settings, "day_start")):
        return False
    if clock > _hm(_setting(settings, "day_end")):
        return False
    return not is_quiet(moment, settings)


def next_allowed(moment: datetime, settings: dict | None = None) -> datetime:
    """Earliest allowed minute at or after `moment`."""
    cur = moment.replace(second=0, microsecond=0)
    if cur < moment:
        cur += timedelta(minutes=1)
    # Walk minute by minute; bounded by 8 days so bad settings cannot loop forever.
    for _ in range(8 * 24 * 60):
        if is_allowed(cur, settings):
            return cur
        cur += timedelta(minutes=1)
    return cur


def _last_allowed_on(day: date, settings: dict | None) -> datetime:
    cur = datetime.combine(day, _hm(_setting(settings, "day_end")))
    floor = datetime.combine(day, time(0, 0))
    while cur > floor:
        if is_allowed(cur, settings):
            return cur
        cur -= timedelta(minutes=1)
    return cur


def snooze_until(
    now: datetime,
    deadline: date | None,
    settings: dict | None = None,
) -> datetime:
    """When a snoozed nudge may fire again.

    3+ days left: at least 1 day later. Fewer: 3 hours later. Both land on the
    next allowed minute and never pass the deadline day. No deadline: 1 day.
    """
    if deadline is None:
        return next_allowed(now + timedelta(days=1), settings)
    days_left = (deadline - now.date()).days
    delta = timedelta(days=1) if days_left >= 3 else timedelta(hours=3)
    target = next_allowed(now + delta, settings)
    if target.date() > deadline:
        return _last_allowed_on(deadline, settings)
    return target
