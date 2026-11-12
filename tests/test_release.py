import json
import os
import subprocess
from datetime import datetime, timedelta

import pytest

from agentic_os import cli, inbox, release

NOW = datetime(2026, 11, 12, 21, 0)


def git(repo, *a, env=None):
    subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True,
                   env={**os.environ, **(env or {})})


def commit(repo, msg, when):
    ts = f"{when:%Y-%m-%dT%H:%M:%S}"
    git(repo, "commit", "--allow-empty", "-m", msg, env={"GIT_AUTHOR_DATE": ts, "GIT_COMMITTER_DATE": ts,
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


def make_repo(path, n, days_old, msg="fix thing", url="git@github.com:suprxsidh/x.git", manifest=None):
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    if manifest:
        (path / manifest[0]).write_text(manifest[1])
        git(path, "add", "."); 
    commit(path, "init", NOW - timedelta(days=days_old + 1))
    git(path, "remote", "add", "origin", url)
    git(path, "update-ref", "refs/remotes/origin/main", "HEAD")
    for i in range(n):
        commit(path, msg, NOW - timedelta(days=days_old) + timedelta(minutes=i))
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_LEDGER_DIR", str(tmp_path / "ledger"))
    monkeypatch.setenv("KAI_INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setenv("KAI_RELEASE_FILE", str(tmp_path / "release.json"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    brain = tmp_path / "brain"
    (brain / "projects").mkdir(parents=True)
    # no network, no push: any such git call fails the test
    real = release.subprocess.run

    def guard(cmd, *a, **k):
        assert not any(w in cmd for w in ("push", "fetch", "pull", "gh")), cmd
        return real(cmd, *a, **k)
    monkeypatch.setattr(release.subprocess, "run", guard)
    return tmp_path, brain


def note(brain, name, path):
    (brain / "projects" / f"{name}.md").write_text(f"# {name}\n**Path:** {path}\n**Status:** active\n")


def test_thresholds(env):
    tmp, brain = env
    for name, n, d in [("big", 15, 0), ("old", 5, 8), ("few", 4, 30), ("young", 14, 2), ("mid", 6, 3)]:
        note(brain, name, make_repo(tmp / name, n, d))
    got = {c["project"] for c in release.candidates(brain, NOW)}
    assert got == {"big", "old"}


def test_skip_lists(env):
    tmp, brain = env
    for name, path in [("blue-ocean", tmp / "Blue Ocean"), ("yt-automator-2-0", tmp / "YT Automator 2.0"),
                       ("intern", tmp / "Intern Projects" / "a"), ("vyoma", tmp / "vy")]:
        note(brain, name, make_repo(path, 20, 10))
    note(brain, "boredroom", make_repo(tmp / "br", 20, 10, url="git@github.com:suprxsidh/boredroom.git"))
    note(brain, "norem", make_repo(tmp / "norem", 20, 10))
    git(tmp / "norem", "remote", "remove", "origin")
    note(brain, "workrepo", make_repo(tmp / "w", 20, 10, url="git@github.com:suprasidh-een/w.git"))
    (brain / "projects" / "eenproj.md").write_text(f"# EEN eenproj\n**Path:** {make_repo(tmp / 'e', 20, 10)}\n")
    note(brain, "good", make_repo(tmp / "good", 20, 10))
    assert [c["project"] for c in release.candidates(brain, NOW)] == ["good"]


def test_no_duplicate_items_and_question(env):
    tmp, brain = env
    note(brain, "app", make_repo(tmp / "app", 20, 1, manifest=("pyproject.toml", 'version = "0.8.2"\n')))
    r = release.check(brain, NOW)
    assert len(r) == 1 and len(inbox.pending(brain)) == 1
    it = inbox.pending(brain)[0]
    assert it["kind"] == "decide" and it["size"] == "big" and it["project"] == "app"
    assert "20 unpushed commits" in it["question"] and "Suggest v0.9.0" in it["question"]
    assert "gh auth switch --user suprxsidh" in it["question"]
    assert set(it["options"]) == {"A", "B", "C"}
    release.check(brain, NOW + timedelta(days=3))
    assert len(inbox.pending(brain)) == 1


def test_dry_run_adds_nothing(env):
    tmp, brain = env
    note(brain, "app", make_repo(tmp / "app", 20, 1))
    assert len(release.check(brain, NOW, dry_run=True)) == 1
    assert inbox.pending(brain) == [] and not release.state_path(brain).exists()


def answer_with(brain, key, when):
    i = inbox.pending(brain)[0]["id"]
    inbox.answer(brain, i, key, "room", now=when)


def test_snooze_B(env):
    tmp, brain = env
    note(brain, "app", make_repo(tmp / "app", 20, 1))
    release.check(brain, NOW)
    answer_with(brain, "B", NOW)
    assert release.check(brain, NOW + timedelta(days=6)) == []
    assert len(release.check(brain, NOW + timedelta(days=7))) == 1


def test_pushed_A_waits_14(env):
    tmp, brain = env
    note(brain, "app", make_repo(tmp / "app", 20, 1))
    release.check(brain, NOW)
    answer_with(brain, "A", NOW)
    assert release.check(brain, NOW + timedelta(days=13)) == []
    st = json.loads(release.state_path(brain).read_text())
    assert st["pushed"]["app"] == "2026-11-12"
    assert len(release.check(brain, NOW + timedelta(days=14))) == 1


def test_stop_C_forever(env):
    tmp, brain = env
    note(brain, "app", make_repo(tmp / "app", 20, 1))
    release.check(brain, NOW)
    answer_with(brain, "C", NOW)
    assert release.check(brain, NOW + timedelta(days=400)) == []
    assert json.loads(release.state_path(brain).read_text())["stopped"] == ["app"]


def test_daily_once(env):
    tmp, brain = env
    note(brain, "app", make_repo(tmp / "app", 20, 1))
    assert len(release.daily(brain, NOW)) == 1
    answer_with(brain, "B", NOW)
    assert release.daily(brain, NOW + timedelta(hours=2)) == []
    assert release._synced(brain, release.load_state(brain))["last_check"] == "2026-11-12"


@pytest.mark.parametrize("fn,text,cur,sug,n,msg", [
    ("pyproject.toml", 'version = "0.8.2"\n', "0.8.2", "0.9.0", 20, "fix"),
    ("package.json", '{"version": "1.4.3"}', "1.4.3", "1.4.4", 5, "fix"),
    ("package.json", '{"version": "1.4.3"}', "1.4.3", "1.5.0", 5, "feat: x"),
    ("pubspec.yaml", "version: 2.1.0+7\n", "2.1.0", "2.2.0", 5, "add thing"),
    ("Package.swift", 'let v = Package(version: "3.0.1")\n', "3.0.1", "3.0.2", 5, "tweak"),
])
def test_version(env, fn, text, cur, sug, n, msg):
    tmp, _ = env
    repo = make_repo(tmp / "r", n, 8, msg=msg, manifest=(fn, text))
    subs = [msg] * n
    assert release.suggest_version(str(repo), n, subs) == (cur, sug)


def test_tag_wins_and_no_version(env):
    tmp, _ = env
    repo = make_repo(tmp / "r", 5, 8, manifest=("pyproject.toml", 'version = "0.1.0"\n'))
    assert release.suggest_version(str(repo), 5, ["x"])[0] == "0.1.0"
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "tag", "v2.3.4")
    assert release.suggest_version(str(repo), 5, ["x"]) == ("v2.3.4", "2.3.5")
    bare = make_repo(tmp / "b", 5, 8)
    assert release.suggest_version(str(bare), 5, ["x"]) == (None, None)


def test_cli_read_only(env, capsys, monkeypatch):
    tmp, brain = env
    note(brain, "app", make_repo(tmp / "app", 20, 1))
    monkeypatch.setattr(cli, "brain_root", lambda: brain)
    assert cli.main(["release", "check"]) == 0
    assert "app: 20 unpushed" in capsys.readouterr().out
    assert inbox.pending(brain) == []
