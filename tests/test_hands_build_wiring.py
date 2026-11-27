"""Block B3: the 5 new build tools are wired into hands, and a pending build question goes through the model (G4).
Stub model, temp dirs only. No build, process or real model runs."""
import json
import time

import pytest

from agentic_os import builds, hands, hands_store, hands_tools

NEW = ("build_stop", "build_ready", "build_merge", "build_answer", "apk_build")


def job(**kw):
    base = dict(id="j1", project="proj-a", request="add x", status=builds.NEEDS_ANSWER, model="sonnet", cap_usd=5.0,
                branch="kai/x-j1", worktree="/nonexistent", started="2026-11-27T09:00:00", round=1,
                pending_question="Which db?")
    base.update(kw)
    return builds.Job(**base)


def stub(tool, args):
    return json.dumps({"steps": [{"tool": tool, "args": args}], "say": "", "actions_heard": 1})


@pytest.fixture
def env(tmp_path, monkeypatch):
    brain = tmp_path / "brain"
    brain.mkdir()
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.delenv("HANDS_SOURCE", raising=False)
    monkeypatch.setattr(hands_tools, "project_folders", lambda: {"proj-a": str(tmp_path / "a")})
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))
    monkeypatch.setattr(hands, "VERIFY", {})
    monkeypatch.setattr(hands, "banner", lambda *a, **k: None)
    monkeypatch.setattr(hands, "_start_verify", lambda ran: None)
    spawned = []
    monkeypatch.setattr(builds, "_spawn_runner", lambda root, j, mode, spawn: spawned.append((j.id, mode)))
    builds.save_job(brain, job())
    env.spawned, env.brain, env.tmp = spawned, brain, tmp_path
    return env


def arm(env, now=None):
    hands_store.set_pending("Which db?", now=now, payload={"build_answer": {"project": "proj-a", "job_id": "j1"},
                                                          "ttl": 3600})


def status():
    return builds.list_jobs(env.brain, "proj-a")[0].status


def test_pending_question_and_other_request_picks_build_status_job_still_waits(env, monkeypatch):
    arm(env)
    t0 = time.time() - 30
    hands_store.set_pending("Which db?", now=t0, payload={"build_answer": {"project": "proj-a", "job_id": "j1"},
                                                          "ttl": 3600})
    monkeypatch.setenv("HANDS_STUB_REPLY", stub("build_status", {}))
    hands.run("how is the agentic-os build going")
    assert status() == builds.NEEDS_ANSWER and env.spawned == []
    data = json.loads((env.tmp / "pending.json").read_text())
    assert data["question"] == "Which db?" and data["asked_at"] == t0  # armed, old deadline


def test_model_picks_build_answer_and_the_job_resumes(env, monkeypatch):
    arm(env)
    monkeypatch.setenv("HANDS_STUB_REPLY", stub("build_answer", {"answer": "yes"}))
    hands.run("yes")
    assert status() == "running" and env.spawned == [("j1", "resume")]
    assert hands_store.take_pending_payload() is None  # question spent


def test_build_answer_takes_free_text_not_only_yes_no(env, monkeypatch):
    arm(env)
    monkeypatch.setenv("HANDS_STUB_REPLY", stub("build_answer", {"answer": "use sqlite please"}))
    hands.run("use sqlite please")
    assert status() == "running" and env.spawned == [("j1", "resume")]


def test_the_model_sees_the_build_question_as_pending(env, monkeypatch):
    arm(env)
    seen = []
    monkeypatch.setattr(hands, "model_call", lambda tier, system, usr: seen.append(usr) or stub("none", {}))
    hands.run("steel")
    assert seen and "Which db?" in seen[0] and "build_answer" in seen[0] and "User answer: steel" in seen[0]


def test_expired_question_frees_his_words(env, monkeypatch):
    arm(env, now=time.time() - 4000)  # past the 1 hour build lifetime
    seen = []
    monkeypatch.setattr(hands, "model_call", lambda tier, system, usr: seen.append(usr) or stub("none", {}))
    hands.run("steel")
    assert seen and "Pending" not in seen[0]
    assert status() == builds.NEEDS_ANSWER and env.spawned == []


def test_new_tools_are_registered_with_typed_fields_only():
    for name in NEW + ("build_approve",):
        fields, fn = hands.REGISTRY[name]
        assert callable(fn) and name in hands.MAY_LAUNCH
        assert fields and all(t in (str, int) and isinstance(req, bool) for t, req in fields.values())
    assert hands.REGISTRY["build_approve"][0]["project"] == (str, False)
    assert set(hands.REGISTRY["build_merge"][0]) == {"project"}
    assert set(hands.REGISTRY["apk_build"][0]) == {"project", "task"}
    assert "build_merge" in hands.PHONE_HELD_TOOLS and "apk_build" in hands.PHONE_HELD_TOOLS
    for name in NEW:
        assert name in hands.build_system({})
