"""Push from the room: preflight in code, one yes, git runs only after it, success only when
verified. Temp git repos with a local bare remote and a stub gh. No real push, no network."""
import json
import os
import stat
import subprocess
from datetime import date

import pytest

from agentic_os import inbox, kai_actions, managers, meeting, record, release

T = date(2026, 11, 12)
ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@t"}


def git(repo, *a, check=True):
    return subprocess.run(["git", "-C", str(repo), *a], check=check, capture_output=True, text=True,
                          env={**os.environ, **ENV})


def make_repo(tmp, name="demo", url="https://github.com/suprxsidh/demo.git", n=3, files=None):
    bare = tmp / f"{name}.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    repo = tmp / name
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("a")
    for f, body in (files or {}).items():
        (repo / f).write_text(body)
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    if url:
        git(repo, "remote", "add", "origin", url)
        git(repo, "config", f"url.{bare}.insteadOf", url)
        git(repo, "push", "-q", "-u", "origin", "main")
    for i in range(n):
        git(repo, "commit", "-q", "--allow-empty", "-m", f"c{i}")
    return repo, bare


@pytest.fixture
def env(tmp_path, monkeypatch):
    brain = tmp_path / "brain"
    (brain / "projects").mkdir(parents=True)
    monkeypatch.setenv("KAI_LEDGER_DIR", str(tmp_path / "ledger"))
    monkeypatch.setenv("KAI_INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setenv("KAI_RELEASE_FILE", str(tmp_path / "release.json"))
    monkeypatch.setenv("KAI_ROOM_LOG_DIR", str(tmp_path / "log"))
    stub = tmp_path / "stub"
    stub.mkdir()
    gh = stub / "gh"
    gh.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/gh.log"\nexit ${{GH_RC:-0}}\n')
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("KAI_STUB_BIN", str(stub))
    return tmp_path, brain


def add_project(brain, name, repo):
    (brain / "projects" / f"{name}.md").write_text(f"# {name}\n**Path:** {repo}\n**Status:** active\n")
    managers.save_manager(brain, managers.Manager(name, last_contact=T))


def say(brain, text):
    return meeting.kai_route(brain, text, type("C", (), {"complete": lambda *a: ""})(), T)


def test_preflight_ok_and_counts(env):
    tmp, brain = env
    repo, _ = make_repo(tmp, n=4)
    (repo / "dirty.txt").write_text("x")
    add_project(brain, "demo", repo)
    pf = release.push_preflight(brain, "demo")
    assert pf["ok"] and pf["ahead"] == 4 and pf["branch"] == "main" and pf["dirty"] == 1
    assert pf["slug"] == "suprxsidh/demo"
    assert release.push_confirm_text(pf) == (
        "Push 4 commits of demo (main) to github suprxsidh/demo? yes/no 1 uncommitted file stays local.")


@pytest.mark.parametrize("url,why", [
    (None, "no origin"),
    ("https://github.com/someoneelse/demo.git", "belongs to"),
    ("https://github.com/suprxsidh/boredroom.git", "frozen archive"),
    ("https://github.com/suprasidh-een/demo.git", "belongs to"),
    ("https://gitlab.com/suprxsidh/demo.git", "not a GitHub"),
])
def test_preflight_refuses_remotes(env, url, why):
    tmp, brain = env
    repo, _ = make_repo(tmp, url=url)
    add_project(brain, "demo", repo)
    pf = release.push_preflight(brain, "demo")
    assert not pf["ok"] and why in pf["reason"]


@pytest.mark.parametrize("name", ["blue-ocean", "boredroom", "yt-automator-2-0"])
def test_never_push_names(env, name):
    tmp, brain = env
    repo, _ = make_repo(tmp, name=name)
    add_project(brain, name, repo)
    assert "never-push" in release.push_preflight(brain, name)["reason"]


def test_never_push_paths(env):
    tmp, brain = env
    d = tmp / "Intern Projects"
    d.mkdir()
    repo, _ = make_repo(d, name="work")
    add_project(brain, "work", repo)
    assert "never-push" in release.push_preflight(brain, "work")["reason"]


@pytest.mark.parametrize("fname", [".env", "keys/server.pem", "my_credentials.json", "id_rsa", "x.p12",
                                   "token.json", "sub/.env.local"])
def test_secrets_refused_and_named(env, fname):
    tmp, brain = env
    (tmp / "seed").mkdir()
    repo, _ = make_repo(tmp, files={})
    p = repo / fname
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("s")
    git(repo, "add", "-f", ".")
    git(repo, "commit", "-q", "-m", "oops")
    add_project(brain, "demo", repo)
    pf = release.push_preflight(brain, "demo")
    assert not pf["ok"] and "secret" in pf["reason"] and os.path.basename(fname) in pf["reason"]


def test_example_env_is_not_a_secret(env):
    tmp, brain = env
    repo, _ = make_repo(tmp, files={".env.example": "A=", "tokenizer.py": "x"})
    add_project(brain, "demo", repo)
    assert release.push_preflight(brain, "demo")["ok"]


def test_full_flow_yes_pushes_verifies_ledger_and_inbox(env):
    tmp, brain = env
    repo, bare = make_repo(tmp, n=5)
    add_project(brain, "demo", repo)
    iid = inbox.add(brain, "demo", "decide", "demo: 5 unpushed commits. Push?", release.OPTIONS,
                    size="big", run=release.RUN_TAG)
    r = say(brain, "push demo commits")
    assert r["note"].startswith("Push 5 commits of demo (main) to github suprxsidh/demo? yes/no")
    assert r["choices"] == ["Yes", "No"]
    assert git(repo, "status", "-sb").stdout.startswith("## main...origin/main [ahead 5]")
    r2 = say(brain, "yes")
    assert r2["note"].startswith("Pushed 5 commits of demo (main) to github suprxsidh/demo.")
    assert "answered inbox item" in r2["note"]
    assert "[ahead" not in git(repo, "status", "-sb").stdout
    assert git(bare, "rev-list", "--count", "main").stdout.strip() == "6"
    assert "auth switch --user suprxsidh" in (tmp / "gh.log").read_text()
    it = inbox.get(brain, iid)
    assert it["status"] == "answered" and it["answer"] == "A" and it["answered_via"] == "room"
    rows = [x for x in record.read_ledger(brain) if x["kind"] == "push"]
    assert rows and rows[0]["ok"] is True and rows[0]["commits"] == 5


def test_no_does_not_push(env):
    tmp, brain = env
    repo, bare = make_repo(tmp, n=2)
    add_project(brain, "demo", repo)
    say(brain, "push demo")
    r = say(brain, "no")
    assert r["note"] == "Okay, not pushing demo."
    assert "[ahead 2]" in git(repo, "status", "-sb").stdout
    assert not (tmp / "gh.log").exists()


def test_other_text_drops_the_question(env):
    tmp, brain = env
    repo, _ = make_repo(tmp)
    add_project(brain, "demo", repo)
    say(brain, "push demo")
    say(brain, "what is demo")
    assert kai_actions.push_pending(brain) is None
    assert "ahead" in git(repo, "status", "-sb").stdout


def test_push_failure_shows_real_error_no_success(env):
    tmp, brain = env
    repo, bare = make_repo(tmp, n=2)
    hook = bare / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'remote: rejected by test hook' >&2\nexit 1\n")
    hook.chmod(0o755)
    add_project(brain, "demo", repo)
    say(brain, "push demo")
    r = say(brain, "yes")
    assert "push failed" in r["note"] and "rejected by test hook" in r["note"]
    assert "Pushed" not in r["note"]
    rows = [x for x in record.read_ledger(brain) if x["kind"] == "push"]
    assert rows[0]["ok"] is False


def test_gh_switch_failure_blocks_push(env, monkeypatch):
    tmp, brain = env
    repo, bare = make_repo(tmp, n=2)
    add_project(brain, "demo", repo)
    monkeypatch.setenv("GH_RC", "1")
    say(brain, "push demo")
    r = say(brain, "yes")
    assert "gh auth switch failed" in r["note"]
    assert "[ahead 2]" in git(repo, "status", "-sb").stdout


def test_exit_zero_but_still_ahead_is_not_success(env, monkeypatch):
    tmp, brain = env
    repo, bare = make_repo(tmp, n=2)
    add_project(brain, "demo", repo)
    say(brain, "push demo")
    real = release._run

    def fake(cmd, timeout=120):
        if "push" in cmd:
            return 0, "", ""
        return real(cmd, timeout)
    monkeypatch.setattr(release, "_run", fake)
    r = say(brain, "yes")
    assert "still shows 2 commits ahead" in r["note"] and not r["note"].startswith("Pushed")


def test_nothing_to_push(env):
    tmp, brain = env
    repo, _ = make_repo(tmp, n=0)
    add_project(brain, "demo", repo)
    assert "Nothing to push" in say(brain, "push demo")["note"]


def test_force_and_tags_refused(env):
    tmp, brain = env
    repo, _ = make_repo(tmp)
    add_project(brain, "demo", repo)
    assert "never force push" in say(brain, "git push --force demo")["note"]
    assert "never tags" in say(brain, "push demo --tags")["note"]


def test_wrong_repo_and_focus(env):
    tmp, brain = env
    repo, _ = make_repo(tmp)
    add_project(brain, "demo", repo)
    assert "I do not know a repo called" in say(brain, "push zzzfoo commits")["note"]
    assert "Which repo?" in say(brain, "push it")["note"]
    r = meeting.kai_route(brain, "push it", type("C", (), {"complete": lambda *a: ""})(), T,
                          focus_hint="demo")
    assert "Which repo?" in r["note"] or r["note"].startswith("Push ")


def test_never_calls_a_manager_or_model(env):
    tmp, brain = env
    repo, _ = make_repo(tmp)
    add_project(brain, "demo", repo)
    calls = []
    chain = type("C", (), {"complete": lambda s, *a: calls.append(a) or ""})()
    meeting.kai_route(brain, "push demo commits", chain, T)
    meeting.kai_route(brain, "yes", chain, T)
    assert calls == []


def test_manager_prompts_say_actions_are_kais():
    for s in (meeting._CHAT_SYSTEM, meeting._MANY_SYSTEM):
        assert "handled by Kai" in s


def test_request_detection():
    for t in ("push it", "please commit the stuff", "update sonora", "open gravbox", "mark it done",
              "remind me to x", "restart agentd"):
        assert kai_actions.looks_like_request(t), t
    assert not kai_actions.looks_like_request("what is gravbox")
