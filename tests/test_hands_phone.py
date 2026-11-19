"""Phone block 2, plan items 2 and 3: hands refuses tier 2 tools from the phone and leaves the Mac question alone."""
import json

import pytest

from agentic_os import hands, hands_store, mac_apps, hands_tools


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.delenv("HANDS_SOURCE", raising=False)
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))

    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(hands_tools, "RUNNER", no_real)
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: [])
    # every handler is a recorder; nothing real can run
    calls = []
    for name, (schema, _) in list(hands.REGISTRY.items()):
        monkeypatch.setitem(hands.REGISTRY, name,
                            (schema, lambda args, n=name: calls.append((n, args)) or "ok"))
    # banners: record instead of posting
    banners = []
    monkeypatch.setattr(hands.subprocess, "run", lambda *a, **k: pytest.fail("subprocess in hands"))
    monkeypatch.setattr(hands.shutil, "which", lambda *a, **k: "/nonexistent/terminal-notifier")
    monkeypatch.setattr(hands, "_wait_for_click", lambda argv, *a, **k: banners.append(argv))
    return {"calls": calls, "banners": banners, "tmp": tmp_path}


def _steps(*pairs):
    return {"steps": [{"tool": t, "args": a} for t, a in pairs], "say": "", "actions_heard": len(pairs),
            "ask": None, "tier": "cheap"}


def _stub_decide(monkeypatch, reply, seen=None):
    def decide(text, pending):
        if seen is not None:
            seen.append(pending)
        return reply
    monkeypatch.setattr(hands, "decide", decide)


HELD = [
    [("whatsapp_send", {"contact": "Mum", "text": "hi"})],
    [("claude_in_wezterm", {"project": "kai"})],
    [("confirm", {"answer": "yes"})],
    [("open_app", {"name": "Arc"}), ("whatsapp_send", {"contact": "Mum", "text": "hi"})],  # mixed: nothing runs
]


# 2
@pytest.mark.parametrize("steps", HELD)
def test_phone_tier2_runs_nothing_and_says_needs_a_tap(env, monkeypatch, capsys, steps):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    _stub_decide(monkeypatch, _steps(*steps))
    rc = hands.run("do it")  # real banner(): any post would reach the failing subprocess guard
    out = capsys.readouterr().out
    assert env["calls"] == []
    assert "tap" in out.lower()
    assert env["banners"] == []
    assert rc == 0


def test_phone_banner_posts_nothing(env, monkeypatch):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    assert hands.banner("hello") is None
    assert env["banners"] == []


# 3
def test_phone_command_leaves_pending_mac_question(env, monkeypatch, capsys):
    hands_store.set_pending("Send to Mum?")
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    seen = []
    _stub_decide(monkeypatch, _steps(("confirm", {"answer": "yes"})), seen)
    hands.run("yes")
    assert seen == [None]  # decide never saw the question
    assert env["calls"] == []  # confirm did not run
    assert hands_store.take_pending() == "Send to Mum?"  # still there, untouched


def test_phone_safe_step_runs_but_pending_question_stays(env, monkeypatch):
    hands_store.set_pending("Send to Mum?")
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    seen = []
    _stub_decide(monkeypatch, _steps(("open_app", {"name": "Arc"})), seen)
    hands.run("open arc")
    assert seen == [None]
    assert env["calls"] == [("open_app", {"name": "Arc"})]
    assert hands_store.take_pending() == "Send to Mum?"


# control: the same steps run normally on the Mac
@pytest.mark.parametrize("steps", HELD[:3])
def test_same_steps_run_without_phone_source(env, monkeypatch, steps):
    _stub_decide(monkeypatch, _steps(*steps))
    monkeypatch.setattr(hands, "banner", lambda *a, **k: None)
    assert hands.run("do it") == 0
    assert [c[0] for c in env["calls"]] == [steps[0][0]]


def test_mac_command_takes_pending_question(env, monkeypatch):
    hands_store.set_pending("Send to Mum?")
    seen = []
    _stub_decide(monkeypatch, _steps(("none", {})), seen)
    monkeypatch.setattr(hands, "banner", lambda *a, **k: None)
    hands.run("yes")
    assert seen == ["Send to Mum?"]
