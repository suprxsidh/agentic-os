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


# --- task 9: seed and reply ----------------------------------------------------

import os
import subprocess
from datetime import datetime

import pytest


def _note(root, name, path=None, age_days=0):
    (root / "projects").mkdir(parents=True, exist_ok=True)
    p = root / "projects" / f"{name}.md"
    p.write_text(f"# {name}\n\n**Path:** {path}\n" if path else f"# {name}\n")
    t = (datetime.now() - timedelta(days=age_days)).timestamp()
    os.utime(p, (t, t))


def _repo(folder, days_ago):
    folder.mkdir(parents=True)
    when = (datetime.now() - timedelta(days=days_ago)).strftime("%Y-%m-%dT12:00:00")
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when,
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "-C", str(folder), "init", "-q"], check=True)
    (folder / "f").write_text("x")
    subprocess.run(["git", "-C", str(folder), "add", "f"], check=True, env=env)
    subprocess.run(["git", "-C", str(folder), "commit", "-qm", "c"], check=True, env=env)


def test_seed_bands_by_30_day_rule(tmp_path):
    root = tmp_path / "brain"
    _note(root, "old", age_days=45)                       # no path: note mtime only
    _note(root, "fresh", age_days=2)
    _note(root, "gitnew", str(tmp_path / "gitnew"), age_days=90)   # commit beats old note
    _repo(tmp_path / "gitnew", 3)
    _note(root, "gitold", str(tmp_path / "gitold"), age_days=1)    # note beats old commit
    _repo(tmp_path / "gitold", 100)
    _note(root, "nogit", str(tmp_path / "missing"), age_days=60)   # path absent: skip git
    today = date.today()
    rows = {r[0]: r[1] for r in managers.seed(root, today)}
    assert rows == {"old": "stale", "fresh": "active", "gitnew": "active",
                    "gitold": "active", "nogit": "stale"}
    assert managers.load_manager(root, "gitnew", today).last_contact == today - timedelta(days=3)


def test_seed_non_repo_folder_uses_note(tmp_path):
    root = tmp_path / "brain"
    (tmp_path / "plain").mkdir()
    _note(root, "plain", str(tmp_path / "plain"), age_days=50)
    assert managers.seed(root, date.today()) == [("plain", "stale", date.today() - timedelta(days=50))]


def test_seed_hidden_projects_still_get_file(tmp_path, monkeypatch):
    root = tmp_path / "brain"
    state = tmp_path / "state"
    state.mkdir()
    (state / "project_visibility.json").write_text('{"hidden": ["secret"]}')
    monkeypatch.setenv("AGENTIC_STATE", str(state))
    _note(root, "secret", age_days=1)
    managers.seed(root, date.today())
    assert (root / "kai" / "managers" / "secret.md").exists()


def test_seed_does_not_overwrite_existing(tmp_path):
    root = tmp_path / "brain"
    _note(root, "kai", age_days=1)
    managers.save_manager(root, managers.Manager("kai", "blocked", last_contact=date(2026, 1, 1)))
    assert managers.seed(root, date.today()) == []
    assert managers.load_manager(root, "kai", date.today()).band == "blocked"


def test_seed_cli_prints_table(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    _note(tmp_path, "kai", age_days=40)
    assert cli.main(["managers", "seed"]) == 0
    out = capsys.readouterr().out
    assert "kai" in out and "stale" in out


@pytest.mark.parametrize("word,band", [("active", "active"), ("stale", "stale"), ("blocked", "blocked"),
                                       ("done", "completed"), ("closed", "hard_completed")])
def test_reply_sets_band(tmp_path, monkeypatch, capsys, word, band):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    _note(tmp_path, "kai")
    managers.save_manager(tmp_path, managers.Manager("kai", "active", last_contact=date(2026, 1, 1),
                          session_pending=True, pending=["2026-11-01: ask"]))
    assert cli.main(["managers", "reply", "kai", word]) == 0
    m = managers.load_manager(tmp_path, "kai", date.today())
    assert m.band == band and not m.session_pending and m.pending == []
    if band in ("stale", "blocked", "completed"):
        assert m.last_reminded == date.today()
    assert f"band is now {band}" in capsys.readouterr().out


def test_reply_active_wakes_hard_completed(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    _note(tmp_path, "kai")
    managers.save_manager(tmp_path, managers.Manager("kai", "hard_completed", last_contact=date(2020, 1, 1)))
    assert cli.main(["managers", "reply", "kai", "active"]) == 0
    m = managers.load_manager(tmp_path, "kai", date.today())
    assert m.band == "active" and m.last_contact == date.today()


def test_reply_home_defers_last_reminder(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    _note(tmp_path, "kai")
    managers.save_manager(tmp_path, managers.Manager("kai", "stale", last_contact=date(2026, 1, 1),
                          pending=["2026-11-01: Look at kai tonight"]))
    assert cli.main(["managers", "reply", "kai", "home"]) == 0
    m = managers.load_manager(tmp_path, "kai", date.today())
    assert m.deferred and m.deferred_text == "Look at kai tonight" and m.band == "stale"


def test_reply_home_on_hard_completed_does_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    _note(tmp_path, "kai")
    managers.save_manager(tmp_path, managers.Manager("kai", "hard_completed", last_contact=date(2020, 1, 1)))
    assert cli.main(["managers", "reply", "kai", "home"]) == 0
    assert not managers.load_manager(tmp_path, "kai", date.today()).deferred


def test_reply_unknown_project_or_word(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    assert cli.main(["managers", "reply", "ghost", "stale"]) == 2
    assert "no project" in capsys.readouterr().out
    assert cli.main(["managers", "reply", "../x", "stale"]) == 2
    with pytest.raises(SystemExit):
        cli.main(["managers", "reply", "kai", "bogus"])
