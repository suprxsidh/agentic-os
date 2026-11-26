"""Tests for hands tools project_status, build_propose, build_status (block A4).
Spec: docs/superpowers/specs/2026-11-26-kai-project-files-design.md

All files live in a temp brain and a temp HOME. Nothing runs git, a build or a model.
"""
import subprocess
from datetime import date, datetime

import pytest

from agentic_os import builds, hands, hands_brain as hb, hands_tools, managers, project_files
from agentic_os.hands_store import ArgError

NOW = datetime(2026, 11, 26, 10, 0, 0)


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    brain = tmp_path / "brain"
    (home / "coding-projects" / "anilist-continue").mkdir(parents=True)
    (home / "coding-projects" / "blue-ocean").mkdir(parents=True)
    (home / "coding-projects" / "private-thing").mkdir(parents=True)
    (home / "coding-projects" / "no-notes").mkdir(parents=True)
    (home / "Eagle Eye Networks" / "videosearch").mkdir(parents=True)
    brain.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setattr(hb, "NOW", lambda: NOW)
    folders = {n: str(home / "coding-projects" / n)
               for n in ("anilist-continue", "blue-ocean", "private-thing", "no-notes")}
    folders["videosearch"] = str(home / "Eagle Eye Networks" / "videosearch")
    monkeypatch.setattr(hands_tools, "project_folders", lambda: folders)
    monkeypatch.setattr(hb, "LAST_COMMIT", lambda folder: date(2026, 7, 27))

    def no_real(*a, **k):
        raise AssertionError(f"real process attempted: {a!r}")
    monkeypatch.setattr(subprocess, "run", no_real)
    monkeypatch.setattr(subprocess, "Popen", no_real)
    return brain


def put_kai(brain, slug="anilist-continue", day=date(2026, 11, 26), visibility="public", kind="hobby"):
    text = project_files.render_kai(
        day, name="AniList Continue", slug=slug, kind=kind, visibility=visibility,
        path=f"/x/{slug}", glance="Tracks anime and manga on AniList.",
        now=["Webapp works", "Android app shipped"], blocked="nothing")
    project_files.write_kai(brain, slug, text)


def put_next(brain, slug="anilist-continue", items=(("offline service worker", "M"),)):
    project_files.write_next(brain, slug, project_files.render_next(slug, date(2026, 11, 26), list(items)))


def put_band(brain, slug, band):
    managers.save_manager(brain, managers.Manager(project=slug, band=band, last_contact=date(2026, 11, 1)))


# ---- project_status ----
def test_status_answers_from_files_with_date_and_band(env):
    put_kai(env, day=date(2026, 11, 26))
    put_next(env)
    put_band(env, "anilist-continue", "stale")
    out = hb.project_status({"project": "anilist-continue"})
    first = out.splitlines()[0]
    assert "stale" in first and "2026-11-26" in first
    assert len(first.split()) <= 12  # the phone speaks the first line
    assert "offline service worker" in out
    assert "Tracks anime and manga" in out


def test_status_says_missing_file_never_guesses(env):
    put_band(env, "no-notes", "active")
    out = hb.project_status({"project": "no-notes"})
    assert "no status file" in out.lower()
    assert "active" in out
    assert "Tracks" not in out


def test_status_missing_next_is_said(env):
    put_kai(env)
    out = hb.project_status({"project": "anilist-continue"})
    assert "no next" in out.lower()


def test_status_older_than_last_commit_says_so(env, monkeypatch):
    put_kai(env, day=date(2026, 7, 1))
    put_next(env)
    monkeypatch.setattr(hb, "LAST_COMMIT", lambda folder: date(2026, 11, 20))
    out = hb.project_status({"project": "anilist-continue"})
    assert "older than the last commit" in out.lower()
    assert "2026-07-01" in out


def test_status_same_day_commit_is_not_older(env, monkeypatch):
    put_kai(env, day=date(2026, 11, 26))
    put_next(env)
    monkeypatch.setattr(hb, "LAST_COMMIT", lambda folder: date(2026, 11, 26))
    assert "older" not in hb.project_status({"project": "anilist-continue"}).lower()


def test_status_without_git_still_answers(env, monkeypatch):
    put_kai(env)
    put_next(env)
    monkeypatch.setattr(hb, "LAST_COMMIT", lambda folder: None)
    out = hb.project_status({"project": "anilist-continue"})
    assert "2026-11-26" in out and "older" not in out.lower()


def test_status_unknown_project_is_arg_error(env):
    with pytest.raises(ArgError, match="project not on the list"):
        hb.project_status({"project": "air-drums"})


def test_status_name_match_ignores_case_and_spaces(env):
    put_kai(env)
    put_next(env)
    assert "2026-11-26" in hb.project_status({"project": "AniList Continue".replace("AniList Continue", "Anilist_Continue")})


def test_status_over_cap_file_is_said(env):
    p = project_files.file_path(env, "anilist-continue", "kai.md")
    p.parent.mkdir(parents=True)
    p.write_text("x" * (project_files.KAI_MAX_BYTES + 10))
    out = hb.project_status({"project": "anilist-continue"})
    assert "cannot read" in out.lower()


def test_status_makes_no_model_call_and_writes_no_file(env, monkeypatch):
    put_kai(env)
    put_next(env)
    before = sorted(p for p in env.rglob("*") if p.is_file())
    from agentic_os import providers
    monkeypatch.setattr(providers, "complete", lambda *a, **k: (_ for _ in ()).throw(AssertionError("model call")), raising=False)
    hb.project_status({"project": "anilist-continue"})
    assert sorted(p for p in env.rglob("*") if p.is_file()) == before


# ---- build_propose ----
def waiting(env):
    return builds.waiting_jobs(env)


def test_propose_saves_waiting_job_and_runs_nothing(env):
    out = hb.build_propose({"project": "anilist-continue", "change": "add an offline service worker"})
    jobs = waiting(env)
    assert len(jobs) == 1 and jobs[0].status == builds.WAITING
    assert jobs[0].project == "anilist-continue" and jobs[0].pid == 0 and jobs[0].branch == ""
    assert "offline service worker" in jobs[0].request
    assert "waiting" in out.splitlines()[0].lower()
    assert len(out.splitlines()[0].split()) <= 12


def test_propose_without_change_uses_first_next_item(env):
    put_next(env, items=(("offline service worker", "M"), ("dark mode", "S")))
    hb.build_propose({"project": "anilist-continue"})
    assert "offline service worker" in waiting(env)[0].request


def test_propose_without_change_and_no_next_item_says_so(env):
    out = hb.build_propose({"project": "anilist-continue"})
    assert "no next step" in out.lower()
    assert waiting(env) == []


def test_propose_second_plan_replaces_first(env):
    hb.build_propose({"project": "anilist-continue", "change": "first thing"})
    hb.build_propose({"project": "anilist-continue", "change": "second thing"})
    assert len(waiting(env)) == 1 and "second thing" in waiting(env)[0].request


def test_propose_refuses_work_project(env):
    out = hb.build_propose({"project": "videosearch", "change": "fix the bug"})
    assert "work project" in out.lower()
    assert waiting(env) == []


def test_propose_refuses_never_push_repo(env):
    out = hb.build_propose({"project": "blue-ocean", "change": "x"})
    assert "never-push" in out.lower() or "local-only" in out.lower()
    assert waiting(env) == []


def test_propose_refuses_local_only_visibility(env):
    put_kai(env, slug="private-thing", visibility="local-only")
    out = hb.build_propose({"project": "private-thing", "change": "x"})
    assert "local-only" in out.lower()
    assert waiting(env) == []


def test_propose_refuses_work_kind_in_kai_md(env):
    put_kai(env, slug="private-thing", kind="work")
    assert "work project" in hb.build_propose({"project": "private-thing", "change": "x"}).lower()
    assert waiting(env) == []


def test_propose_refuses_when_a_build_is_open(env):
    builds.save_job(env, builds.Job(id="abc123", project="anilist-continue", request="old",
                                    status="finished", branch="kai/old-abc123"))
    out = hb.build_propose({"project": "anilist-continue", "change": "new"})
    assert "already has a build" in out.lower()
    assert waiting(env) == []


def test_propose_rejects_empty_and_control_text(env):
    for bad in ("", "  ", "a\x00b"):
        with pytest.raises(ArgError):
            hb.build_propose({"project": "anilist-continue", "change": bad})


def test_propose_unknown_project_is_arg_error(env):
    with pytest.raises(ArgError):
        hb.build_propose({"project": "nope", "change": "x"})


# ---- build_status ----
def test_status_of_builds_when_none(env):
    assert "no build" in hb.build_status({}).lower()
    assert "no build" in hb.build_status({"project": "anilist-continue"}).lower()


def test_build_status_running(env, monkeypatch):
    monkeypatch.setattr(builds, "_alive", lambda pid: True)
    builds.save_job(env, builds.Job(id="r1", project="anilist-continue", request="x", status="running",
                                    branch="kai/x-r1", pid=4242, started="2026-11-26T09:00:00"))
    out = hb.build_status({"project": "anilist-continue"})
    assert "running" in out.splitlines()[0] and "anilist-continue" in out
    assert "kai/x-r1" in out


def test_build_status_dead_runner_is_failed(env, monkeypatch):
    monkeypatch.setattr(builds, "_alive", lambda pid: False)
    builds.save_job(env, builds.Job(id="r1", project="anilist-continue", request="x", status="running",
                                    branch="kai/x-r1", pid=4242, started="2026-11-26T09:00:00"))
    assert "failed" in hb.build_status({}).splitlines()[0]


def test_build_status_no_project_picks_open_over_old_and_newest(env, monkeypatch):
    monkeypatch.setattr(builds, "_alive", lambda pid: True)
    builds.save_job(env, builds.Job(id="o1", project="no-notes", request="old", status="ready",
                                    started="2026-11-01T09:00:00", summary="done long ago"))
    builds.save_job(env, builds.Job(id="f1", project="anilist-continue", request="new", status="finished",
                                    branch="kai/new-f1", started="2026-11-25T09:00:00", summary="added the worker"))
    out = hb.build_status({})
    assert "anilist-continue" in out and "finished" in out.splitlines()[0]
    assert "added the worker" in out


def test_build_status_last_when_all_closed_and_waiting(env):
    builds.save_job(env, builds.Job(id="o1", project="anilist-continue", request="old", status="ready",
                                    started="2026-11-01T09:00:00"))
    builds.save_job(env, builds.Job(id="o2", project="anilist-continue", request="newer", status="stopped",
                                    started="2026-11-10T09:00:00", summary="he stopped it"))
    out = hb.build_status({"project": "anilist-continue"})
    assert "stopped" in out.splitlines()[0] and "he stopped it" in out


def test_build_status_waiting_plan(env):
    hb.build_propose({"project": "anilist-continue", "change": "add worker"})
    out = hb.build_status({})
    assert "waiting" in out.splitlines()[0].lower()


# ---- registration ----
def test_tools_registered_with_schemas():
    assert hands.REGISTRY["project_status"][0] == {"project": (str, True)}
    assert hands.REGISTRY["build_propose"][0] == {"project": (str, True), "change": (str, False)}
    assert hands.REGISTRY["build_status"][0] == {"project": (str, False)}
    for name in ("project_status", "build_propose", "build_status"):
        assert name in hands.MAY_LAUNCH and hands.MAY_LAUNCH[name] == ()
    assert set(hands.MAY_LAUNCH) == set(hands.REGISTRY)


def test_arg_validation_for_new_tools():
    for tool, args in (("project_status", {}), ("project_status", {"project": 3}),
                       ("build_propose", {"project": "a", "extra": "x"}), ("build_status", {"project": ""[:0], "x": 1})):
        with pytest.raises(ArgError):
            hands._check_args(tool, args)
    hands._check_args("build_status", {})
    hands._check_args("build_propose", {"project": "a"})


def test_parse_reply_accepts_new_tools_and_rejects_bad_args():
    ok = '{"steps":[{"tool":"project_status","args":{"project":"anilist-continue"},"covers":"how is it"}],"say":"","actions_heard":1,"filler":[]}'
    assert hands.parse_reply(ok)["steps"][0]["tool"] == "project_status"
    bad = '{"steps":[{"tool":"build_propose","args":{},"covers":"build"}],"say":"","actions_heard":1,"filler":[]}'
    with pytest.raises(ArgError):
        hands.parse_reply(bad)


def test_system_prompt_describes_tools_without_keyword_rules():
    text = hands.build_system({"apps": [], "projects": ["anilist-continue"]})
    for name in ("project_status", "build_propose", "build_status"):
        assert name in text


def test_status_spoken_line_carries_a_short_next_step(env):
    put_kai(env)
    put_next(env, items=(("dark mode", "S"),))
    monkeypatch_none = hb.project_status({"project": "anilist-continue"})
    assert monkeypatch_none.splitlines()[0].endswith("Next: dark mode.")
    assert len(monkeypatch_none.splitlines()[0].split()) <= 12


def test_build_start_says_when_no_plan_waits(env):
    assert "No plan is waiting" in hb.build_start({"project": "anilist-continue"})


def test_build_start_starts_the_waiting_plan_the_room_way(env, monkeypatch):
    from agentic_os import room_router
    hb.build_propose({"project": "anilist-continue", "change": "add an offline service worker"})
    seen = []
    monkeypatch.setattr(room_router, "confirm_project",
                        lambda brain, slug, answer: seen.append((slug, answer)) or ("Started on branch x.", []))
    assert hb.build_start({"project": "anilist-continue"}) == "Started on branch x."
    assert seen == [("anilist-continue", "yes")]


def test_build_start_needs_a_tap_from_the_phone():
    assert "build_start" in hands.PHONE_HELD_TOOLS


def test_build_approve_without_a_waiting_command_says_so(env):
    assert "no command waiting" in hb.build_approve({"project": "anilist-continue", "answer": "yes"})


def test_build_approve_bad_answer_is_arg_error(env):
    with pytest.raises(ArgError):
        hb.build_approve({"project": "anilist-continue", "answer": "maybe"})


def test_build_approve_is_phone_held():
    assert "build_approve" in hands.PHONE_HELD_TOOLS
