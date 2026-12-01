"""Room v2 block D: status walk bookkeeping, plan to confirm to job start, doubt return.
A fake model and a fake process starter only. No real job ever runs."""
import json
import subprocess
from datetime import date

import pytest

from agentic_os import builds, dispatch, managers, meeting, room_index, room_router

T = date(2026, 11, 15)
ROUTER = None  # set per test: the router system text


@pytest.fixture(autouse=True)
def logdir(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("KAI_ROOM_LOG_DIR", str(tmp_path_factory.mktemp("roomlog")))


class Model:
    def __init__(self, router_items=None, plan="I will add it in src/boat.py and run the tests."):
        self.router_items, self.plan, self.calls = router_items or [], plan, []

    def complete(self, tier, system, messages):
        user = messages[0].content
        self.calls.append((tier, system, user))
        if system == room_index._SYSTEM:
            names = [ln[3:] for ln in user.splitlines() if ln.startswith("## ")]
            return json.dumps({n: f"Summary of {n}." for n in names})
        if system.startswith("You are Kai, Suprasidh's companion"):
            return json.dumps(self.router_items)
        if system.startswith(room_router._PLAN_SYSTEM[:40]):
            return self.plan
        return "An answer."


class Spawns:
    """Fake process starter. Records the command, never runs anything."""

    def __init__(self):
        self.argv, self.real = [], subprocess.Popen

    def __call__(self, argv, *a, **kw):
        if "agentic_os.builds" in " ".join(map(str, argv)):  # only the job runner is faked
            self.argv.append(argv)
            return type("P", (), {"pid": 4242})()
        return self.real(argv, *a, **kw)


@pytest.fixture
def brain(tmp_path, monkeypatch):
    root = tmp_path / "brain"
    (root / "projects").mkdir(parents=True)
    (root / "kai" / "managers").mkdir(parents=True)
    for n in ("alpha", "beta", "gamma"):
        (root / "projects" / f"{n}.md").write_text(f"# {n}\n\n{n} is a small tool.\n")
    (root / "projects" / "videosearch.md").write_text("# videosearch\nSECRET work text.\n")
    managers.seed(root, T)
    folders = {n: str(tmp_path / n) for n in ("alpha", "beta", "gamma")}
    for f in folders.values():
        (tmp_path / f).mkdir()
    monkeypatch.setattr(managers, "project_paths", lambda r: folders)
    monkeypatch.setattr(dispatch, "is_allowed_project_path", lambda p: True)
    monkeypatch.setattr(dispatch, "create_dispatch_worktree",
                        lambda path, jid, branch=None: tmp_path / f"wt-{jid}")
    return root


@pytest.fixture
def spawns(monkeypatch):
    sp = Spawns()
    monkeypatch.setattr(subprocess, "Popen", sp)
    return sp


def say(brain, items, text="x", plan=None):
    m = Model(items, **({"plan": plan} if plan else {}))
    return room_router.route(brain, text, m, T), m


# ---- 1. walk bookkeeping ---------------------------------------------------------
def test_set_status_stamps_date_and_index_shows_it(brain):
    before = [ln for ln in room_index.build_index(brain, T, None) if ln.startswith("alpha")][0]
    assert "unreviewed" in before and "status confirmed" not in before
    managers.reply(brain, "alpha", "stale", T)
    assert managers.load_manager(brain, "alpha", T).status_set == T
    line = [ln for ln in room_index.build_index(brain, T, None) if ln.startswith("alpha")][0]
    assert "status confirmed 2026-11-15" in line and "unreviewed" not in line


def test_home_does_not_confirm_status(brain):
    managers.reply(brain, "alpha", "home", T)
    assert managers.load_manager(brain, "alpha", T).status_set is None


def test_walk_batch_then_answers_set_each_status(brain):
    batch = "1. alpha: a small tool, not in my notes, suggest active\n2. beta: a small tool"
    res, m = say(brain, [{"project": None, "kind": "chat", "text": batch}],
                 "go through every project so I can assign a status")
    assert res["note"].startswith("1. alpha") and "\n" in res["note"]  # list keeps its lines
    assert list(res)[0] == "note" and list(res)[-2:] == ["picked", "ranked"]
    prompt = m.calls[-1][2] if m.calls[-1][1].startswith("You are Kai") else \
        [c for c in m.calls if c[1].startswith("You are Kai")][0][2]
    assert "unreviewed" in prompt
    words = [("alpha", "closed"), ("beta", "stale"), ("gamma", "active")]
    res, _ = say(brain, [{"project": p, "kind": "set_status", "text": w} for p, w in words],
                 "1 closed, 2 stale, 3 open")
    bands = {p: managers.load_manager(brain, p, T).band for p, _ in words}
    assert bands == {"alpha": "hard_completed", "beta": "stale", "gamma": "active"}
    assert all(managers.load_manager(brain, p, T).status_set == T for p, _ in words)
    assert res["actions"] == []  # all three worked: told once in the answers, no action record
    lines = room_index.build_index(brain, T, None)  # closed projects leave the list
    assert not any(ln.startswith("alpha") for ln in lines)
    assert all("unreviewed" not in ln for ln in lines if ln.startswith(("beta", "gamma")))


def test_prompt_teaches_the_walk(brain):
    sys_text = room_router._ROUTER_SYSTEM
    for need in ("batch", "5 projects", "unreviewed", "'open' means active", "one set_status"):
        assert need in sys_text.replace("STATUS WALK", "batch")


# ---- 2. plan -> confirm -> start ---------------------------------------------------
def test_plan_waits_and_never_starts(brain, spawns):
    res, m = say(brain, [{"project": "alpha", "kind": "plan_job", "text": "add a boat"}])
    assert "I will add it" in res["answers"]["alpha"] and "Waiting for your yes" in res["answers"]["alpha"]
    jobs = builds.list_jobs(brain, "alpha")
    assert len(jobs) == 1 and jobs[0].status == "waiting for you" and jobs[0].cap_usd == 5
    assert "add a boat" in jobs[0].request and "I will add it" in jobs[0].request
    assert spawns.argv == [] and jobs[0].branch == "" and jobs[0].pid == 0
    assert builds.open_jobs(brain, "alpha") == []  # a waiting plan does not block "done"


def test_confirm_yes_starts_one_branch_job_with_cap(brain, spawns):
    say(brain, [{"project": "alpha", "kind": "plan_job", "text": "add a boat"}])
    res, _ = say(brain, [{"project": "alpha", "kind": "confirm", "text": "Yes."}])
    assert "Started on branch kai/add-a-boat" in res["answers"]["alpha"]
    assert len(spawns.argv) == 1 and spawns.argv[0][-3:-1] == ["run", "alpha"]
    jobs = builds.list_jobs(brain, "alpha")
    assert [j.status for j in jobs] == ["running"]  # the proposal file is spent
    assert jobs[0].model == "sonnet" and jobs[0].cap_usd == 5.0
    assert jobs[0].branch.startswith("kai/") and "I will add it" in jobs[0].request


def test_two_projects_partial_confirm(brain, spawns):
    items = [{"project": "alpha", "kind": "plan_job", "text": "add a boat"},
             {"project": "beta", "kind": "plan_job", "text": "add a sail"}]
    res, _ = say(brain, items, "add a boat to alpha and a sail to beta")
    assert res["answers"]["alpha"].startswith("1. alpha:") and res["answers"]["beta"].startswith("2. beta:")
    assert len(builds.waiting_jobs(brain)) == 2 and spawns.argv == []
    res, m = say(brain, [{"project": "alpha", "kind": "confirm", "text": "yes"}], "yes to 1 only")
    assert len(spawns.argv) == 1
    assert [j.status for j in builds.list_jobs(brain, "alpha")] == ["running"]
    assert [j.status for j in builds.list_jobs(brain, "beta")] == ["waiting for you"]
    router_user = [c for c in m.calls if c[1].startswith("You are Kai")][0][2]
    assert "- alpha [build]: add a boat\n- beta [build]: add a sail" in router_user


def test_no_drops_plan_and_confirm_without_plan_starts_nothing(brain, spawns):
    say(brain, [{"project": "alpha", "kind": "plan_job", "text": "add a boat"}])
    res, _ = say(brain, [{"project": "alpha", "kind": "confirm", "text": "no"}])
    assert "Dropped the plan" in res["answers"]["alpha"]
    assert builds.waiting_jobs(brain) == []
    res, _ = say(brain, [{"project": "alpha", "kind": "confirm", "text": "yes"}])
    assert "Nothing was waiting" in res["answers"]["alpha"] and spawns.argv == []


def test_confirm_text_must_be_yes_or_no(brain):
    with pytest.raises(ValueError, match="yes or no"):
        room_router.validate(json.dumps([{"project": "alpha", "kind": "confirm", "text": "maybe"}]),
                             {"alpha": "alpha"})
    with pytest.raises(ValueError, match="needs a project"):
        room_router.validate(json.dumps([{"project": None, "kind": "confirm", "text": "yes"}]),
                             {"alpha": "alpha"})


def test_start_failure_keeps_plan_waiting(brain, spawns, monkeypatch):
    say(brain, [{"project": "alpha", "kind": "plan_job", "text": "add a boat"}])
    monkeypatch.setattr(dispatch, "is_allowed_project_path", lambda p: False)
    res, _ = say(brain, [{"project": "alpha", "kind": "confirm", "text": "yes"}])
    assert "did not start" in res["answers"]["alpha"] and spawns.argv == []
    assert len(builds.waiting_jobs(brain, "alpha")) == 1


def test_work_project_never_planned_or_built(brain, spawns):
    res, m = say(brain, [{"project": "videosearch", "kind": "plan_job", "text": "add x"}])
    assert "work project" in res["note"] and builds.list_jobs(brain) == []
    assert all("videosearch" not in c[2].replace("videosearch [", "") or "work project" in c[2]
               for c in m.calls if c[1] == room_router._PLAN_SYSTEM)


def test_one_question_instead_of_plan_makes_no_job(brain, spawns):
    res, _ = say(brain, [{"project": "alpha", "kind": "plan_job", "text": "make it better"}],
                 plan="QUESTION: better how?")
    assert res["answers"]["alpha"].endswith("better how?") and builds.list_jobs(brain) == []


def test_models_use_smart_tier(brain, spawns):
    _, m = say(brain, [{"project": "alpha", "kind": "plan_job", "text": "add a boat"},
                       {"project": "beta", "kind": "answer", "text": "what is beta?"}])
    assert all(c[0] == "smart" for c in m.calls if c[1] != room_index._SYSTEM)
    assert any(c[1] != room_index._SYSTEM for c in m.calls)
    assert all(c[0] == "cheap" for c in m.calls if c[1] == room_index._SYSTEM)  # summaries stay cheap


def test_reply_starts_with_text_not_project_names(brain):
    res, _ = say(brain, [{"project": "alpha", "kind": "answer", "text": "q"},
                         {"project": "beta", "kind": "answer", "text": "q"}])
    flat = " ".join(str(v) for v in res.values() if isinstance(v, (str, dict)))
    assert list(res)[:3] == ["note", "answers", "actions"]
    assert flat.strip().startswith("1. alpha:") or "1. alpha:" in flat[:40]


def test_no_canned_inbox_hint(brain):
    res = meeting.kai_route(brain, "hi", Model([{"project": None, "kind": "chat", "text": "Hello."}]), T)
    assert "need you" not in json.dumps(res)


# ---- 3. a running job's doubt comes back as the manager's ask -------------------------
def test_doubt_becomes_manager_ask_and_notification(brain, spawns, monkeypatch):
    say(brain, [{"project": "alpha", "kind": "plan_job", "text": "add a boat"}])
    say(brain, [{"project": "alpha", "kind": "confirm", "text": "yes"}])
    job = builds.list_jobs(brain, "alpha")[0]
    out = json.dumps({"result": "Did half.\nDOUBT: Should boats be wooden or steel?"})
    monkeypatch.setattr(builds, "_run_stream", lambda *a, **k: (0, out))  # no live model: run_job streams via Popen
    sent = []
    builds.run_job(brain, "alpha", job.id, lambda title, body: sent.append((title, body)))
    m = managers.load_manager(brain, "alpha", T)
    assert "wooden or steel" in m.ask and not m.acked
    assert sent and "needs you" in sent[0][1] and "wooden or steel" in sent[0][1]
    assert builds.list_jobs(brain, "alpha")[0].status == "needs answer"  # 2026-11-26: a DOUBT stops the job for an answer


def test_no_doubt_no_ask(brain, spawns, monkeypatch):
    say(brain, [{"project": "alpha", "kind": "plan_job", "text": "add a boat"}])
    say(brain, [{"project": "alpha", "kind": "confirm", "text": "yes"}])
    job = builds.list_jobs(brain, "alpha")[0]
    out = json.dumps({"result": "All done. Tests pass."})
    monkeypatch.setattr(builds, "_run_stream", lambda *a, **k: (0, out))  # no live model: run_job streams via Popen
    builds.run_job(brain, "alpha", job.id, lambda *a: None)
    assert managers.load_manager(brain, "alpha", T).ask == ""


def test_rules_still_branch_only_and_capped():
    assert "Never push" in builds.RULES and builds.CAPS == {"sonnet": 5, "opus": 10}
    assert "Bash(git push*)" in builds.DENIED_TOOLS


def test_project_folder_cuts_text_after_path(brain, tmp_path, monkeypatch):
    real = tmp_path / "deckdir"
    real.mkdir()
    monkeypatch.setattr(managers, "project_paths",
                        lambda r: {"alpha": f"{real} (branch `x`, not on GitHub)"})
    assert room_router.project_folder(brain, "alpha") == str(real)
    assert room_router.project_folder(brain, "no-such-folder-xyz") == ""
