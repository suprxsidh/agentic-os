# src/agentic_os/calendar_write.py
"""EventKit write layer — mirror of calendar_source.py's shape.

Uses the modern requestFullAccessToEventsWithCompletion_ API (macOS 14+).
Matching never guesses: zero or multiple candidates raise ValueError and the
caller surfaces it. All EventKit imports are inside functions so this module
imports without the `ui` extra and never triggers a TCC prompt at import time.
All datetimes are naive local, consistent with calendar_source.py.
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

_ACCESS_TIMEOUT = 30.0


class CalendarWriteDenied(Exception):
    """Raised when full calendar access was denied or not determined in time."""


# --- pure matching (pytest-covered) --------------------------------------

# candidate tuple: (title, start datetime, human label, payload)
# payload is the EKEvent in production, anything in tests.


def select_matches(
    candidates: list[tuple], title: str, start_time: time | None = None
) -> list[tuple]:
    """Case-insensitive title containment, optionally narrowed by start time."""
    needle = title.strip().lower()
    hits = [c for c in candidates if needle in c[0].lower()]
    if start_time is not None:
        hits = [c for c in hits if c[1].time() == start_time]
    return sorted(hits, key=lambda c: c[1])


def select_upcoming_matches(candidates: list[tuple], title: str) -> list[tuple]:
    """All candidates whose title contains `title` (case-insensitive), earliest first.

    Bulk counterpart to select_matches: no start-time narrowing, and it returns
    every match rather than requiring exactly one.
    """
    needle = title.strip().lower()
    hits = [c for c in candidates if needle in c[0].lower()]
    return sorted(hits, key=lambda c: c[1])


def plan_bulk_cancel(matches: list[tuple]) -> list[tuple]:
    """Decide what to remove from a set of upcoming matches — pure, so testable.

    Each match is (title, start, label, event, series_id). For a recurring
    series only the first (earliest) future occurrence is acted on, with span
    "future" (EKSpanFutureEvents) so that occurrence and every later one go
    while past occurrences are preserved. Non-recurring events (series_id None)
    are removed individually with span "this". Returns (label, event, span).
    """
    planned: list[tuple] = []
    seen_series: set = set()
    for _title, _start, label, event, series_id in matches:
        if series_id is not None:
            if series_id in seen_series:
                continue
            seen_series.add(series_id)
            planned.append((label, event, "future"))
        else:
            planned.append((label, event, "this"))
    return planned


@dataclass
class MatchResult:
    candidates: list[tuple]

    @property
    def status(self) -> str:
        if len(self.candidates) == 1:
            return "one"
        return "none" if not self.candidates else "ambiguous"

    def require_one(self) -> str:
        """Label of the single match; raises ValueError otherwise — never guess."""
        if self.status == "one":
            return self.candidates[0][2]
        if self.status == "none":
            raise ValueError("no matching event")
        labels = ", ".join(c[2] for c in self.candidates)
        raise ValueError(f"{len(self.candidates)} events match — which one? {labels}")


# --- EventKit boundary (manual-smoke-covered) -----------------------------


def _request_full_access(store, timeout: float) -> bool:
    result = {"granted": False}
    done = threading.Event()

    def handler(granted, error):
        result["granted"] = bool(granted)
        done.set()

    store.requestFullAccessToEventsWithCompletion_(handler)
    done.wait(timeout=timeout)
    return result["granted"]


def _writable_store(timeout: float = _ACCESS_TIMEOUT):
    from EventKit import EKEventStore

    store = EKEventStore.alloc().init()
    if not _request_full_access(store, timeout):
        raise CalendarWriteDenied()
    return store


def _resolve_calendar(store, calendar_name: str | None):
    from EventKit import EKEntityTypeEvent

    name = calendar_name or os.environ.get("DEFAULT_CALENDAR")
    if not name:
        return store.defaultCalendarForNewEvents()
    for cal in store.calendarsForEntityType_(EKEntityTypeEvent):
        if cal.title().lower() == name.strip().lower():
            return cal
    raise ValueError(f"no calendar named {name!r}")


def _ns_date(dt: datetime):
    from Foundation import NSDate

    return NSDate.dateWithTimeIntervalSince1970_(dt.timestamp())


def _candidates_on(store, on_date: date) -> list[tuple]:
    start = datetime.combine(on_date, datetime.min.time())
    end = start + timedelta(days=1)
    predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
        _ns_date(start), _ns_date(end), None
    )
    out = []
    for e in store.eventsMatchingPredicate_(predicate):
        e_title = e.title() or "(untitled)"
        e_start = datetime.fromtimestamp(e.startDate().timeIntervalSince1970())
        label = f"'{e_title}' {e_start:%Y-%m-%d %H:%M} ({e.calendar().title()})"
        out.append((e_title, e_start, label, e))
    return out


def _candidates_in_range(store, from_dt: datetime, days: int) -> list[tuple]:
    """Events overlapping [from_dt, from_dt + days), each as a bulk-cancel tuple
    (title, start, label, event, series_id) where series_id identifies a
    recurring series (None for one-off events)."""
    end = from_dt + timedelta(days=days)
    predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
        _ns_date(from_dt), _ns_date(end), None
    )
    out = []
    for e in store.eventsMatchingPredicate_(predicate):
        e_title = e.title() or "(untitled)"
        e_start = datetime.fromtimestamp(e.startDate().timeIntervalSince1970())
        label = f"'{e_title}' {e_start:%Y-%m-%d %H:%M} ({e.calendar().title()})"
        series_id = e.calendarItemIdentifier() if e.hasRecurrenceRules() else None
        out.append((e_title, e_start, label, e, series_id))
    return out


def find_upcoming_events(title: str, from_dt: datetime, days: int = 400) -> list[tuple]:
    """Preview the bulk-cancel plan for the confirm strip, without deleting."""
    store = _writable_store()
    matches = select_upcoming_matches(_candidates_in_range(store, from_dt, days), title)
    return plan_bulk_cancel(matches)


def cancel_upcoming_events(title: str, from_dt: datetime, days: int = 400) -> list[str]:
    """Remove every upcoming event whose title contains `title` — recurring
    series via EKSpanFutureEvents (one call kills all future occurrences),
    one-offs individually. Returns the labels removed."""
    from EventKit import EKSpanFutureEvents, EKSpanThisEvent

    store = _writable_store()
    matches = select_upcoming_matches(_candidates_in_range(store, from_dt, days), title)
    planned = plan_bulk_cancel(matches)
    if not planned:
        raise ValueError(f"no upcoming events matching {title!r}")
    removed: list[str] = []
    for label, event, span in planned:
        ek_span = EKSpanFutureEvents if span == "future" else EKSpanThisEvent
        ok, error = store.removeEvent_span_error_(event, ek_span, None)
        if not ok:
            raise ValueError(f"calendar delete failed for {label}: {error}")
        removed.append(label)
    return removed


def _save(store, event) -> None:
    from EventKit import EKSpanThisEvent

    ok, error = store.saveEvent_span_error_(event, EKSpanThisEvent, None)
    if not ok:
        raise ValueError(f"calendar save failed: {error}")


def create_event(
    title: str, start: datetime, end: datetime, calendar_name: str | None = None
) -> str:
    from EventKit import EKEvent

    store = _writable_store()
    cal = _resolve_calendar(store, calendar_name)
    event = EKEvent.eventWithEventStore_(store)
    event.setTitle_(title)
    event.setStartDate_(_ns_date(start))
    event.setEndDate_(_ns_date(end))
    event.setCalendar_(cal)
    _save(store, event)
    return f"created: {title} {start:%a %Y-%m-%d %H:%M}–{end:%H:%M} ({cal.title()})"


def find_event(title: str, on_date: date, start_time: time | None = None) -> MatchResult:
    store = _writable_store()
    return MatchResult(select_matches(_candidates_on(store, on_date), title, start_time))


def update_event(
    title: str,
    on_date: date,
    *,
    start_time: time | None = None,
    new_title: str | None = None,
    new_start: datetime | None = None,
    new_end: datetime | None = None,
) -> str:
    store = _writable_store()
    match = MatchResult(select_matches(_candidates_on(store, on_date), title, start_time))
    label = match.require_one()
    _, _, _, event = match.candidates[0]
    old_start = datetime.fromtimestamp(event.startDate().timeIntervalSince1970())
    old_end = datetime.fromtimestamp(event.endDate().timeIntervalSince1970())
    if new_title is not None:
        event.setTitle_(new_title)
    if new_start is not None:
        event.setStartDate_(_ns_date(new_start))
        if new_end is None:  # moving an event keeps its duration
            event.setEndDate_(_ns_date(new_start + (old_end - old_start)))
    if new_end is not None:
        event.setEndDate_(_ns_date(new_end))
    _save(store, event)
    changes = []
    if new_title is not None:
        changes.append(f"renamed to '{new_title}'")
    if new_start is not None:
        changes.append(f"moved to {new_start:%Y-%m-%d %H:%M}")
    if new_end is not None:
        changes.append(f"ends {new_end:%H:%M}")
    return f"updated {label}: " + ", ".join(changes)


def delete_event(title: str, on_date: date, start_time: time | None = None) -> str:
    from EventKit import EKSpanThisEvent

    store = _writable_store()
    match = MatchResult(select_matches(_candidates_on(store, on_date), title, start_time))
    label = match.require_one()
    _, _, _, event = match.candidates[0]
    ok, error = store.removeEvent_span_error_(event, EKSpanThisEvent, None)
    if not ok:
        raise ValueError(f"calendar delete failed: {error}")
    return f"deleted {label}"
