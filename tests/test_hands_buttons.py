"""Send/Cancel notification buttons for WhatsApp confirmations (tests only use fakes)."""
import json
import stat

import pytest

from agentic_os import hands, hands_store, hands_whatsapp as wa

SUPRA = {"name": "Suprasidh", "nickname": "", "phones": [{"label": "mobile", "value": "+91 94444 55555"}]}
Q = "Send to Suprasidh: hello?"
PAYLOAD = {"number": "+91 94444 55555", "text": "hello", "name": "Suprasidh"}


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    for n, f in (("HANDS_PENDING_FILE", "pending.json"), ("HANDS_ALIAS_FILE", "aliases.json"),
                 ("HANDS_LOG", "log.jsonl")):
        monkeypatch.setenv(n, str(tmp_path / f))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: [dict(SUPRA)])
    sent = []
    monkeypatch.setattr(wa, "_send", lambda p: sent.append(p) or "Sent to Suprasidh")
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))
    monkeypatch.setattr(hands.hands_tools, "arc_context", lambda: ([], []))
    monkeypatch.setattr(hands.hands_tools, "_apps", lambda: [])
    monkeypatch.setattr(hands.hands_tools, "project_folders", lambda: {})
    return sent


def test_peek_only_when_sendable():
    hands_store.set_pending("Who is Bunty?", payload={"alias": "Bunty", "text": "hi"})
    assert hands_store.peek_sendable_question() is None
    hands_store.set_pending(Q, payload=PAYLOAD)
    assert hands_store.peek_sendable_question() == Q
    assert hands_store.peek_sendable_question() == Q  # peeking clears nothing


def test_button_send_sends_saved_message_once(env):
    hands_store.set_pending(Q, payload=PAYLOAD)
    assert wa.confirm_button(Q, "Send") == "Sent to Suprasidh"
    assert env == [PAYLOAD]
    assert "Already answered" in wa.confirm_button(Q, "Send")
    assert env == [PAYLOAD]


def test_button_cancel_sends_nothing(env):
    hands_store.set_pending(Q, payload=PAYLOAD)
    assert "nothing sent" in wa.confirm_button(Q, "Cancel")
    assert env == [] and hands_store.peek_sendable_question() is None


def test_stale_button_cannot_send_a_newer_message(env):
    hands_store.set_pending("Send to Suprasidh: something else?", payload={**PAYLOAD, "text": "something else"})
    assert "Already answered" in wa.confirm_button(Q, "Send")
    assert env == [] and hands_store.peek_sendable_question() is not None  # the newer one is untouched


def test_button_after_voice_yes_sends_nothing(env):
    hands_store.set_pending(Q, payload=PAYLOAD)
    wa.confirm({"answer": "yes"})
    assert "Already answered" in wa.confirm_button(Q, "Send")
    assert env == [PAYLOAD]  # exactly one send


def _reply(monkeypatch):
    hands_store.set_alias("myself", "Suprasidh")
    monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps({
        "steps": [{"tool": "whatsapp_send", "args": {"contact": "myself", "text": "hello"}}],
        "say": "", "ask": "", "actions_heard": 1}))


@pytest.mark.parametrize("click,sent", [("Send", 1), ("@CLOSED", 0), (None, 0)])
def test_run_shows_buttons_and_acts_on_click(env, monkeypatch, click, sent):
    _reply(monkeypatch)
    calls = []
    monkeypatch.setattr(hands, "banner", lambda text, title="Kai", actions=None, timeout=5, sound=False, on_start=None:
                        calls.append((text, title, actions, timeout)) or (click if actions else None))
    assert hands.run("message myself saying hello") == 0
    first = calls[0]
    assert first[0] == Q and "WhatsApp" in first[1] and first[2] == ["Send"] and first[3] == 120
    assert len(env) == sent
    if click is None:  # no click: the question stays so a spoken yes still works
        assert hands_store.peek_sendable_question() == Q


def test_banner_returns_only_known_button(tmp_path, monkeypatch):
    stub = tmp_path / "stub"
    stub.mkdir()
    tn = stub / "terminal-notifier"
    tn.write_text("#!/bin/sh\necho \"$CLICK\"\n")
    tn.chmod(tn.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("KAI_STUB_BIN", str(stub))
    monkeypatch.setenv("CLICK", "Send")
    assert hands.banner("m", actions=["Send"], timeout=3) == "Send"
    monkeypatch.setenv("CLICK", "@CLOSED")
    assert hands.banner("m", actions=["Send"], timeout=3) == "@CLOSED"
    monkeypatch.setenv("CLICK", "@TIMEOUT")
    assert hands.banner("m", actions=["Send"], timeout=3) is None
    assert hands.banner("m") is None  # no actions: plain banner


def test_only_the_newest_confirmation_keeps_waiting(tmp_path, monkeypatch):
    import os
    import subprocess
    import sys
    import time

    monkeypatch.setenv("HANDS_WAITER_FILE", str(tmp_path / "waiter.pid"))
    old = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"])
    try:
        (tmp_path / "waiter.pid").write_text(str(old.pid))
        hands._become_the_only_waiter()
        for _ in range(20):
            if old.poll() is not None:
                break
            time.sleep(0.1)
        assert old.poll() is not None  # the older waiter was stopped
        assert (tmp_path / "waiter.pid").read_text() == str(os.getpid())
    finally:
        old.kill()


def test_confirm_notification_makes_a_sound(tmp_path, monkeypatch):
    stub = tmp_path / "stub"
    stub.mkdir()
    tn = stub / "terminal-notifier"
    tn.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/args.log"\n')
    tn.chmod(tn.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("KAI_STUB_BIN", str(stub))
    hands.banner("m", actions=["Send"], timeout=2, sound=True)
    assert "-sound default" in (tmp_path / "args.log").read_text()
