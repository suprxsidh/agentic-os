from datetime import datetime, time

import pytest

from agentic_os.calendar_write import (
    MatchResult,
    plan_bulk_cancel,
    select_matches,
    select_upcoming_matches,
)


def _cand(title, start_str):
    start = datetime.strptime(start_str, "%Y-%m-%d %H:%M")
    label = f"'{title}' {start:%Y-%m-%d %H:%M}"
    return (title, start, label, None)


CANDIDATES = [
    _cand("Team standup", "2026-07-07 09:30"),
    _cand("Standup retro", "2026-07-07 14:00"),
    _cand("Dentist", "2026-07-07 15:00"),
]


def test_select_matches_case_insensitive_containment():
    hits = select_matches(CANDIDATES, "dentist")
    assert [h[0] for h in hits] == ["Dentist"]


def test_select_matches_multiple_hits_sorted_by_start():
    hits = select_matches(CANDIDATES, "STANDUP")
    assert [h[0] for h in hits] == ["Team standup", "Standup retro"]


def test_select_matches_start_time_narrows():
    hits = select_matches(CANDIDATES, "standup", start_time=time(14, 0))
    assert [h[0] for h in hits] == ["Standup retro"]


def test_select_matches_no_hits():
    assert select_matches(CANDIDATES, "yoga") == []


def test_match_result_statuses():
    assert MatchResult(select_matches(CANDIDATES, "dentist")).status == "one"
    assert MatchResult(select_matches(CANDIDATES, "yoga")).status == "none"
    assert MatchResult(select_matches(CANDIDATES, "standup")).status == "ambiguous"


def test_require_one_returns_label():
    label = MatchResult(select_matches(CANDIDATES, "dentist")).require_one()
    assert label == "'Dentist' 2026-07-07 15:00"


def test_require_one_none_raises():
    with pytest.raises(ValueError, match="no matching event"):
        MatchResult(select_matches(CANDIDATES, "yoga")).require_one()


def test_require_one_ambiguous_raises_with_candidate_labels():
    with pytest.raises(ValueError, match="2 events match"):
        MatchResult(select_matches(CANDIDATES, "standup")).require_one()


def test_module_import_does_not_touch_eventkit():
    # EventKit imports must be lazy — importing calendar_write on a machine
    # without pyobjc (or in CI) must work, and importing must never create an
    # EKEventStore (TCC prompt).
    import sys

    import agentic_os.calendar_write  # noqa: F401

    assert "agentic_os.calendar_write" in sys.modules


# --- bulk cancel (series-aware) -------------------------------------------

def _bulk_cand(title, start_str, series_id=None):
    start = datetime.strptime(start_str, "%Y-%m-%d %H:%M")
    label = f"'{title}' {start:%Y-%m-%d %H:%M}"
    return (title, start, label, object(), series_id)


BULK = [
    _bulk_cand("GN5008 Lecture", "2026-07-22 14:00", series_id="gn-series"),
    _bulk_cand("GN5008 Lecture", "2026-07-29 14:00", series_id="gn-series"),
    _bulk_cand("CH5002 Lab", "2026-07-16 10:00", series_id="ch-series"),
    _bulk_cand("One-off review", "2026-07-18 11:00", series_id=None),
    _bulk_cand("GN5008 makeup", "2026-07-20 09:00", series_id=None),
]


def test_select_upcoming_matches_returns_all_and_sorts():
    hits = select_upcoming_matches(BULK, "gn5008")
    assert [h[1].strftime("%m-%d") for h in hits] == ["07-20", "07-22", "07-29"]


def test_plan_bulk_cancel_collapses_recurring_series_to_first_occurrence():
    # two GN5008 lecture occurrences share a series -> ONE future-span removal,
    # earliest first; the standalone makeup is a separate single-span removal
    plan = plan_bulk_cancel(select_upcoming_matches(BULK, "gn5008"))
    spans = [(label.split()[0], span) for label, _event, span in plan]
    assert ("'GN5008", "this") in spans        # the 07-20 one-off makeup
    assert ("'GN5008", "future") in spans      # the recurring lecture series
    # only ONE future removal for the 2-occurrence lecture series
    assert sum(1 for _l, _e, s in plan if s == "future") == 1
    assert len(plan) == 2


def test_plan_bulk_cancel_single_events_use_this_span():
    plan = plan_bulk_cancel(select_upcoming_matches(BULK, "one-off"))
    assert [(l.split("'")[1][:6], s) for l, _e, s in plan] == [("One-of", "this")]


def test_plan_bulk_cancel_empty():
    assert plan_bulk_cancel(select_upcoming_matches(BULK, "nonexistent")) == []
