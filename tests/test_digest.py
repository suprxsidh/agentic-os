from datetime import date

from agentic_os.digest import load_last_fired, save_last_fired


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
