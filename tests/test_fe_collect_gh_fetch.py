import json
import os
import stat
import subprocess

import pytest

from friction_engine import fetch_gh, killswitch


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(tmp_path / "home"))
    return tmp_path


class Fake:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        ep = argv[2]
        out = {
            "user": {"login": "me"},
            "search/issues": {"items": [{"number": 7, "updated_at": "2026-01-01T00:00:00Z",
                              "repository_url": "https://api.x/repos/o/r", "title": "SECRET"}]},
            "repos/o/r/pulls/7": {"updated_at": "2026-01-02T00:00:00Z",
                                  "requested_reviewers": [{"login": "bob"}]},
            "repos/o/r/pulls/7/reviews": [{"user": {"login": "amy"}, "state": "APPROVED",
                                           "submitted_at": "2026-01-03T00:00:00Z"}],
            "repos/o/r/issues/7/comments": [{"user": {"login": "amy"}, "created_at": "2026-01-04T00:00:00Z"}],
        }[ep]
        return subprocess.CompletedProcess(argv, 0, json.dumps(out), "")


def test_fetch_writes_snapshot(tmp_path, monkeypatch):
    fake = Fake()
    monkeypatch.setattr(fetch_gh.subprocess, "run", fake)
    p = fetch_gh.fetch(tmp_path / "spool", gh="gh")
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    d = json.loads(p.read_text())
    assert d["prs"][0]["requested"] == ["bob"]
    assert "SECRET" not in p.read_text()
    for argv, kw in fake.calls:
        assert isinstance(argv, list) and argv[0] == "gh" and argv[1] == "api"
        assert not kw.get("shell")
    assert not list((tmp_path / "spool").glob("*.tmp"))


def test_retention_three(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_gh.subprocess, "run", Fake())
    spool = tmp_path / "spool"
    spool.mkdir()
    for i in range(1, 6):
        (spool / f"gh-{i}.json").write_text("{}")
    fetch_gh.fetch(spool)
    assert len(list(spool.glob("gh-*.json"))) == 3


def test_kill_switch(tmp_path, monkeypatch):
    fake = Fake()
    monkeypatch.setattr(fetch_gh.subprocess, "run", fake)
    from friction_engine import paths
    killswitch.kill(paths.flags_dir(), "t")
    assert fetch_gh.fetch(tmp_path / "spool") is None
    assert fake.calls == []


def test_gh_failure_fixed_error(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_gh.subprocess, "run",
                        lambda a, **k: subprocess.CompletedProcess(a, 1, "", "secret"))
    with pytest.raises(fetch_gh.FetchError) as e:
        fetch_gh.fetch(tmp_path / "spool")
    assert str(e.value) == "gh_failed"
