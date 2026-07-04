from datetime import date, datetime, time

from agentic_os.digest import load_last_fired, save_last_fired, should_fire


def test_load_last_fired_missing_file_returns_none(tmp_path):
    assert load_last_fired(tmp_path) is None


def test_save_then_load_round_trips(tmp_path):
    save_last_fired(tmp_path, date(2026, 7, 4))
    assert load_last_fired(tmp_path) == date(2026, 7, 4)


def test_load_last_fired_corrupt_file_returns_none(tmp_path):
    (tmp_path / "digest_state.json").write_text("not json")
    assert load_last_fired(tmp_path) is None


def test_load_last_fired_non_dict_json_returns_none(tmp_path):
    (tmp_path / "digest_state.json").write_text('"not a dict"')
    assert load_last_fired(tmp_path) is None


def test_should_fire_false_before_digest_time():
    now = datetime(2026, 7, 4, 7, 59)
    assert should_fire(now, time(8, 0), last_fired=None) is False


def test_should_fire_true_at_digest_time_when_not_yet_fired_today():
    now = datetime(2026, 7, 4, 8, 0)
    assert should_fire(now, time(8, 0), last_fired=None) is True


def test_should_fire_false_if_already_fired_today():
    now = datetime(2026, 7, 4, 9, 0)
    assert should_fire(now, time(8, 0), last_fired=date(2026, 7, 4)) is False


def test_should_fire_true_next_day_even_if_fired_before():
    now = datetime(2026, 7, 5, 8, 30)
    assert should_fire(now, time(8, 0), last_fired=date(2026, 7, 4)) is True


def test_should_fire_catches_up_after_overslept_wake():
    # Mac was asleep through 8am and only ticks again at 9am — must still fire once.
    now = datetime(2026, 7, 4, 9, 0)
    assert should_fire(now, time(8, 0), last_fired=date(2026, 7, 3)) is True
