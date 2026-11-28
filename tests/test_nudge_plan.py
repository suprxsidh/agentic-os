from datetime import date, datetime

from agentic_os import nudge_plan as np_

START = date(2026, 11, 28)  # Saturday


def d(m, day):
    return date(2026, m, day)


def test_spec_example_workout_effort_m():
    got = np_.plan(START, d(12, 31), "M")
    assert got == [d(12, 8), d(12, 15), d(12, 23), d(12, 27), d(12, 29), d(12, 30), d(12, 31)]


def test_spec_example_short():
    assert np_.plan(START, d(12, 1), "M") == [d(11, 30), d(12, 1)]


def test_spec_example_undated():
    got = np_.plan(START, None)
    assert got[:5] == [d(12, 1), d(12, 5), d(12, 8), d(12, 12), d(12, 15)]
    assert got[-1] <= date(2027, 1, 27)  # 60-day horizon ends the list


def test_same_day_deadline_gives_one_nudge():
    assert np_.plan(START, START) == [START]


def test_deadline_in_past_gives_nothing():
    assert np_.plan(START, d(11, 20)) == []


def test_effort_changes_gap_fill():
    small = np_.plan(START, d(12, 31), "S")  # G=14: 17-day gap gets a fill at +14
    large = np_.plan(START, d(12, 31), "L")  # G=7: more fills
    assert d(12, 12) in small
    assert len(large) > len(small)
    for plan in (small, large):
        assert plan[-1] == d(12, 31)


def test_no_gap_exceeds_max():
    for effort, g in (("S", 14), ("M", 10), ("L", 7)):
        got = [START] + np_.plan(START, date(2027, 3, 1), effort)
        assert all((b - a).days <= g for a, b in zip(got, got[1:]))


def test_settings_override_max_gap_and_undated_gaps():
    got = np_.plan(START, None, settings={"undated_gaps": [2]}, horizon_days=6)
    assert got == [d(11, 30), d(12, 2), d(12, 4)]
    assert np_.max_gap("S", {"max_gap": 5}) == 5


def test_unknown_effort_counts_as_m():
    assert np_.max_gap("zz") == 10


def test_allowed_hours_weekend():
    sat = lambda h, m: datetime(2026, 11, 28, h, m)
    assert not np_.is_allowed(sat(8, 59))
    assert np_.is_allowed(sat(9, 0))
    assert np_.is_allowed(sat(13, 0))  # weekend: no quiet window
    assert np_.is_allowed(sat(23, 30))
    assert not np_.is_allowed(sat(23, 31))


def test_quiet_window_weekday():
    tue = lambda h, m: datetime(2026, 12, 1, h, m)
    assert np_.is_allowed(tue(10, 59))
    assert not np_.is_allowed(tue(11, 0))
    assert not np_.is_allowed(tue(16, 59))
    assert np_.is_allowed(tue(17, 0))


def test_next_allowed():
    assert np_.next_allowed(datetime(2026, 12, 1, 12, 30)) == datetime(2026, 12, 1, 17, 0)
    assert np_.next_allowed(datetime(2026, 12, 1, 23, 45)) == datetime(2026, 12, 2, 9, 0)
    assert np_.next_allowed(datetime(2026, 12, 1, 9, 30)) == datetime(2026, 12, 1, 9, 30)
    # Friday night into Saturday: no quiet on Saturday
    assert np_.next_allowed(datetime(2026, 12, 4, 23, 50)) == datetime(2026, 12, 5, 9, 0)


def test_snooze_far_deadline_is_one_day():
    now = datetime(2026, 11, 28, 10, 0)  # Saturday
    assert np_.snooze_until(now, d(12, 31)) == datetime(2026, 11, 29, 10, 0)


def test_snooze_far_deadline_lands_outside_quiet():
    now = datetime(2026, 11, 30, 12, 0)  # Mon, +1 day = Tue 12:00 quiet
    assert np_.snooze_until(now, d(12, 31)) == datetime(2026, 12, 1, 17, 0)


def test_snooze_near_deadline_is_three_hours():
    now = datetime(2026, 12, 29, 18, 0)
    assert np_.snooze_until(now, d(12, 31)) == datetime(2026, 12, 29, 21, 0)


def test_snooze_never_passes_deadline():
    now = datetime(2026, 12, 31, 22, 0)  # +3h = 01:00 next day
    got = np_.snooze_until(now, d(12, 31))
    assert got.date() == d(12, 31)
    assert np_.is_allowed(got)


def test_snooze_undated_is_one_day():
    now = datetime(2026, 11, 28, 10, 0)
    assert np_.snooze_until(now, None) == datetime(2026, 11, 29, 10, 0)


def test_custom_settings_apply():
    s = {"day_start": "08:00", "day_end": "20:00", "quiet": []}
    assert np_.is_allowed(datetime(2026, 12, 1, 12, 0), s)
    assert not np_.is_allowed(datetime(2026, 12, 1, 20, 1), s)
