"""Integration tests for the Kai project-files system, written from the spec by the tester.
Spec: docs/superpowers/specs/2026-11-26-kai-project-files-design.md
Audit: docs/KAI_DOCS_AUDIT_2026-11-26.md

Everything lives in a temp HOME and a temp brain. No model is called: meeting._complete is a stub.
"""
import json
import os
import subprocess
import sys
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from agentic_os import (builds, hands_brain as hb, hands_tools, managers, meeting, project_files as pf,
                        project_refresh as pr, record, room_index, room_router)

TODAY = date(2026, 11, 26)
NOW = datetime(2026, 11, 26, 10, 0, 0)
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}


# ---- helpers --------------------------------------------------------------------------------
def make_repo(folder: Path, days_ago: int | None) -> Path:
    """A real git repo whose only commit is days_ago days before TODAY (None: no git at all)."""
    folder.mkdir(parents=True, exist_ok=True)
    if days_ago is None:
        return folder
    when = datetime.combine(TODAY - timedelta(days=days_ago), datetime.min.time()).replace(hour=12)
    env = {**os.environ, **GIT_ENV, "GIT_AUTHOR_DATE": when.isoformat(), "GIT_COMMITTER_DATE": when.isoformat()}
    subprocess.run(["git", "init", "-q", str(folder)], check=True, env=env)
    (folder / "f.txt").write_text(f"{days_ago}")
    subprocess.run(["git", "-C", str(folder), "add", "."], check=True, env=env)
    subprocess.run(["git", "-C", str(folder), "commit", "-qm", f"c{days_ago}"], check=True, env=env)
    return folder


def kai_text(slug="alpha", day=TODAY, visibility="public", kind="hobby", glance="Tracks anime.",
             now=("Webapp works", "Android shipped"), blocked="nothing", path=None):
    return pf.render_kai(day, name=slug.title(), slug=slug, kind=kind, visibility=visibility,
                         path=path or f"/x/{slug}", glance=glance, now=list(now), blocked=blocked)


def put_kai(brain, slug="alpha", **kw):
    pf.write_kai(brain, slug, kai_text(slug, **kw))


def put_next(brain, slug="alpha", items=(("offline service worker", "M"), ("dark mode", "S")), day=TODAY):
    pf.write_next(brain, slug, pf.render_next(slug, day, list(items)))


def put_note(brain, slug, body="# Alpha\nstatus: ok\n", path=None):
    p = brain / "projects" / f"{slug}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text((f"**Path:** {path}\n" if path else "") + body)
    return p


def put_manager(brain, slug, band="active", **kw):
    managers.save_manager(brain, managers.Manager(project=slug, band=band, last_contact=kw.pop("last_contact", TODAY), **kw))


@pytest.fixture
def env(tmp_path, monkeypatch):
    home, brain = tmp_path / "home", tmp_path / "brain"
    for d in ("coding-projects", "opencode-projects", "Eagle Eye Networks"):
        (home / d).mkdir(parents=True)
    brain.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setattr(hb, "NOW", lambda: NOW)
    monkeypatch.setattr(managers, "_ntfy_ask", lambda *a, **k: None)
    calls = []

    def no_model(*a, **k):
        calls.append(a)
        raise AssertionError("a model call happened where the spec says none")
    monkeypatch.setattr(meeting, "_complete", no_model)
    return type("Env", (), {"home": home, "brain": brain, "calls": calls, "mp": monkeypatch})


def list_projects(env, **folders):
    """Tell the hands tools which projects exist (the same list Data gives them)."""
    env.mp.setattr(hands_tools, "project_folders", lambda: dict(folders))


REPLY = json.dumps({"glance": "Tracks anime and manga on AniList.", "now": ["Offline mode added"],
                    "blocked": "nothing", "next": [{"text": "ship the service worker", "size": "M"}]})


def stub_model(env, reply=REPLY):
    calls = []

    def fake(brain, chain, system, user, today, reserve=0, tier="cheap"):
        calls.append(user)
        return reply
    env.mp.setattr(meeting, "_complete", fake)
    return calls


# ===== 1. kai.md validity: valid, missing, over limit, stale =====================================
def test_valid_kai_checks_valid(env):
    put_note(env.brain, "alpha")
    put_kai(env.brain)
    put_next(env.brain)
    row = pf.check_projects(env.brain, "alpha")[0]
    assert row.status == "valid" and row.problems == []


def test_missing_kai_checks_missing(env):
    put_note(env.brain, "alpha")
    assert pf.check_projects(env.brain, "alpha")[0].status == "missing"


def test_over_word_limit_kai_is_rejected_and_not_written(env):
    long_text = kai_text(glance=" ".join(["word"] * 61))  # glance limit is 60
    with pytest.raises(pf.ProjectFileError):
        pf.write_kai(env.brain, "alpha", long_text)
    assert pf.read_kai(env.brain, "alpha") is None
    assert any(p.reason == "over_words" for p in pf.validate_kai(long_text, "alpha"))


def test_kai_at_exactly_the_word_limit_is_valid_and_one_more_is_not(env):
    full = kai_text(glance=" ".join(["g"] * 60), now=[" ".join(["n"] * 20)] * 3, blocked=" ".join(["b"] * 30))
    assert pf.body_words(full) == pf.KAI_MAX_WORDS
    assert pf.validate_kai(full, "alpha") == []
    one_more = kai_text(glance=" ".join(["g"] * 61), now=[" ".join(["n"] * 20)] * 3, blocked=" ".join(["b"] * 30))
    assert any(p.reason == "over_words" for p in pf.validate_kai(one_more, "alpha"))


def test_over_limit_file_on_disk_is_flagged_over_limit(env):
    p = pf.file_path(env.brain, "alpha", "kai.md")
    p.parent.mkdir(parents=True)
    p.write_text(kai_text(glance=" ".join(["w"] * 80)))
    assert pf.check_projects(env.brain, "alpha")[0].status == "over-limit"


def test_old_failed_write_keeps_previous_good_file(env):
    put_kai(env.brain)
    before = pf.read_kai(env.brain, "alpha")
    with pytest.raises(pf.ProjectFileError):
        pf.write_kai(env.brain, "alpha", kai_text(glance=" ".join(["w"] * 90)))
    assert pf.read_kai(env.brain, "alpha") == before


def test_next_md_over_ten_open_items_rejected(env):
    items = [(f"step {i}", "S") for i in range(11)]
    with pytest.raises(pf.ProjectFileError):
        pf.write_next(env.brain, "alpha", pf.render_next("alpha", TODAY, items))


def test_slug_mismatch_and_bad_slug(env):
    assert any(p.reason == "slug_mismatch" for p in pf.validate_kai(kai_text("beta"), "alpha"))
    for bad in ("../x", "a/b", "", "A B"):
        with pytest.raises(pf.ProjectFileError):
            pf.check_slug(bad)


def test_over_limit_kai_falls_back_to_note_for_readers(env):
    put_note(env.brain, "alpha", body="# Alpha\nstatus: ok\n2026-11-02 NOTE-FALLBACK-ENTRY\n")
    p = pf.file_path(env.brain, "alpha", "kai.md")
    p.parent.mkdir(parents=True)
    p.write_text(kai_text(glance=" ".join(["w"] * 80)))
    assert managers.kai_files(env.brain, "alpha") == (None, None)
    assert "NOTE-FALLBACK-ENTRY" in managers.project_facts(env.brain, "alpha", TODAY)


def test_kai_older_than_last_commit_is_flagged_in_facts(env):
    repo = make_repo(env.home / "coding-projects" / "alpha", 1)
    put_note(env.brain, "alpha", path=repo)
    put_kai(env.brain, day=TODAY - timedelta(days=20))
    facts = managers.project_facts(env.brain, "alpha", TODAY)
    assert "older than the last commit" in facts
    assert "2026-11-06" in facts and "as of 2026-11-06" in facts


def test_kai_newer_than_last_commit_has_no_warning(env):
    repo = make_repo(env.home / "coding-projects" / "alpha", 20)
    put_note(env.brain, "alpha", path=repo)
    put_kai(env.brain, day=TODAY)
    assert "older than the last commit" not in managers.project_facts(env.brain, "alpha", TODAY)


# ===== 2. band from dates ======================================================================
@pytest.mark.parametrize("days,band", [(0, "active"), (14, "active"), (15, "cooling"), (30, "cooling"),
                                       (31, "stale")])
def test_band_edges_from_commit(env, days, band):
    make_repo(env.home / "coding-projects" / "alpha", days)
    put_note(env.brain, "alpha")
    m = managers.Manager(project="alpha", band="active", last_contact=TODAY)
    assert managers.computed_band(env.brain, m, TODAY) == band


def test_band_uses_newest_of_commit_session_and_build(env):
    make_repo(env.home / "coding-projects" / "alpha", 60)
    put_note(env.brain, "alpha")
    m = managers.Manager(project="alpha", band="stale", last_contact=TODAY - timedelta(days=90),
                         last_session=TODAY - timedelta(days=3))
    assert managers.computed_band(env.brain, m, TODAY) == "active"
    m.last_session = TODAY - timedelta(days=20)
    assert managers.computed_band(env.brain, m, TODAY) == "cooling"
    builds.save_job(env.brain, builds.Job(id="b1", project="alpha", request="x", status="stopped",
                                          started=(TODAY - timedelta(days=2)).isoformat() + "T09:00:00"))
    assert managers.computed_band(env.brain, m, TODAY) == "active"


def test_note_file_date_does_not_count_as_activity(env):
    make_repo(env.home / "coding-projects" / "alpha", 40)
    put_note(env.brain, "alpha")  # note mtime is fresh
    m = managers.Manager(project="alpha", band="active", last_contact=TODAY)
    assert managers.computed_band(env.brain, m, TODAY) == "stale"


def test_unknown_folder_project_band_is_unknown(env):
    put_note(env.brain, "nofolder")
    m = managers.Manager(project="nofolder", band="active", last_contact=TODAY)
    assert managers.computed_band(env.brain, m, TODAY) == "unknown"


@pytest.mark.parametrize("pin", ["blocked", "completed", "hard_completed"])
def test_pin_beats_dates(env, pin):
    make_repo(env.home / "coding-projects" / "alpha", 90)
    m = managers.Manager(project="alpha", band=pin, last_contact=TODAY)
    assert managers.computed_band(env.brain, m, TODAY) is None


def test_refresh_bands_writes_daily_and_fixes_wrong_band(env):
    make_repo(env.home / "coding-projects" / "alpha", 2)   # git says active
    make_repo(env.home / "coding-projects" / "beta", 50)   # git says stale
    for s, wrong in (("alpha", "stale"), ("beta", "active")):
        put_note(env.brain, s)
        put_manager(env.brain, s, wrong)
    changes = managers.refresh_bands(env.brain, TODAY)
    assert {c[0] for c in changes} == {"alpha", "beta"}
    assert managers.load_manager(env.brain, "alpha", TODAY).band == "active"
    assert managers.load_manager(env.brain, "beta", TODAY).band == "stale"
    assert managers.refresh_bands(env.brain, TODAY) == []  # second run changes nothing


def test_band_for_folder_with_spaces(env):
    make_repo(env.home / "coding-projects" / "my cool proj", 3)
    put_note(env.brain, "spacey", path=env.home / "coding-projects" / "my cool proj")
    m = managers.Manager(project="spacey", band="stale", last_contact=TODAY)
    assert managers.computed_band(env.brain, m, TODAY) == "active"


# ===== 3. project_status (no model call) =========================================================
def test_status_says_as_of_date_and_flags_older_than_commit(env):
    list_projects(env, alpha=str(env.home / "coding-projects" / "alpha"))
    put_kai(env.brain, day=date(2026, 7, 1))
    put_next(env.brain)
    put_manager(env.brain, "alpha", "stale")
    env.mp.setattr(hb, "LAST_COMMIT", lambda f: date(2026, 7, 27))
    out = hb.project_status({"project": "alpha"})
    assert "as of 2026-07-01" in out
    assert "older than the last commit" in out
    assert "offline service worker" in out
    assert env.calls == []


def test_status_current_file_not_flagged(env):
    list_projects(env, alpha=str(env.home / "coding-projects" / "alpha"))
    put_kai(env.brain, day=TODAY)
    put_next(env.brain)
    env.mp.setattr(hb, "LAST_COMMIT", lambda f: date(2026, 7, 27))
    out = hb.project_status({"project": "alpha"})
    assert "as of 2026-11-26" in out and "older" not in out.lower()


def test_status_when_kai_missing_says_so_and_does_not_invent(env):
    list_projects(env, alpha=str(env.home / "coding-projects" / "alpha"))
    env.mp.setattr(hb, "LAST_COMMIT", lambda f: None)
    out = hb.project_status({"project": "alpha"})
    assert "no status file" in out.lower()
    assert "as of" not in out


def test_status_when_kai_is_huge_does_not_crash(env):
    list_projects(env, alpha=str(env.home / "coding-projects" / "alpha"))
    p = pf.file_path(env.brain, "alpha", "kai.md")
    p.parent.mkdir(parents=True)
    p.write_text("x" * 20000)
    env.mp.setattr(hb, "LAST_COMMIT", lambda f: None)
    assert "size limit" in hb.project_status({"project": "alpha"})


# ===== 4. build_propose refusals =================================================================
def refused_and_clean(env, slug, needle):
    out = hb.build_propose({"project": slug, "change": "do a thing"})
    assert needle in out.lower(), out
    assert builds.list_jobs(env.brain) == []


def test_propose_refuses_work_project(env):
    folder = env.home / "Eagle Eye Networks" / "videosearch"
    folder.mkdir()
    list_projects(env, videosearch=str(folder))
    refused_and_clean(env, "videosearch", "work project")


def test_propose_refuses_work_kind_in_kai(env):
    folder = env.home / "coding-projects" / "alpha"
    folder.mkdir()
    list_projects(env, alpha=str(folder))
    put_kai(env.brain, kind="work")
    refused_and_clean(env, "alpha", "work project")


def test_propose_refuses_never_push_repo(env):
    folder = env.home / "coding-projects" / "blue-ocean"
    folder.mkdir()
    list_projects(env, **{"blue-ocean": str(folder)})
    refused_and_clean(env, "blue-ocean", "never-push")


def test_propose_refuses_local_only_project(env):
    folder = env.home / "coding-projects" / "alpha"
    folder.mkdir()
    list_projects(env, alpha=str(folder))
    put_kai(env.brain, visibility="local-only")
    refused_and_clean(env, "alpha", "local-only")


def test_propose_refuses_when_no_folder(env):
    list_projects(env, ghost=str(env.home / "coding-projects" / "ghost"))  # folder not on disk
    refused_and_clean(env, "ghost", "no folder")


def test_propose_refuses_when_build_already_open(env):
    folder = env.home / "coding-projects" / "alpha"
    folder.mkdir()
    list_projects(env, alpha=str(folder))
    builds.save_job(env.brain, builds.Job(id="r1", project="alpha", request="x", status="running",
                                          pid=os.getpid(), started=NOW.isoformat()))
    out = hb.build_propose({"project": "alpha", "change": "more"})
    assert "already has a build" in out
    assert [j.id for j in builds.list_jobs(env.brain)] == ["r1"]


def test_propose_ok_saves_waiting_plan_and_runs_nothing(env):
    folder = env.home / "coding-projects" / "alpha"
    folder.mkdir()
    list_projects(env, alpha=str(folder))
    put_kai(env.brain)
    put_next(env.brain)

    def no_proc(*a, **k):
        raise AssertionError("a process started")
    env.mp.setattr(subprocess, "Popen", no_proc)
    out = hb.build_propose({"project": "alpha"})  # no change: first open next step
    jobs = builds.list_jobs(env.brain)
    assert len(jobs) == 1 and jobs[0].status == builds.WAITING
    assert "offline service worker" in jobs[0].request and "Not started" in out
    assert env.calls == []


def test_propose_without_next_steps_asks_what_to_build(env):
    folder = env.home / "coding-projects" / "alpha"
    folder.mkdir()
    list_projects(env, alpha=str(folder))
    assert "no next step" in hb.build_propose({"project": "alpha"}).lower()
    assert builds.list_jobs(env.brain) == []


def test_propose_works_for_path_with_spaces_but_work_folder_with_spaces_refused(env):
    spaced = env.home / "coding-projects" / "my cool proj"
    spaced.mkdir()
    work = env.home / "Eagle Eye Networks" / "other work"
    work.mkdir()
    list_projects(env, spacey=str(spaced), other=str(work))
    put_note(env.brain, "spacey", path=spaced)
    assert "Build plan saved" in hb.build_propose({"project": "spacey", "change": "x"})
    assert "work project" in hb.build_propose({"project": "other", "change": "x"})


# ===== 5. phone card flow ========================================================================
@pytest.fixture
def card_env(env):
    folder = env.home / "coding-projects" / "alpha"
    folder.mkdir()
    put_note(env.brain, "alpha", path=folder)
    started = []

    class P:
        pid = 4242

    def spawn(argv, **kw):
        started.append(argv)
        return P()
    env.mp.setattr(builds.dispatch, "create_dispatch_worktree", lambda *a, **k: env.home / "wt")
    env.spawn, env.started = spawn, started
    return env


def one_card(env):
    cards = builds.issue_cards(env.brain, 1000.0)
    assert len(cards) == 1
    return cards[0]


def test_card_start_starts_build_once(card_env):
    e = card_env
    builds.propose_job(e.brain, "alpha", "add dark mode", "plan", NOW.isoformat())
    c = one_card(e)
    assert c["kind"] == "build_start" and "dark mode" in c["text"]
    ok, line, say, spoken = builds.answer_card(e.brain, c["id"], "yes", NOW.isoformat(), 1001.0, spawn=e.spawn)
    assert ok and "Build started" in line
    assert len(e.started) == 1
    assert [j.status for j in builds.list_jobs(e.brain, "alpha")] == ["running"]


def test_card_replayed_is_refused_and_starts_nothing_twice(card_env):
    e = card_env
    builds.propose_job(e.brain, "alpha", "add dark mode", "plan", NOW.isoformat())
    c = one_card(e)
    builds.answer_card(e.brain, c["id"], "yes", NOW.isoformat(), 1001.0, spawn=e.spawn)
    ok, line, *_ = builds.answer_card(e.brain, c["id"], "yes", NOW.isoformat(), 1002.0, spawn=e.spawn)
    assert not ok and "old" in line.lower()
    assert len(e.started) == 1


def test_card_drop_stops_plan(card_env):
    e = card_env
    builds.propose_job(e.brain, "alpha", "add dark mode", "plan", NOW.isoformat())
    c = one_card(e)
    ok, line, *_ = builds.answer_card(e.brain, c["id"], "no", NOW.isoformat(), 1001.0, spawn=e.spawn)
    assert ok and "dropped" in line.lower() and e.started == []
    assert builds.waiting_jobs(e.brain, "alpha") == []


def test_card_expired_is_refused_and_plan_stays_waiting(card_env):
    e = card_env
    builds.propose_job(e.brain, "alpha", "add dark mode", "plan", NOW.isoformat())
    c = one_card(e)
    ok, line, *_ = builds.answer_card(e.brain, c["id"], "yes", NOW.isoformat(),
                                      1000.0 + builds.CARD_TTL_S + 1, spawn=e.spawn)
    assert not ok and e.started == [] and len(builds.waiting_jobs(e.brain, "alpha")) == 1


def test_card_unknown_id_refused(card_env):
    ok, line, *_ = builds.answer_card(card_env.brain, "nope1234", "yes", NOW.isoformat(), 1.0, spawn=card_env.spawn)
    assert not ok and card_env.started == []


def test_card_for_replaced_plan_is_refused(card_env):
    e = card_env
    builds.propose_job(e.brain, "alpha", "first", "plan", NOW.isoformat())
    c = one_card(e)
    builds.propose_job(e.brain, "alpha", "second", "plan", NOW.isoformat())
    ok, line, *_ = builds.answer_card(e.brain, c["id"], "yes", NOW.isoformat(), 1001.0, spawn=e.spawn)
    assert not ok and "changed" in line.lower() and e.started == []


def test_issue_cards_never_sends_a_second_card_for_same_plan(card_env):
    e = card_env
    builds.propose_job(e.brain, "alpha", "add dark mode", "plan", NOW.isoformat())
    assert len(builds.issue_cards(e.brain, 1000.0)) == 1
    assert builds.issue_cards(e.brain, 1005.0) == []


def finished_job(brain):
    builds.save_job(brain, builds.Job(id="f1", project="alpha", request="x", status="finished",
                                      summary="did it", started=NOW.isoformat()))


def test_card_ready_marks_job_ready(card_env):
    e = card_env
    finished_job(e.brain)
    c = one_card(e)
    assert c["kind"] == "build_ready"
    ok, line, *_ = builds.answer_card(e.brain, c["id"], "yes", NOW.isoformat(), 1001.0)
    assert ok and "ready for review" in line
    assert builds.list_jobs(e.brain, "alpha")[0].status == "ready"


def test_card_not_yet_leaves_job_finished(card_env):
    e = card_env
    finished_job(e.brain)
    c = one_card(e)
    ok, line, *_ = builds.answer_card(e.brain, c["id"], "no", NOW.isoformat(), 1001.0)
    assert ok and "finished" in line
    assert builds.list_jobs(e.brain, "alpha")[0].status == "finished"


def test_ready_card_for_job_that_changed_is_refused(card_env):
    e = card_env
    finished_job(e.brain)
    c = one_card(e)
    j = builds.list_jobs(e.brain, "alpha")[0]
    j.status = "stopped"
    builds.save_job(e.brain, j)
    ok, line, *_ = builds.answer_card(e.brain, c["id"], "yes", NOW.isoformat(), 1001.0)
    assert not ok and builds.list_jobs(e.brain, "alpha")[0].status == "stopped"


def test_card_start_on_work_project_never_starts(card_env):
    e = card_env
    wf = e.home / "Eagle Eye Networks" / "videosearch"
    wf.mkdir()
    put_note(e.brain, "videosearch", path=wf)
    builds.propose_job(e.brain, "videosearch", "x", "plan", NOW.isoformat())
    c = one_card(e)
    ok, *_ = builds.answer_card(e.brain, c["id"], "yes", NOW.isoformat(), 1001.0, spawn=e.spawn)
    assert not ok and e.started == []


# ===== 6. refresher ==============================================================================
def seed_project(env, slug="alpha", commit_days=None, updated=date(2026, 11, 20), note_mtime=date(2026, 11, 1)):
    folder = make_repo(env.home / "coding-projects" / slug, commit_days)
    note = put_note(env.brain, slug, path=folder)
    ts = datetime.combine(note_mtime, datetime.min.time()).timestamp()
    os.utime(note, (ts, ts))
    put_kai(env.brain, slug, day=updated)
    put_next(env.brain, slug, day=updated)
    # make the file mtimes old so only real new facts count
    for name in ("kai.md", "next.md"):
        p = pf.file_path(env.brain, slug, name)
        old = datetime.combine(updated, datetime.min.time()).timestamp()
        os.utime(p, (old, old))
    return folder


def test_refresher_skips_when_no_fact_is_newer(env):
    seed_project(env, commit_days=10)  # commit 2026-11-16, kai updated 2026-11-20
    calls = stub_model(env)
    res = pr.refresh_project(env.brain, "alpha", TODAY, chain=None)
    assert res.action == "skipped" and "no new facts" in res.reason
    assert calls == [] and res.tokens == 0


def test_refresher_runs_when_a_commit_is_newer(env):
    seed_project(env, commit_days=1)  # commit 2026-11-25 > updated 2026-11-20
    calls = stub_model(env)
    res = pr.refresh_project(env.brain, "alpha", TODAY, chain=None)
    assert res.action == "refreshed" and len(calls) == 1
    kai = pf.read_kai(env.brain, "alpha")
    assert "Offline mode added" in kai and "updated: 2026-11-26" in kai
    assert "ship the service worker" in pf.read_next(env.brain, "alpha")
    assert pf.validate_kai(kai, "alpha") == []


def test_refresher_writes_through_both_locks(env):
    seed_project(env, commit_days=1)
    stub_model(env)
    taken = []
    real = pr.file_lock

    from contextlib import contextmanager

    @contextmanager
    def spy(brain, slug, name):
        with real(brain, slug, name):
            taken.append(name)
            yield
    env.mp.setattr(pr, "file_lock", spy)
    assert pr.refresh_project(env.brain, "alpha", TODAY, None).action == "refreshed"
    assert set(taken) == {"kai.md", "next.md"}


def test_refresher_cannot_write_while_another_writer_holds_the_lock(env):
    seed_project(env, commit_days=1)
    stub_model(env)
    env.mp.setattr(pr, "LOCK_WAIT_S", 0.3)
    before = pf.read_kai(env.brain, "alpha")
    with pr.file_lock(env.brain, "alpha", "kai.md"):
        res = pr.refresh_project(env.brain, "alpha", TODAY, None)
    assert res.action == "failed"
    assert pf.read_kai(env.brain, "alpha") == before


def test_refresher_logs_receipt_and_undo_restores_old_text(env):
    seed_project(env, commit_days=1)
    stub_model(env)
    old_kai, old_next = pf.read_kai(env.brain, "alpha"), pf.read_next(env.brain, "alpha")
    res = pr.refresh_project(env.brain, "alpha", TODAY, None)
    assert "Undo?" in res.receipt
    rows = [r for r in record.read_ledger(env.brain) if r.get("kind") == "refresh"]
    assert len(rows) == 1 and rows[0]["project"] == "alpha"
    record.undo(env.brain, TODAY)
    assert pf.read_kai(env.brain, "alpha") == old_kai
    assert pf.read_next(env.brain, "alpha") == old_next


def test_refresher_bad_model_reply_writes_nothing(env):
    seed_project(env, commit_days=1)
    stub_model(env, reply="sorry, no json")
    before = pf.read_kai(env.brain, "alpha")
    res = pr.refresh_project(env.brain, "alpha", TODAY, None)
    assert res.action == "failed" and pf.read_kai(env.brain, "alpha") == before
    assert [r for r in record.read_ledger(env.brain) if r.get("kind") == "refresh"] == []


def test_refresher_trims_overlong_model_reply_to_limits(env):
    seed_project(env, commit_days=1)
    big = json.dumps({"glance": " ".join(["w"] * 200), "now": [" ".join(["n"] * 90)] * 6,
                      "blocked": " ".join(["b"] * 90), "next": [{"text": "t " * 50, "size": "XL"}] * 15})
    stub_model(env, reply=big)
    res = pr.refresh_project(env.brain, "alpha", TODAY, None)
    assert res.action == "refreshed"
    assert pf.validate_kai(pf.read_kai(env.brain, "alpha"), "alpha") == []
    assert pf.validate_next(pf.read_next(env.brain, "alpha"), "alpha") == []


def test_refresher_daily_limit_is_ten(env):
    seed_project(env, commit_days=1)
    calls = stub_model(env)
    rows = [{"id": f"r{i}", "batch": f"r{i}", "t": f"{TODAY.isoformat()}T08:00:0{i % 10}", "project": f"p{i}",
             "kind": "refresh", "quote": "q", "source": "s", "changes": [], "snaps": [], "undone": False}
            for i in range(pr.DAILY_LIMIT)]
    record._append_entries(env.brain, rows)
    res = pr.refresh_project(env.brain, "alpha", TODAY, None)
    assert res.action == "skipped" and calls == []


def test_refresher_never_touches_a_work_project(env):
    folder = env.home / "Eagle Eye Networks" / "videosearch"
    folder.mkdir()
    put_note(env.brain, "videosearch", path=folder)
    calls = stub_model(env)
    res = pr.refresh_project(env.brain, "videosearch", TODAY, None, create=True)
    assert res.action == "skipped" and calls == []
    assert not (pf.projects_dir(env.brain) / "videosearch").exists()


def test_refresher_skips_done_meta_and_folder_notes(env):
    seed_project(env, commit_days=1)
    put_manager(env.brain, "alpha", "completed")
    put_note(env.brain, "metaone", body="type: meta\n# M\n")
    put_note(env.brain, "coding-projects", body="# folder\n")
    calls = stub_model(env)
    for s in ("alpha", "metaone", "coding-projects"):
        assert pr.refresh_project(env.brain, s, TODAY, None, create=True).action == "skipped"
    assert calls == []


def test_refresher_without_kai_does_nothing_unless_named(env):
    make_repo(env.home / "coding-projects" / "alpha", 1)
    put_note(env.brain, "alpha")
    calls = stub_model(env)
    assert pr.refresh_project(env.brain, "alpha", TODAY, None).action == "skipped"
    assert calls == []
    assert pr.refresh_project(env.brain, "alpha", TODAY, None, create=True).action == "created"
    assert pf.validate_kai(pf.read_kai(env.brain, "alpha"), "alpha") == []


def test_created_kai_is_private_by_default(env):
    make_repo(env.home / "coding-projects" / "alpha", 1)
    put_note(env.brain, "alpha")
    stub_model(env)
    pr.refresh_project(env.brain, "alpha", TODAY, None, create=True)
    assert "visibility: private" in pf.read_kai(env.brain, "alpha")


# ===== 7. concurrency ============================================================================
def test_concurrent_locked_writers_leave_a_valid_file(env):
    put_kai(env.brain)
    errors = []

    def writer(i):
        try:
            for j in range(15):
                with pr.file_lock(env.brain, "alpha", "kai.md"):
                    pf.write_kai(env.brain, "alpha", kai_text(glance=f"writer {i} round {j}"))
        except Exception as e:  # pragma: no cover
            errors.append(repr(e))
    ts = [threading.Thread(target=writer, args=(i,)) for i in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert errors == []
    assert pf.validate_kai(pf.read_kai(env.brain, "alpha"), "alpha") == []
    assert [p.name for p in (pf.projects_dir(env.brain) / "alpha").iterdir() if p.name.startswith(".tmp-pf")] == []


def test_reader_never_sees_a_half_written_file(env):
    put_kai(env.brain, glance="one one one")
    stop, bad = threading.Event(), []

    def writer():
        i = 0
        while not stop.is_set():
            pf.write_kai(env.brain, "alpha", kai_text(glance=("alpha " if i % 2 else "beta ") * 30))
            i += 1
    t = threading.Thread(target=writer)
    t.start()
    try:
        for _ in range(300):
            text = pf.read_kai(env.brain, "alpha")
            if pf.validate_kai(text, "alpha"):
                bad.append(text)
    finally:
        stop.set()
        t.join()
    assert bad == []


def test_lock_serialises_processes(env, tmp_path):
    counter = tmp_path / "counter.txt"
    counter.write_text("0")
    code = (
        "import sys; from pathlib import Path\n"
        "from agentic_os import project_refresh as pr\n"
        "brain=Path(sys.argv[1]); c=Path(sys.argv[2])\n"
        "for _ in range(25):\n"
        "    with pr.file_lock(brain,'alpha','kai.md'):\n"
        "        n=int(c.read_text()); c.write_text(str(n+1))\n")
    procs = [subprocess.Popen([sys.executable, "-c", code, str(env.brain), str(counter)]) for _ in range(4)]
    assert [p.wait(timeout=60) for p in procs] == [0, 0, 0, 0]
    assert counter.read_text() == "100"


def test_slow_lock_holder_times_out_instead_of_hanging(env):
    env.mp.setattr(pr, "LOCK_WAIT_S", 0.2)
    with pr.file_lock(env.brain, "alpha", "next.md"):
        with pytest.raises(TimeoutError):
            with pr.file_lock(env.brain, "alpha", "next.md"):
                pass


# ===== 8. readers: newest entry, index, project_context ==========================================
def long_note(entries=120):
    lines = ["# Alpha", "status: ok", ""]
    for i in range(entries):
        d = date(2026, 6, 1) + timedelta(days=i)
        if d > date(2026, 11, 20):
            break
        lines.append(f"## {d.isoformat()}\nDid thing {i}. " + "filler " * 40)
    lines.append("## 2026-11-20\nNEWEST-ENTRY-MARKER shipped offline mode.")
    return "\n".join(lines) + "\n"


def test_facts_without_kai_show_newest_entry_of_long_note(env):
    body = long_note()
    assert len(body) > 3 * managers.NOTE_CAP
    put_note(env.brain, "alpha", body=body)
    facts = managers.project_facts(env.brain, "alpha", TODAY)
    assert "NEWEST-ENTRY-MARKER" in facts
    assert "2026-11-20" in facts.splitlines()[0]  # "as of" the newest entry, not the file date
    assert len(facts) < managers.NOTE_CAP + 400


def test_project_context_has_newest_entry_when_kai_missing(env):
    put_note(env.brain, "alpha", body=long_note())
    assert "NEWEST-ENTRY-MARKER" in room_router.project_context(env.brain, "alpha", TODAY)


def test_project_context_prefers_kai_over_note_when_valid(env):
    put_note(env.brain, "alpha", body=long_note())
    put_kai(env.brain, glance="KAI-GLANCE-HERE")
    ctx = room_router.project_context(env.brain, "alpha", TODAY)
    assert "KAI-GLANCE-HERE" in ctx


def test_index_rows_uses_kai_kind_and_flags_kai(env):
    make_repo(env.home / "coding-projects" / "alpha", 3)
    put_note(env.brain, "alpha")
    put_manager(env.brain, "alpha")
    put_kai(env.brain, kind="freelance")
    put_manager(env.brain, "beta")
    put_note(env.brain, "beta")
    rows = {r["slug"]: r for r in room_index.index_rows(env.brain, TODAY)}
    assert rows["alpha"]["kai"] is True and rows["alpha"]["kind"] == "freelance"
    assert rows["beta"]["kai"] is False
    assert rows["alpha"]["path"].endswith("alpha")


def test_index_rows_skip_hard_completed(env):
    put_note(env.brain, "gone")
    put_manager(env.brain, "gone", "hard_completed")
    assert room_index.index_rows(env.brain, TODAY) == []


# ===== 9. reminder cap: 2 new stale reminders a day ==============================================
def stale_mgr(brain, slug, **kw):
    put_manager(brain, slug, "stale", last_contact=TODAY - timedelta(days=60), **kw)


def run_tick(env, now):
    sent = []
    fired = managers.tick(env.brain, now, lambda: None, lambda t, b: sent.append((t, b)), lambda: "other",
                          present_fn=lambda: True)
    return fired, sent


def test_only_two_new_stale_reminders_a_day(env):
    for s in ("s1", "s2", "s3", "s4", "s5"):
        stale_mgr(env.brain, s)
    fired, _ = run_tick(env, datetime(2026, 11, 26, 9, 0))
    assert len(fired) == 2
    fired2, _ = run_tick(env, datetime(2026, 11, 26, 15, 0))
    assert fired2 == []


def test_stale_cap_resets_next_day(env):
    for s in ("s1", "s2", "s3", "s4", "s5"):
        stale_mgr(env.brain, s)
    run_tick(env, datetime(2026, 11, 26, 9, 0))
    fired, _ = run_tick(env, datetime(2026, 11, 27, 9, 0))
    assert len(fired) == 2


def test_stale_cap_counts_stale_already_reminded_today(env):
    put_manager(env.brain, "done1", "stale", last_contact=TODAY - timedelta(days=60), last_reminded=TODAY)
    put_manager(env.brain, "done2", "stale", last_contact=TODAY - timedelta(days=60), last_reminded=TODAY)
    stale_mgr(env.brain, "late")
    put_manager(env.brain, "act", "active", session_pending=True)
    fired, _ = run_tick(env, datetime(2026, 11, 26, 9, 0))
    assert fired == ["act"]  # the stale one waits, the active one still goes


# ===== 10. no private text bound for public places ===============================================
def snapshot(folder: Path):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*") if ".git/" not in str(p) and p.is_file())


def test_refresh_writes_nothing_inside_the_project_repo(env):
    folder = seed_project(env, commit_days=1)
    stub_model(env)
    before = snapshot(folder)
    assert pr.refresh_project(env.brain, "alpha", TODAY, None).action == "refreshed"
    assert snapshot(folder) == before
    assert str(pf.file_path(env.brain, "alpha", "kai.md")).startswith(str(env.brain))


def test_project_files_cannot_be_written_outside_brain(env, tmp_path):
    for bad in ("../../escape", "/etc/x", "a/../b"):
        with pytest.raises(pf.ProjectFileError):
            pf.write_kai(env.brain, bad, kai_text("alpha"))
    assert not (tmp_path / "escape").exists()


def test_work_words_in_a_hobby_kai_are_cut_before_a_model_sees_them(env):
    wf = env.home / "Eagle Eye Networks" / "videosearch"
    wf.mkdir()
    put_note(env.brain, "videosearch", path=wf)
    put_manager(env.brain, "videosearch")
    put_note(env.brain, "alpha")
    put_manager(env.brain, "alpha")
    put_kai(env.brain, glance="Reuses ideas from the Eagle Eye videosearch work and EEN code.")
    ctx = room_router.project_context(env.brain, "alpha", TODAY)
    low = ctx.lower()
    assert "eagle eye" not in low and "videosearch" not in low and "een " not in low.replace("seen ", "")


def test_work_project_is_name_and_band_only_in_the_index(env):
    wf = env.home / "Eagle Eye Networks" / "videosearch"
    wf.mkdir()
    put_note(env.brain, "videosearch", path=wf, body="# Videosearch\nsecret roadmap SECRET-WORK-TEXT\n")
    put_manager(env.brain, "videosearch")
    put_kai(env.brain, "videosearch", kind="work", glance="SECRET-WORK-TEXT inside kai")
    lines = room_index.build_index(env.brain, TODAY)
    work = [ln for ln in lines if ln.startswith("videosearch")]
    assert work == ["videosearch [active] (work project)"]
    assert not any("SECRET-WORK-TEXT" in ln for ln in lines)


def test_planted_work_kai_is_not_spoken_by_project_status(env):
    wf = env.home / "Eagle Eye Networks" / "videosearch"
    wf.mkdir()
    list_projects(env, videosearch=str(wf))
    put_kai(env.brain, "videosearch", kind="work", glance="SECRET-WORK-TEXT inside kai")
    env.mp.setattr(hb, "LAST_COMMIT", lambda f: None)
    assert "SECRET-WORK-TEXT" not in hb.project_status({"project": "videosearch"})


def test_refresh_prompt_for_hobby_project_has_no_work_words(env):
    wf = env.home / "Eagle Eye Networks" / "videosearch"
    wf.mkdir()
    put_note(env.brain, "videosearch", path=wf)
    seed_project(env, commit_days=1)
    note = env.brain / "projects" / "alpha.md"
    note.write_text(note.read_text() + "\nCopied a trick from Eagle Eye videosearch at EEN.\n")
    calls = stub_model(env)
    pr.refresh_project(env.brain, "alpha", TODAY, None)
    assert calls and not any(w in calls[0].lower() for w in ("eagle eye", "videosearch"))


# ===== 11. empty brain, odd inputs ===============================================================
def test_empty_brain_everything_degrades_cleanly(env):
    assert pf.known_slugs(env.brain) == []
    assert pf.check_projects(env.brain) == []
    assert pf.summarize([]) == {"valid": 0, "missing": 0, "invalid": 0, "over-limit": 0}
    assert managers.list_managers(env.brain, TODAY) == []
    assert managers.band_disagreements(env.brain, TODAY) == []
    assert managers.refresh_bands(env.brain, TODAY) == []
    assert room_index.index_rows(env.brain, TODAY) == []
    assert room_index.build_index(env.brain, TODAY) == []
    assert managers.project_facts(env.brain, "alpha", TODAY) == ""
    assert managers.kai_files(env.brain, "alpha") == (None, None)


def test_brain_dir_missing_entirely(env, tmp_path):
    ghost = tmp_path / "does-not-exist"
    assert pf.known_slugs(ghost) == []
    assert pf.read_kai(ghost, "alpha") is None
    assert managers.project_facts(ghost, "alpha", TODAY) == ""


def test_empty_brain_status_and_tick_do_not_crash(env):
    list_projects(env, alpha=str(env.home / "coding-projects" / "alpha"))
    env.mp.setattr(hb, "LAST_COMMIT", lambda f: None)
    assert "no status file" in hb.project_status({"project": "alpha"}).lower()
    fired, sent = run_tick(env, datetime(2026, 11, 26, 9, 0))
    assert fired == [] and sent == []


def test_refresh_run_on_empty_brain_returns_zero(env):
    class A:
        slug = None
        dry_run = False
    assert pr.run(A(), env.brain, lambda: None) == 0
    assert env.calls == []


def test_path_with_spaces_roundtrips_through_kai_and_resolver(env):
    spaced = env.home / "coding-projects" / "my cool proj"
    spaced.mkdir()
    put_note(env.brain, "spacey", path=spaced)
    put_kai(env.brain, "spacey", path=str(spaced))
    _, head, _ = pf._parse_kai(pf.read_kai(env.brain, "spacey"))
    assert head["path"] == str(spaced)
    assert pf.resolve_folder(env.brain, "spacey") == str(spaced)
    assert pf.check_projects(env.brain, "spacey")[0].folder == str(spaced)


def test_multiline_model_text_cannot_break_kai_layout(env):
    t = pf.render_kai(TODAY, name="A\n## Now", slug="alpha", kind="hobby", visibility="public",
                      path="/x\n/y", glance="line1\n## Blocked on\nfake", now=["a\nb"], blocked="x\ny")
    assert pf.validate_kai(t, "alpha") == []
    assert len([ln for ln in t.splitlines() if ln.startswith("## ")]) == 3
