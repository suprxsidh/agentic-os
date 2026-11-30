"""Step 1 of docs/superpowers/specs/2026-11-20-kai-generic-fixes.md: tools check their effect, truthful reply.

Interfaces these tests expect (the implementer must match them):
- hands.VERIFY: dict[str, callable], keyed by tool name. REGISTRY stays (schema, handler).
  verify(args: dict, result: str) -> str | None. None = effect is there. A string = short reason it is not.
  Verify runs only for a step that succeeded, and never for tool "none".
- hands.VERIFY_CAP_S: float, default 3.0. A verify slower than this is abandoned, never waited on.
- hands.join_verify(timeout: float = 5.0) -> None. Test hook: waits for the background verify threads that
  run() started (run() itself never waits). Returns by the cap even if a verify function is still stuck.
- run() prints the reply first, then starts one daemon thread per verifiable step, then returns.
- Log rows in HANDS_LOG, written by the background thread, kind "verify", one per step:
    failed:    {"kind": "verify", "tool": T, "verify_failed": "<reason>"}
    exception: {"kind": "verify", "tool": T, "verify_error": "<exception text>"}  (run must not crash)
    too slow:  {"kind": "verify", "tool": T, "verify_timeout": true}
  Only verify_failed posts a notice: hands.banner(<text containing the reason>), exactly once per failure.
  The phone has no notice path today: log only (banner is already a no-op there).
- The normal "result" row gets "unverified": [tool names that ran with no verifier] (not "none").
- With HANDS_SOURCE=phone the spoken PHONE_SAY line is hands.short_say(steps), never the model's "say".
  Asks stay as they are (PHONE_SAY is the ask text).
"""
import json
import threading
import time

import pytest

from agentic_os import hands, hands_tools, mac_apps


def reply(*steps, say="", heard=None):
    n = sum(1 for t, _ in steps if t != "none") if heard is None else heard
    return json.dumps({"steps": [{"tool": t, "args": a} for t, a in steps], "say": say,
                       "actions_heard": n})


OPEN = reply(("open_app", {"name": "Sonora"}))


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    monkeypatch.delenv("HANDS_SOURCE", raising=False)
    monkeypatch.delenv("HANDS_FAST", raising=False)
    monkeypatch.delenv("HANDS_SMART", raising=False)
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))

    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(hands_tools, "RUNNER", no_real)
    monkeypatch.setattr(hands_tools._launcher, "wezterm_launch", no_real)
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: ["Sonora", "Arc"])
    monkeypatch.setattr(hands.subprocess, "run", lambda *a, **k: pytest.fail("subprocess in hands"))
    monkeypatch.setattr(hands.shutil, "which", lambda *a, **k: None)  # no real notifier
    monkeypatch.setattr(hands, "VERIFY", {}, raising=False)  # real verifiers must never touch the Mac
    notices = []
    monkeypatch.setattr(hands, "banner", lambda text, *a, **k: notices.append(text))
    calls = []
    schema = hands.REGISTRY["open_app"][0]
    monkeypatch.setitem(hands.REGISTRY, "open_app",
                        (schema, lambda args: calls.append(args) or f"opened {args['name']}"))
    monkeypatch.setitem(hands.REGISTRY, "plate", ({}, lambda args: calls.append("plate") or "3 tasks"))
    monkeypatch.setenv("HANDS_STUB_REPLY", OPEN)
    return {"tmp": tmp_path, "notices": notices, "calls": calls}


def rows(env, kind=None):
    p = env["tmp"] / "hands_log.jsonl"
    out = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    return [r for r in out if kind is None or r.get("kind") == kind]


def finish_verify():
    assert hasattr(hands, "join_verify"), "hands.join_verify (test hook) is missing"
    hands.join_verify(5)


def reason_notices(env, reason):
    return [n for n in env["notices"] if reason in n]


def test_failed_verify_logs_and_notifies_once(env, monkeypatch):
    seen = []
    monkeypatch.setitem(hands.VERIFY, "open_app",
                        lambda args, result: seen.append((args, result)) or "Sonora is not running")
    assert hands.run("open sonora") == 0
    finish_verify()
    assert seen == [({"name": "Sonora"}, "opened Sonora")]
    failed = [r for r in rows(env, "verify") if "verify_failed" in r]
    assert len(failed) == 1
    assert failed[0]["tool"] == "open_app" and failed[0]["verify_failed"] == "Sonora is not running"
    assert len(reason_notices(env, "Sonora is not running")) == 1


def test_passing_verify_logs_no_failure_and_no_notice(env, monkeypatch):
    monkeypatch.setitem(hands.VERIFY, "open_app", lambda args, result: None)
    hands.run("open sonora")
    finish_verify()
    assert not [r for r in rows(env) if "verify_failed" in r or "verify_error" in r]
    assert env["notices"] == ["Heard: open sonora. Did: open_app opened Sonora"]  # only the normal reply


def test_reply_does_not_wait_and_prints_before_verify(env, monkeypatch, capsys):
    gate, started, out_at_verify = threading.Event(), threading.Event(), []

    def slow(args, result):
        started.set()
        out_at_verify.append(capsys.readouterr().out)
        gate.wait(5)
        return None
    monkeypatch.setitem(hands.VERIFY, "open_app", slow)
    t0 = time.monotonic()
    assert hands.run("open sonora") == 0
    took = time.monotonic() - t0
    try:
        assert took < 1.0, "run waited on verify"
        assert started.wait(2), "verify never started"
        assert "Heard: open sonora" in out_at_verify[0]  # reply was printed before verify read the Mac
    finally:
        gate.set()
    finish_verify()


def test_phone_reply_ignores_model_say(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    lie = "I pushed everything to production, sir"
    monkeypatch.setattr(hands, "decide", lambda text, pending: {
        "steps": [{"tool": "open_app", "args": {"name": "Arc"}}], "say": lie, "ask": "",
        "actions_heard": 1, "tier": "cheap"})
    hands.run("open arc")
    finish_verify()
    out = capsys.readouterr().out
    said = [x for x in out.splitlines() if x.startswith("PHONE_SAY")]
    assert len(said) == 1 and lie not in out
    assert said[0] == "PHONE_SAY: " + hands.short_say([{"tool": "open_app", "args": {"name": "Arc"}}])


def test_phone_ask_stays_the_ask(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    monkeypatch.setattr(hands, "decide", lambda text, pending: {
        "steps": [], "say": "ignored", "ask": "Which mail?", "actions_heard": None, "tier": "cheap"})
    hands.run("open mail")
    assert capsys.readouterr().out.splitlines()[-1] == "PHONE_SAY: Which mail?"


def test_tool_without_verifier_logs_unverified(env, monkeypatch):
    monkeypatch.setenv("HANDS_STUB_REPLY",
                       json.dumps({"steps": [{"tool": "plate", "args": {}}], "say": "", "actions_heard": 1}))
    assert hands.run("what is on my plate") == 0
    finish_verify()
    res = rows(env, "result")
    assert res[-1]["unverified"] == ["plate"]
    assert not [r for r in rows(env) if "verify_failed" in r]
    assert env["notices"] == ["Heard: what is on my plate. Did: plate 3 tasks"]


def test_verified_tool_is_not_listed_unverified(env, monkeypatch):
    monkeypatch.setitem(hands.VERIFY, "open_app", lambda args, result: None)
    hands.run("open sonora")
    finish_verify()
    assert not rows(env, "result")[-1].get("unverified")


def test_none_step_is_not_unverified(env, monkeypatch):
    monkeypatch.setenv("HANDS_STUB_REPLY", reply(("none", {})))
    hands.run("blah")
    finish_verify()
    assert not rows(env, "result")[-1].get("unverified")


def test_verify_exception_does_not_crash_run(env, monkeypatch, capsys):
    def boom(args, result):
        raise RuntimeError("osascript exploded")
    monkeypatch.setitem(hands.VERIFY, "open_app", boom)
    assert hands.run("open sonora") == 0
    finish_verify()
    assert "Heard: open sonora" in capsys.readouterr().out
    errs = [r for r in rows(env, "verify") if "verify_error" in r]
    assert len(errs) == 1 and "osascript exploded" in errs[0]["verify_error"]
    assert not [r for r in rows(env) if "verify_failed" in r]
    assert not reason_notices(env, "osascript exploded")  # a broken checker is not a failed effect


def test_verify_past_cap_is_logged_not_waited_on(env, monkeypatch):
    monkeypatch.setattr(hands, "VERIFY_CAP_S", 0.3, raising=False)
    gate = threading.Event()
    monkeypatch.setitem(hands.VERIFY, "open_app", lambda args, result: gate.wait(5) and None)
    try:
        t0 = time.monotonic()
        assert hands.run("open sonora") == 0
        finish_verify()
        assert time.monotonic() - t0 < 2.0, "waited on a stuck verify"
        slow = [r for r in rows(env, "verify") if r.get("verify_timeout")]
        assert len(slow) == 1 and slow[0]["tool"] == "open_app"
        assert not [r for r in rows(env) if "verify_failed" in r]
    finally:
        gate.set()


def test_failed_step_is_not_verified(env, monkeypatch):
    monkeypatch.setitem(hands.REGISTRY, "open_app",
                        (hands.REGISTRY["open_app"][0], lambda args: (_ for _ in ()).throw(RuntimeError("no such app"))))
    called = []
    monkeypatch.setitem(hands.VERIFY, "open_app", lambda args, result: called.append(1) or "x")
    assert hands.run("open sonora") == 1
    finish_verify()
    assert called == [] and not rows(env, "verify")


def test_real_verifiers_exist_for_first_tools():
    # fresh import state: the fixture's empty VERIFY is not applied here
    for tool in ("mac_control", "transport", "open_app", "arc_open", "open_url", "web_search"):
        assert tool in getattr(hands, "VERIFY", {}), f"no verifier for {tool}"
        assert callable(hands.VERIFY[tool])
    assert "none" not in hands.VERIFY


# ---- transport: one late re-check before "not playing" ----
def _transport_fakes(monkeypatch, states):
    from agentic_os import hands_verify

    calls, sleeps = [], []
    seq = iter(states)

    def fake_playing():
        calls.append(1)
        return next(seq)

    monkeypatch.setattr(hands_verify, "_sonora_playing", fake_playing)
    monkeypatch.setattr(hands_verify, "SLEEP", lambda s: sleeps.append(s))
    return hands_verify, calls, sleeps


def test_transport_late_start_no_alert(monkeypatch):
    hv, calls, sleeps = _transport_fakes(monkeypatch, [False, True])
    assert hv.transport({"action": "resume"}, "ok") is None
    assert sleeps == [3.0] and len(calls) == 2


def test_transport_still_not_playing_alerts(monkeypatch):
    hv, calls, sleeps = _transport_fakes(monkeypatch, [False, False])
    assert hv.transport({"action": "resume"}, "ok") == "Sonora is not playing"
    assert sleeps == [3.0] and len(calls) == 2


def test_transport_playing_first_check_no_retry(monkeypatch):
    hv, calls, sleeps = _transport_fakes(monkeypatch, [True])
    assert hv.transport({"action": "resume"}, "ok") is None
    assert sleeps == [] and len(calls) == 1
