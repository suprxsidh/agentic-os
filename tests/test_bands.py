"""Block A2: the band is computed from dates every day (spec 2026-11-26-kai-project-files-design.md)."""
import subprocess
from datetime import date, datetime

from agentic_os import cli, managers

TODAY = date(2026, 11, 26)


def _repo(path, commit_day: date | None):
    path.mkdir(parents=True)
    subprocess.run(["git", "-C", str(path), "init", "-q"], check=True)
    if commit_day:
        (path / "a.txt").write_text("x")
        subprocess.run(["git", "-C", str(path), "add", "."], check=True)
        stamp = datetime(commit_day.year, commit_day.month, commit_day.day, 12).isoformat()
        env = {"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp, "GIT_AUTHOR_NAME": "t",
               "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
               "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"}
        subprocess.run(["git", "-C", str(path), "commit", "-q", "-m", "c"], check=True, env=env)


def _brain(tmp_path, name, folder, band):
    brain = tmp_path / "brain"
    (brain / "projects").mkdir(parents=True, exist_ok=True)
    line = f"**Path:** {folder}\n" if folder else ""
    (brain / "projects" / f"{name}.md").write_text(f"# {name}\n{line}")
    managers.save_manager(brain, managers.Manager(project=name, band=band, last_contact=TODAY))
    return brain


def _day(n):
    return date.fromordinal(TODAY.toordinal() - n)


def test_dictation_agent_stale_but_recent_commits_becomes_active(tmp_path):
    _repo(tmp_path / "dictation-agent", _day(2))
    brain = _brain(tmp_path, "dictation-agent", tmp_path / "dictation-agent", "stale")
    changes = managers.refresh_bands(brain, TODAY)
    assert changes == [("dictation-agent", "stale", "active")]
    assert managers.load_manager(brain, "dictation-agent", TODAY).band == "active"


def test_anilist_active_but_old_commit_becomes_stale(tmp_path):
    _repo(tmp_path / "anilist-continue", _day(45))
    brain = _brain(tmp_path, "anilist-continue", tmp_path / "anilist-continue", "active")
    managers.refresh_bands(brain, TODAY)
    assert managers.load_manager(brain, "anilist-continue", TODAY).band == "stale"


def test_edges_14_15_30_31(tmp_path):
    for days, want in ((14, "active"), (15, "cooling"), (30, "cooling"), (31, "stale")):
        _repo(tmp_path / f"p{days}", _day(days))
    brain = tmp_path / "brain"
    for days in (14, 15, 30, 31):
        _brain(tmp_path, f"p{days}", tmp_path / f"p{days}", "active")
    managers.refresh_bands(brain, TODAY)
    got = {d: managers.load_manager(brain, f"p{d}", TODAY).band for d in (14, 15, 30, 31)}
    assert got == {14: "active", 15: "cooling", 30: "cooling", 31: "stale"}


def test_no_folder_is_unknown_never_stale(tmp_path):
    brain = _brain(tmp_path, "zz-no-such-project-xyz", None, "stale")
    managers.refresh_bands(brain, TODAY)
    assert managers.load_manager(brain, "zz-no-such-project-xyz", TODAY).band == "unknown"


def test_pins_win_over_dates(tmp_path):
    _repo(tmp_path / "vyoma", _day(1))
    brain = _brain(tmp_path, "vyoma", tmp_path / "vyoma", "blocked")
    assert managers.refresh_bands(brain, TODAY) == []
    assert managers.load_manager(brain, "vyoma", TODAY).band == "blocked"


def test_session_and_build_dates_count(tmp_path):
    _repo(tmp_path / "old", _day(90))
    brain = _brain(tmp_path, "old", tmp_path / "old", "stale")
    m = managers.load_manager(brain, "old", TODAY)
    m.last_session = _day(3)
    managers.save_manager(brain, m)
    managers.refresh_bands(brain, TODAY)
    assert managers.load_manager(brain, "old", TODAY).band == "active"
    # a build job alone also counts
    _repo(tmp_path / "b", _day(90))
    brain = _brain(tmp_path, "b", tmp_path / "b", "stale")
    from agentic_os import builds
    builds.save_job(brain, builds.Job(id="j1", project="b", request="r", status="finished",
                                      started=f"{_day(5).isoformat()}T10:00:00"))
    managers.refresh_bands(brain, TODAY)
    assert managers.load_manager(brain, "b", TODAY).band == "active"


def test_session_marker_sets_last_session(tmp_path):
    _repo(tmp_path / "m", _day(90))
    brain = _brain(tmp_path, "m", tmp_path / "m", "stale")
    d = managers.markers_dir(brain)
    d.mkdir(parents=True)
    (d / "1.json").write_text(f'{{"cwd": "{tmp_path / "m"}"}}')
    managers.ingest_markers(brain, TODAY)
    assert managers.load_manager(brain, "m", TODAY).last_session == TODAY


def test_last_session_roundtrips_and_is_omitted_when_none(tmp_path):
    m = managers.Manager(project="x", last_session=date(2026, 11, 1))
    assert "last_session: 2026-11-01" in managers.render(m)
    assert "last_session" not in managers.render(managers.Manager(project="x"))


def test_disagreements_read_only(tmp_path, capsys):
    _repo(tmp_path / "a", _day(1))
    _repo(tmp_path / "b", _day(60))
    brain = _brain(tmp_path, "a", tmp_path / "a", "stale")
    _brain(tmp_path, "b", tmp_path / "b", "stale")
    before = (brain / "kai" / "managers" / "a.md").read_text()
    assert managers.band_disagreements(brain, TODAY) == [("a", "stale", "active")]
    assert (brain / "kai" / "managers" / "a.md").read_text() == before


def test_cli_bands_check(tmp_path, monkeypatch, capsys):
    _repo(tmp_path / "a", _day(1))
    brain = _brain(tmp_path, "a", tmp_path / "a", "stale")
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    monkeypatch.setattr(cli, "brain_root", lambda: brain)
    assert cli.main(["bands", "--check"]) == 1
    assert "1 bands disagree" in capsys.readouterr().out
    assert (brain / "kai" / "managers" / "a.md").read_text().count("band: stale") == 1


def test_last_touch_uses_resolver_when_no_path_line(tmp_path, monkeypatch):
    _repo(tmp_path / "found", _day(4))
    brain = _brain(tmp_path, "found", None, "active")
    monkeypatch.setattr("agentic_os.project_files.resolve_folder", lambda b, s: str(tmp_path / "found"))
    assert managers.last_touch(brain, "found") >= _day(4)


def test_heartbeat_recomputes_once_a_day(tmp_path, monkeypatch):
    from agentic_os import heartbeat

    _repo(tmp_path / "a", _day(1))
    brain = _brain(tmp_path, "a", tmp_path / "a", "stale")
    state = {}
    heartbeat.refresh_bands_daily(brain, TODAY, state)
    assert managers.load_manager(brain, "a", TODAY).band == "active"
    assert state["last_bands"] == TODAY.isoformat()
    m = managers.load_manager(brain, "a", TODAY)
    m.band = "stale"
    managers.save_manager(brain, m)
    heartbeat.refresh_bands_daily(brain, TODAY, state)  # same day: no second run
    assert managers.load_manager(brain, "a", TODAY).band == "stale"
