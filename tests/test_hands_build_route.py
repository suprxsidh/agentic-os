"""Block B2: build_stop, build_ready, build_merge, build_answer, apk_build, optional project (G3), Stage line.
Temp dirs only. No build, model or real git merge runs."""
import subprocess
import time

import pytest

from agentic_os import builds, hands_brain as hb, hands_tools, progress
from agentic_os.hands_store import ArgError

CMD = "python -m pytest tests/t.py"


def job(**kw):
    base = dict(id="j1", project="proj-a", request="add x", status="failed", model="sonnet", cap_usd=5.0,
                branch="kai/x-j1", worktree="/nonexistent", started="2026-11-27T09:00:00", round=1)
    base.update(kw)
    return builds.Job(**base)


@pytest.fixture(autouse=True)
def brain(tmp_path, monkeypatch):
    root = tmp_path / "brain"
    root.mkdir()
    monkeypatch.setenv("AGENTIC_BRAIN", str(root))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setattr(hands_tools, "project_folders", lambda: {"proj-a": str(tmp_path / "a"),
                                                                 "proj-b": str(tmp_path / "b")})

    def no_real(*a, **k):
        raise AssertionError(f"real process attempted: {a!r}")
    monkeypatch.setattr(subprocess, "Popen", no_real)
    return root


def test_approve_without_project_answers_the_only_waiting_card(brain, monkeypatch):
    builds.save_job(brain, job(status=builds.NEEDS_APPROVAL, pending_command=CMD))
    seen = []
    monkeypatch.setattr(builds, "answer_card", lambda b, cid, ans, now_iso, now, **k: (seen.append((cid, ans)) or (True, "ok line", "", "")))
    assert hb.build_approve({"answer": "yes"}) == "ok line"
    assert len(seen) == 1 and seen[0][1] == "yes"
    assert builds._load_cards(brain)[seen[0][0]]["job_id"] == "j1"


def test_two_waiting_jobs_name_both_and_nothing_runs(brain, monkeypatch):
    builds.save_job(brain, job(status=builds.NEEDS_APPROVAL, pending_command=CMD))
    builds.save_job(brain, job(id="j2", project="proj-b", status=builds.NEEDS_APPROVAL, pending_command=CMD))
    monkeypatch.setattr(builds, "answer_card", lambda *a, **k: pytest.fail("must not answer"))
    out = hb.build_approve({"answer": "yes"})
    assert "proj-a" in out and "proj-b" in out and "Which project" in out
    assert builds.list_jobs(brain, "proj-a")[0].status == builds.NEEDS_APPROVAL
    assert not builds._load_cards(brain)


def test_zero_matches_says_none_waits(brain):
    assert "no command waiting" in hb.build_approve({"answer": "yes"}).lower()
    assert "proj-a has no command waiting" in hb.build_approve({"project": "proj-a", "answer": "no"})


def test_stop_without_project_stops_the_only_failed_job(brain):
    builds.save_job(brain, job())
    assert "dismissed" in hb.build_stop({})
    assert builds.open_jobs(brain, "proj-a") == []


def test_ready_without_project_marks_the_only_finished_job(brain):
    builds.save_job(brain, job(status="finished", commits=1))
    assert "marked ready" in hb.build_ready({})
    assert builds.list_jobs(brain, "proj-a")[0].status == "ready"


def test_merge_makes_a_card_and_leaves_main_alone(brain, monkeypatch):
    builds.save_job(brain, job(status="finished", commits=1))
    monkeypatch.setattr(builds, "merge_job", lambda *a, **k: pytest.fail("build_merge must never merge"))
    out = hb.build_merge({})
    assert "Nothing merges until you tap" in out
    assert builds.list_jobs(brain, "proj-a")[0].status == "ready"
    cards = [c for c in builds._load_cards(brain).values() if c["kind"] == "build_merge"]
    assert len(cards) == 1 and cards[0]["project"] == "proj-a"


def test_answer_blank_raises_arg_error(brain):
    builds.save_job(brain, job(status=builds.NEEDS_ANSWER, pending_question="which?"))
    for bad in ("", "   ", None):
        with pytest.raises(ArgError):
            hb.build_answer({"answer": bad})


def test_answer_passes_text_to_the_only_waiting_job(brain, monkeypatch):
    builds.save_job(brain, job(status=builds.NEEDS_ANSWER, pending_question="which?"))
    seen = []
    monkeypatch.setattr(builds, "answer_question", lambda b, p, jid, text, **k: (seen.append((p, jid, text)) or (True, "sent")))
    assert hb.build_answer({"answer": " use blue "}) == "sent"
    assert seen == [("proj-a", "j1", "use blue")]


def test_apk_build_bad_task_is_arg_error_and_good_task_calls_propose(brain, monkeypatch):
    with pytest.raises(ArgError):
        hb.apk_build({"project": "proj-a", "task": "deploy"})
    from agentic_os import mac_gradle
    seen = []
    monkeypatch.setattr(mac_gradle, "propose", lambda b, p, t, now: (seen.append((p, t)) or "card saved"))
    assert hb.apk_build({"project": "proj-a", "task": "test"}) == "card saved"
    assert seen == [("proj-a", "test")]


def test_status_shows_stage_line_when_a_stage_file_exists(brain, tmp_path, monkeypatch):
    builds.save_job(brain, job(status="running"))
    monkeypatch.setattr(builds, "open_jobs", lambda *a, **k: [])
    root = tmp_path / "status"
    monkeypatch.setattr(builds, "status_root", lambda: root, raising=False)
    assert "Stage:" not in hb.build_status({})
    now = time.time()
    progress.start(root, "kai-proj-a-j1", "build", "proj-a", ["coding", "tests"], "coding", now - 120)
    out = hb.build_status({})
    assert "Stage: coding 1/2, 2 min" in out
