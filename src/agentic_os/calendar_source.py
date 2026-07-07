# src/agentic_os/calendar_source.py
from __future__ import annotations

import threading
from datetime import date, datetime, timedelta

from EventKit import EKEntityTypeEvent, EKEventStore
from Foundation import NSDate

from .calendar_types import CalendarEvent


class CalendarAccessDenied(Exception):
    """Raised when Calendar access was denied or not determined in time."""


def _request_access(store: EKEventStore, timeout: float) -> bool:
    result = {"granted": False}
    done = threading.Event()

    def handler(granted, error):
        result["granted"] = bool(granted)
        done.set()

    store.requestAccessToEntityType_completion_(EKEntityTypeEvent, handler)
    done.wait(timeout=timeout)
    return result["granted"]


def fetch_todays_events(today: date, timeout: float = 30.0) -> list[CalendarEvent]:
    return fetch_events_range(today, days=1, timeout=timeout)


def fetch_events_range(
    start_date: date, days: int, timeout: float = 30.0
) -> list[CalendarEvent]:
    store = EKEventStore.alloc().init()
    if not _request_access(store, timeout):
        raise CalendarAccessDenied()

    start = datetime.combine(start_date, datetime.min.time())
    end = start + timedelta(days=days)
    ns_start = NSDate.dateWithTimeIntervalSince1970_(start.timestamp())
    ns_end = NSDate.dateWithTimeIntervalSince1970_(end.timestamp())

    predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
        ns_start, ns_end, None
    )
    ek_events = store.eventsMatchingPredicate_(predicate)

    return [
        CalendarEvent(
            title=e.title() or "(untitled)",
            start=datetime.fromtimestamp(e.startDate().timeIntervalSince1970()),
            end=datetime.fromtimestamp(e.endDate().timeIntervalSince1970()),
            calendar_name=e.calendar().title(),
        )
        for e in ek_events
    ]
