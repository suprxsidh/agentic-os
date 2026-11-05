from datetime import date, timedelta

from agentic_os import cli, managers


def test_status_empty(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    assert cli.main(["managers", "status"]) == 0
    assert "no managers yet" in capsys.readouterr().out


def test_status_lists_bands_and_usage(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    today = date.today()
    managers.save_manager(tmp_path, managers.Manager("alpha", "stale", last_contact=today - timedelta(days=40)))
    managers.save_manager(tmp_path, managers.Manager("beta", "hard_completed", last_contact=today))
    managers.add_usage(tmp_path, today, 1234, 1)
    assert cli.main(["managers", "status"]) == 0
    out = capsys.readouterr().out
    assert "alpha" in out and "stale" in out and "due now" in out
    assert "beta" in out and "never" in out
    assert "tokens today: 1234 of 200000" in out and "reminders today: 1 of 2" in out
