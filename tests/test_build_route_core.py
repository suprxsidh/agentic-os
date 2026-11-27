"""Block B1: stop_job closes waiting jobs, merge_job, build_failed/build_merge cards, G5 repeat guard."""
import json
import subprocess
import sys

import pytest

from agentic_os import builds

NOW = 1_800_000_000.0
ISO = "2026-11-27T10:00:00"
CMD = "python -m pytest tests/t.py"


def git(path, *args):
    r = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def make_repo(path):
    path.mkdir(parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.email", "t@example.com")
    git(path, "config", "user.name", "t")
    git(path, "config", "commit.gpgsign", "false")
    (path / "a.txt").write_text("base\n")
    git(path, "add", "a.txt")
    git(path, "commit", "-q", "-m", "base")
    return path


def job(**kw):
    base = dict(id="j1", project="proj", request="add x", status="failed", model="sonnet", cap_usd=5.0,
                branch="kai/x-j1", worktree="/nonexistent", started="2026-11-27T09:00:00", round=1)
    base.update(kw)
    return builds.Job(**base)


@pytest.fixture
def brain(tmp_path, monkeypatch):
    monkeypatch.setattr(builds.dispatch, "is_allowed_project_path", lambda p: True)
    monkeypatch.setattr(builds.managers, "is_een", lambda *a, **k: False)
    return tmp_path / "brain"


# ---- stop_job ------------------------------------------------------------------
def test_stop_job_on_failed_frees_project(brain):
    builds.save_job(brain, job())
    assert builds.open_jobs(brain, "proj")
    assert "dismissed" in builds.stop_job(brain, "proj")
    assert builds.open_jobs(brain, "proj") == []


@pytest.mark.parametrize("status,extra", [(builds.NEEDS_APPROVAL, {"pending_command": CMD}),
                                          (builds.NEEDS_ANSWER, {"pending_question": "which?"})])
def test_stop_job_closes_waiting_job_and_keeps_branch(brain, status, extra):
    builds.save_job(brain, job(status=status, **extra))
    assert "branch is kept" in builds.stop_job(brain, "proj")
    j = builds.list_jobs(brain, "proj")[0]
    assert j.status == "stopped" and j.branch == "kai/x-j1" and not j.pending_command
    assert builds.open_jobs(brain, "proj") == []


# ---- merge_job -----------------------------------------------------------------
def ready_repo(tmp_path, brain, conflict=False):
    repo = make_repo(tmp_path / "repo")
    git(repo, "checkout", "-q", "-b", "kai/x-j1")
    (repo / "a.txt").write_text("branch\n" if conflict else "base\n")
    (repo / "b.txt").write_text("b\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "branch work")
    git(repo, "checkout", "-q", "main")
    if conflict:
        (repo / "a.txt").write_text("main\n")
        git(repo, "commit", "-q", "-am", "main work")
    builds.save_job(brain, job(status="ready"))
    return repo


def test_merge_job_refuses_dirty_main(tmp_path, brain):
    repo = ready_repo(tmp_path, brain)
    (repo / "a.txt").write_text("dirty\n")
    head = git(repo, "rev-parse", "HEAD")
    assert "uncommitted" in builds.merge_job(brain, "proj", folder=str(repo))
    assert git(repo, "rev-parse", "HEAD") == head
    assert builds.list_jobs(brain, "proj")[0].status == "ready"


def test_merge_job_makes_merge_commit_and_never_pushes(tmp_path, brain, monkeypatch):
    repo = ready_repo(tmp_path, brain)
    seen = []
    real = subprocess.run
    monkeypatch.setattr(builds.subprocess, "run", lambda argv, *a, **k: (seen.append(list(argv)), real(argv, *a, **k))[1])
    msg = builds.merge_job(brain, "proj", folder=str(repo))
    assert "merged into main" in msg
    assert len(git(repo, "rev-list", "--parents", "-n1", "HEAD").split()) == 3  # a merge: two parents
    assert (repo / "b.txt").exists()
    assert builds.list_jobs(brain, "proj")[0].status == "merged"
    assert not any("push" in a for argv in seen for a in argv)


def test_merge_conflict_leaves_main_unchanged(tmp_path, brain):
    repo = ready_repo(tmp_path, brain, conflict=True)
    head = git(repo, "rev-parse", "HEAD")
    assert "conflict" in builds.merge_job(brain, "proj", folder=str(repo))
    assert git(repo, "rev-parse", "HEAD") == head
    assert git(repo, "status", "--porcelain") == ""
    assert builds.list_jobs(brain, "proj")[0].status == "ready"


def test_merge_job_needs_ready_job(brain):
    builds.save_job(brain, job(status="finished"))
    assert "no ready build" in builds.merge_job(brain, "proj", folder="/tmp")


# ---- cards ---------------------------------------------------------------------
def test_failed_job_gets_build_failed_card_and_dismiss_stops_it(brain):
    builds.save_job(brain, job())
    cards = builds.issue_cards(brain, NOW)
    assert [c["kind"] for c in cards] == ["build_failed"]
    ok, *_ = builds.answer_card(brain, cards[0]["id"], "yes", ISO, NOW + 1)
    assert ok and builds.list_jobs(brain, "proj")[0].status == "stopped"


def test_build_failed_keep_leaves_job(brain):
    builds.save_job(brain, job())
    cid = builds.issue_cards(brain, NOW)[0]["id"]
    ok, *_ = builds.answer_card(brain, cid, "no", ISO, NOW + 1)
    assert ok and builds.list_jobs(brain, "proj")[0].status == "failed"


def test_merge_card_only_tap_merges(tmp_path, brain, monkeypatch):
    repo = ready_repo(tmp_path, brain)
    card = builds.issue_merge_card(brain, "proj", "j1", NOW)
    assert card["kind"] == "build_merge"
    assert git(repo, "branch", "--show-current") == "main" and not (repo / "b.txt").exists()
    monkeypatch.setattr(builds.managers, "project_paths", lambda root: {"proj": str(repo)})
    ok, line, *_ = builds.answer_card(brain, card["id"], "yes", ISO, NOW + 1)
    assert ok and (repo / "b.txt").exists()


def test_merge_card_not_now_does_nothing(tmp_path, brain):
    repo = ready_repo(tmp_path, brain)
    card = builds.issue_merge_card(brain, "proj", "j1", NOW)
    ok, *_ = builds.answer_card(brain, card["id"], "no", ISO, NOW + 1)
    assert ok and not (repo / "b.txt").exists()


def test_merge_card_needs_ready_job(brain):
    builds.save_job(brain, job(status="finished"))
    assert builds.issue_merge_card(brain, "proj", "j1", NOW) is None


def test_bogus_card_kind_refused(brain):
    builds.save_job(brain, job())
    builds._save_cards(brain, {"c1": {"kind": "bogus", "project": "proj", "job_id": "j1", "round": 1,
                                     "issued": NOW, "expires": NOW + 100, "used": False}})
    ok, *_ = builds.answer_card(brain, "c1", "yes", ISO, NOW + 1)
    assert not ok
    assert builds.list_jobs(brain, "proj")[0].status == "failed"


# ---- G5: a passed command is never asked twice at the same tree ------------------
@pytest.fixture
def g5(tmp_path, brain, monkeypatch):
    wt = make_repo(tmp_path / "wt")
    runs = tmp_path / "runs"
    script = tmp_path / "fake.py"
    script.write_text(
        "import json,sys,pathlib\n"
        f"p=pathlib.Path({str(runs)!r})\n"
        "n=int(p.read_text()) if p.exists() else 0\n"
        "p.write_text(str(n+1))\n"
        f"always={{ALWAYS}}\n"
        "text='All set.'\n"
        f"if always or n==0: text='Need it.\\nNEEDS_COMMAND: {CMD}\\nWHY: check'\n"
        "print(json.dumps({'result':text,'total_cost_usd':0.01}))\n")
    state = {"always": False}

    def fake_cmd(j, brief, budget=None):
        script.write_text(script.read_text().replace("always=True", "always=X").replace("always=False", "always=X")
                          .replace("always=X", f"always={state['always']}"))
        return [sys.executable, str(script)], {}

    monkeypatch.setattr(builds, "sandboxed_build_command", fake_cmd)
    monkeypatch.setattr(builds, "validate_steps", lambda c, w: ([["python"]], ""))
    script.write_text(script.read_text().replace("{ALWAYS}", "False"))
    j = job(status="running", worktree=str(wt), round=0, passed_sha=builds._sha(CMD),
            passed_tree=builds.tree_id(str(wt)), passed_output="3 passed")
    builds.save_job(brain, j)
    return wt, runs, state


def test_repeat_command_at_same_tree_makes_no_card(brain, g5):
    wt, runs, _ = g5
    builds.run_job(brain, "proj", "j1", lambda *a: None)
    j = builds.list_jobs(brain, "proj")[0]
    assert j.status == "finished" and j.passed_repeats == 1
    assert int(runs.read_text()) == 2  # asked once, resumed once with the saved output
    assert not any(c["kind"] == "build_command" for c in builds.issue_cards(brain, NOW))


def test_same_command_after_new_commit_makes_card(brain, g5):
    wt, runs, _ = g5
    (wt / "new.txt").write_text("x\n")
    git(wt, "add", "-A")
    git(wt, "commit", "-q", "-m", "more")
    builds.run_job(brain, "proj", "j1", lambda *a: None)
    j = builds.list_jobs(brain, "proj")[0]
    assert j.status == builds.NEEDS_APPROVAL and j.pending_command == CMD
    assert [c["kind"] for c in builds.issue_cards(brain, NOW) if c["kind"] == "build_command"] == ["build_command"]


def test_third_repeat_fails_the_job(brain, g5):
    _, runs, state = g5
    state["always"] = True
    builds.run_job(brain, "proj", "j1", lambda *a: None)
    j = builds.list_jobs(brain, "proj")[0]
    assert j.status == "failed" and j.passed_repeats == 3
    assert int(runs.read_text()) == 3


def test_rules_forbid_reasking_and_gradle_command():
    assert "Never ask again for a command that already passed" in builds.RULES
    assert "Gradle" in builds.RULES and "DOUBT:" in builds.RULES


def test_job_roundtrips_passed_fields(brain):
    builds.save_job(brain, job(passed_sha="abc", passed_tree="def", passed_repeats=2, passed_output="ok"))
    j = builds.list_jobs(brain, "proj")[0]
    assert (j.passed_sha, j.passed_tree, j.passed_repeats, j.passed_output) == ("abc", "def", 2, "ok")
