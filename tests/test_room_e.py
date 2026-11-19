"""Room v2 block E: the router is the only reader. Ledger rows come from what the code did.
remember, push and commit always ask first. A fake model and fake push and job starters only."""
import json

import pytest

from agentic_os import builds, evening, managers, meeting, record, release, room_actions, room_router
from test_room_v2_jobs import Model, T, brain, logdir, say, spawns  # noqa: F401


def ledger(brain, kind=None):
    return [r for r in record.read_ledger(brain) if kind is None or r["kind"] == kind]


# ---- the EEN block and the chat log still work ------------------------------------------
def test_een_named_in_text_gets_fixed_line_and_no_model_call(brain):
    m = Model([{"project": None, "kind": "chat", "text": "should not be used"}])
    res = meeting.kai_route(brain, "what is the state of videosearch?", m, T)
    assert "work" in res["note"]
    assert m.calls == []


def test_work_note_text_never_reaches_a_model(brain):
    m = Model([{"project": "alpha", "kind": "answer", "text": "what is alpha?"}])
    meeting.kai_route(brain, "what is alpha?", m, T)
    assert m.calls and all("SECRET" not in c[2] for c in m.calls)


def test_turn_is_logged_and_scrubbed(brain, logdir):
    m = Model([{"project": None, "kind": "chat", "text": "My digest says the owner is fine."}])
    res = meeting.kai_route(brain, "hi", m, T)
    assert not meeting.has_banned(res["note"])
    rows = [json.loads(x) for f in meeting._log_dir().glob("*.jsonl") for x in f.read_text().splitlines()]
    assert rows and rows[-1]["user"] == "hi"


# ---- one reader: the ledger entry comes from what ran ----------------------------------------------
def test_done_is_completed_and_closed_is_hard_completed_with_one_ledger_row_each(brain):
    res, _ = say(brain, [{"project": "alpha", "kind": "set_status", "text": "done"},
                         {"project": "beta", "kind": "set_status", "text": "closed"}], "alpha done, close beta")
    assert managers.load_manager(brain, "alpha", T).band == "completed"
    assert managers.load_manager(brain, "beta", T).band == "hard_completed"
    rows = ledger(brain, "state")
    assert sorted((r["project"], r["quote"]) for r in rows) == [("alpha", "alpha done, close beta"),
                                                                  ("beta", "alpha done, close beta")]
    assert all(r["source"] == "room" and r["changes"] for r in rows)
    assert res["note"].endswith("Undo?")  # one receipt line, same format as before
    assert "Status:** done" in (brain / "projects" / "alpha.md").read_text() or \
        "done (" in (brain / "projects" / "alpha.md").read_text()


def test_open_means_active_and_undo_kind_reverts(brain):
    managers.reply(brain, "gamma", "stale", T)
    say(brain, [{"project": "gamma", "kind": "set_status", "text": "active"}], "open gamma")
    assert managers.load_manager(brain, "gamma", T).band == "active"
    res, _ = say(brain, [{"project": None, "kind": "undo", "text": "undo"}], "undo")
    assert res["note"].startswith("Undone")
    assert ledger(brain, "state")[-1]["undone"] is True


def test_failed_status_writes_no_ledger_row(brain, monkeypatch):
    monkeypatch.setattr(builds, "open_jobs", lambda r, p: [type("J", (), {"request": "x", "status": "running"})()])
    say(brain, [{"project": "alpha", "kind": "set_status", "text": "done"}], "alpha done")
    assert ledger(brain) == []
    assert managers.load_manager(brain, "alpha", T).band == "active"


def test_een_status_never_writes(brain):
    say(brain, [{"project": "videosearch", "kind": "set_status", "text": "closed"}], "videosearch closed")
    assert ledger(brain) == []


def test_no_second_reader_left():
    import agentic_os.cli as cli
    assert not hasattr(cli, "_ledger_turn") and not hasattr(record, "handle_turn")
    assert not hasattr(meeting, "classify") and not hasattr(meeting, "find_named")
    with pytest.raises(ImportError):
        from agentic_os import kai_actions  # noqa: F401


# ---- remember: propose, then save on a router confirm ------------------------------------------------
def test_remember_asks_stores_pending_and_writes_nothing(brain):
    before = (brain / "projects" / "alpha.md").read_text()
    res, _ = say(brain, [{"project": "alpha", "kind": "remember", "what": "decision",
                          "text": "use sqlite"}], "we will use sqlite for alpha")
    assert res["answers"]["alpha"].endswith("Save that for alpha? yes/no")
    assert meeting.save_pending_load(brain)["updates"][0]["project"] == "alpha"
    assert (brain / "projects" / "alpha.md").read_text() == before and ledger(brain) == []


def test_remember_yes_saves_with_ledger_row_and_no_drops(brain):
    say(brain, [{"project": "alpha", "kind": "remember", "what": "decision", "text": "use sqlite"}], "q")
    say(brain, [{"project": "alpha", "kind": "confirm", "what": "save", "text": "yes"}], "yes")
    assert "use sqlite" in (brain / "projects" / "alpha.md").read_text()
    assert [r["kind"] for r in ledger(brain)] == ["decision"] and meeting.save_pending_load(brain) is None
    say(brain, [{"project": "beta", "kind": "remember", "what": "fact", "text": "beta uses imap"}], "q")
    res, _ = say(brain, [{"project": "beta", "kind": "confirm", "what": "save", "text": "no"}], "no")
    assert "not saved" in res["answers"]["beta"] and len(ledger(brain)) == 1


def test_a_yes_never_saves_for_another_project_or_when_nothing_waits(brain):
    say(brain, [{"project": "alpha", "kind": "remember", "what": "fact", "text": "alpha is blue"}], "q")
    say(brain, [{"project": "beta", "kind": "confirm", "text": "yes"}], "yes")  # wrong project
    assert ledger(brain) == [] and meeting.save_pending_load(brain) is not None
    say(brain, [{"project": "alpha", "kind": "confirm", "what": "push", "text": "yes"}], "yes")
    assert ledger(brain) == [] and meeting.save_pending_load(brain) is not None  # not a push
    meeting.save_pending_set(brain, None)
    res, _ = say(brain, [{"project": "alpha", "kind": "confirm", "text": "yes"}], "yes")
    assert "Nothing was waiting" in res["answers"]["alpha"] and ledger(brain) == []


def test_two_things_waiting_and_no_choice_runs_nothing(brain, spawns):
    say(brain, [{"project": "alpha", "kind": "plan_job", "text": "add a boat"}], "q")
    say(brain, [{"project": "alpha", "kind": "remember", "what": "fact", "text": "alpha is blue"}], "q")
    res, _ = say(brain, [{"project": "alpha", "kind": "confirm", "text": "yes"}], "yes")
    assert "build and save" in res["answers"]["alpha"] and spawns.argv == [] and ledger(brain) == []
    res, _ = say(brain, [{"project": "alpha", "kind": "confirm", "what": "build", "text": "yes"}], "yes build")
    assert len(spawns.argv) == 1 and meeting.save_pending_load(brain) is not None


def test_remember_deadline_needs_a_future_date(brain):
    res, _ = say(brain, [{"project": "alpha", "kind": "remember", "what": "deadline",
                          "text": "demo", "date": "2026-11-01"}], "q")
    assert "Which date" in res["answers"]["alpha"] and meeting.save_pending_load(brain) is None
    say(brain, [{"project": "alpha", "kind": "remember", "what": "deadline",
                 "text": "demo", "date": "2026-12-01"}], "q")
    say(brain, [{"project": "alpha", "kind": "confirm", "what": "save", "text": "yes"}], "yes")
    assert managers.load_manager(brain, "alpha", T).deadlines == ["2026-12-01 demo"]


def test_validate_new_kinds():
    names = {"alpha": "alpha"}
    ok = room_router.validate(json.dumps([
        {"project": "alpha", "kind": "remember", "what": "weird", "text": "x"},
        {"project": "alpha", "kind": "push", "text": "push alpha"},
        {"project": "alpha", "kind": "commit", "text": "commit alpha"},
        {"project": None, "kind": "undo", "text": "undo"}]), names)
    assert ok[0]["what"] == "fact"
    for kind in ("remember", "push", "commit"):
        with pytest.raises(ValueError, match="needs a project"):
            room_router.validate(json.dumps([{"project": None, "kind": kind, "text": "x"}]), names)


# ---- push: ask first, one branch, local-only repos never ----------------------------------------------
class Push:
    def __init__(self, monkeypatch, ok=True, nothing=False, ahead=2):
        self.runs = []
        pf = {"ok": ok, "reason": "alpha is on my never-push list. I do not push it.", "project": "alpha",
              "path": "/x/alpha", "branch": "main", "ahead": ahead, "dirty": 1,
              "slug": "suprxsidh/alpha", "url": "u", "nothing": nothing}
        monkeypatch.setattr(release, "push_preflight", lambda root, p, path="": dict(pf, project=p))
        monkeypatch.setattr(release, "push_run", lambda root, d: self.runs.append(d) or
                            {"ok": True, "message": "Pushed 2 commits of alpha."})
        monkeypatch.setattr(release, "answer_release_item", lambda root, p: "")


def test_push_asks_first_and_pushes_only_after_a_router_yes(brain, monkeypatch):
    p = Push(monkeypatch)
    res, _ = say(brain, [{"project": "alpha", "kind": "push", "text": "push alpha"}], "push alpha")
    assert "Push 2 commits of alpha (main) to github suprxsidh/alpha? yes/no" in res["answers"]["alpha"]
    assert p.runs == [] and room_actions.push_pending(brain)["branch"] == "main"
    res, _ = say(brain, [{"project": "alpha", "kind": "confirm", "what": "push", "text": "yes"}], "yes")
    assert len(p.runs) == 1 and "Pushed 2 commits" in res["answers"]["alpha"]
    rows = ledger(brain, "push")
    assert len(rows) == 1 and rows[0]["project"] == "alpha" and rows[0]["branch"] == "main"
    assert room_actions.push_pending(brain) is None


def test_push_no_and_unrelated_yes_do_not_push(brain, monkeypatch):
    p = Push(monkeypatch)
    say(brain, [{"project": "alpha", "kind": "push", "text": "push"}], "push alpha")
    say(brain, [{"project": "beta", "kind": "confirm", "text": "yes"}], "yes")  # another project
    assert p.runs == [] and room_actions.push_pending(brain) is not None
    res, _ = say(brain, [{"project": "alpha", "kind": "confirm", "text": "no"}], "no")
    assert "not pushing" in res["answers"]["alpha"] and p.runs == [] and room_actions.push_pending(brain) is None
    res, _ = say(brain, [{"project": "alpha", "kind": "confirm", "text": "yes"}], "yes")
    assert p.runs == []  # nothing waits: a yes pushes nothing


def test_local_only_or_never_push_repo_never_gets_a_pending_push(brain, monkeypatch):
    p = Push(monkeypatch, ok=False)
    res, _ = say(brain, [{"project": "alpha", "kind": "push", "text": "push alpha"}], "push alpha")
    assert "never-push list" in res["answers"]["alpha"]
    assert room_actions.push_pending(brain) is None
    say(brain, [{"project": "alpha", "kind": "confirm", "what": "push", "text": "yes"}], "yes")
    assert p.runs == []


def test_nothing_to_push_and_work_project(brain, monkeypatch):
    p = Push(monkeypatch, nothing=True)
    res, _ = say(brain, [{"project": "alpha", "kind": "push", "text": "push"}], "push")
    assert "Nothing to push" in res["answers"]["alpha"] and room_actions.push_pending(brain) is None
    res, _ = say(brain, [{"project": "videosearch", "kind": "push", "text": "push"}], "push videosearch")
    assert "work" in res["note"] and p.runs == []


def test_real_preflight_refuses_local_only_repos(brain):
    pf = release.push_preflight(brain, "videosearch", "/tmp")
    assert pf["ok"] is False  # the work project is on the never-push list


# ---- commit: a commit-only job, one yes, never pushes ----------------------------------------------------
def test_commit_proposes_a_waiting_job_and_starts_only_after_yes(brain, spawns):
    res, _ = say(brain, [{"project": "alpha", "kind": "commit", "text": "commit alpha"}], "commit alpha")
    jobs = builds.waiting_jobs(brain, "alpha")
    assert len(jobs) == 1 and "Do not push" in jobs[0].request and spawns.argv == []
    assert "Waiting for your yes" in res["answers"]["alpha"] and ledger(brain) == []
    res, _ = say(brain, [{"project": "alpha", "kind": "confirm", "what": "build", "text": "yes"}], "yes")
    assert len(spawns.argv) == 1 and "Never pushed" in res["answers"]["alpha"]
    row = ledger(brain, "build")
    assert len(row) == 1 and row[0]["project"] == "alpha" and row[0]["branch"].startswith("kai/")


def test_commit_for_work_project_or_outside_folder_is_refused(brain, spawns, monkeypatch):
    res, _ = say(brain, [{"project": "videosearch", "kind": "commit", "text": "commit"}], "commit")
    assert "work project" in res["note"] and builds.list_jobs(brain) == []
    monkeypatch.setattr(room_router, "cannot_build", lambda r, p: "outside the folders I may build in.")
    res, _ = say(brain, [{"project": "alpha", "kind": "commit", "text": "commit"}], "commit alpha")
    assert "outside" in res["answers"]["alpha"] and builds.list_jobs(brain) == []


# ---- new_project row, evening card context ------------------------------------------------------------------
def test_new_project_writes_a_ledger_row(brain):
    say(brain, [{"project": "moon-sim", "kind": "new_project", "text": "A moon sim."}], "started moon-sim")
    rows = ledger(brain, "new_project")
    assert len(rows) == 1 and rows[0]["project"] == "moon-sim"
    assert (brain / "projects" / "moon-sim.md").exists()


def test_evening_card_question_reaches_the_router_and_is_answered_by_set_status(brain, monkeypatch):
    monkeypatch.setattr(evening, "open_card", lambda root: {"project": "gamma"})
    answered = []
    monkeypatch.setattr(evening, "mark_answered", lambda root, p: answered.append(p))
    res, m = say(brain, [{"project": "gamma", "kind": "set_status", "text": "stale"}], "Park")
    prompt = [c for c in m.calls if c[1].startswith("You are Kai")][0][2]
    assert "Open evening card question: gamma" in prompt
    assert managers.load_manager(brain, "gamma", T).band == "stale" and answered == ["gamma"]
