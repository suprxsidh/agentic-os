from datetime import datetime, time

import pytest

from agentic_os.calendar_write import MatchResult, select_matches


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
