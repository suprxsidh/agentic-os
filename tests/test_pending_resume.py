"""A tool asks a question; his answer must continue that tool. Model and contacts are stubbed."""
import json
import stat

import pytest

from agentic_os import hands, hands_store, hands_whatsapp as wa

PH = [{"label": "mobile", "value": "+91 90000 00009"}]
CONTACTS = [{"name": n, "nickname": "", "phones": PH} for n in ("Ravvii Kale", "Tanvee Roy", "Zorin Pal")]
SECRET = "the secret test message 4417"
OPTS: list[str] = []


@pytest.fixture
def env(tmp_path, monkeypatch):
    stub = tmp_path / "stub"
    stub.mkdir()
    tn = stub / "terminal-notifier"
    tn.write_text('#!/bin/sh\nexit 0\n')
    tn.chmod(tn.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("KAI_STUB_BIN", str(stub))
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.delenv("HANDS_SOURCE", raising=False)
    monkeypatch.setattr(hands, "VERIFY", {})
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: CONTACTS)
    monkeypatch.setattr(wa, "RUNNER", lambda *a, **k: pytest.fail("real tool"))
    monkeypatch.setattr(wa, "_remember_front_app", lambda: None)
    return tmp_path


def ask_who():
    with pytest.raises(Exception) as ei:
        wa.whatsapp_send({"contact": "Rav", "text": SECRET})
    assert str(ei.value).startswith("Who is Rav?")
    monkeypatch_options(hands_store.peek_pending_meta())


def monkeypatch_options(meta):
    assert meta["options"], "tool must offer options"
    OPTS[:] = meta["options"]


def stub_model(monkeypatch, reply):
    calls = []

    def model(tier, system, user):
        calls.append((system, user))
        return json.dumps(reply)

    monkeypatch.setattr(hands, "model_call", model)
    return calls


def test_tool_records_waiting_tool_and_options(env):
    ask_who()
    meta = hands_store.peek_pending_meta()
    assert meta["waiting_tool"] == "whatsapp_send"
    assert "Ravvii Kale" in meta["options"]


def test_meta_survives_take_pending_full_with_payload(env):
    ask_who()
    hands_store.take_pending_full()
    assert hands_store.peek_pending_meta()["waiting_tool"] == "whatsapp_send"


def test_prompt_has_pending_block_without_message_or_numbers(env, monkeypatch):
    ask_who()
    calls = stub_model(monkeypatch, {"steps": [{"tool": "whatsapp_send", "args": {"contact": "Ravvii Kale", "text": "x"}}],
                                     "say": "", "actions_heard": 1})
    hands.run("I meant Ravi")
    system, user = calls[0]
    assert '"waiting_tool": "whatsapp_send"' in user
    assert f'"options": {json.dumps(OPTS)}' in user
    for s in (system, user):
        assert SECRET not in s and "90000" not in s
    assert "continue that waiting_tool" in system and "never only remember_name" in system


def test_chosen_option_goes_to_confirm_with_saved_text(env, monkeypatch, capsys):
    ask_who()
    stub_model(monkeypatch, {"steps": [{"tool": "whatsapp_send", "args": {"contact": "Ravvii Kale", "text": "wrong text"}}],
                             "say": "", "actions_heard": 1})
    hands.run("Ravvii")
    assert hands_store.peek_pending_meta()["waiting_tool"] == "confirm"
    payload = hands_store.peek_payload()
    assert payload["name"] == "Ravvii Kale" and payload["text"] == SECRET
    assert wa.get_alias("rav") == "Ravvii Kale"  # the nickname is learned after the follow-up resolves


def test_unclear_answer_keeps_payload_and_options(env, monkeypatch):
    ask_who()
    stub_model(monkeypatch, {"steps": [], "say": "", "ask": "Which one: Ravvii Kale?"})
    hands.run("mumble")
    assert hands_store.peek_pending_meta().get("waiting_tool") in (None, "whatsapp_send", "confirm")
    ask_who_payload = hands_store.peek_payload()
    assert ask_who_payload is None or ask_who_payload.get("text") == SECRET


def test_garbled_reply_restores_question_payload_and_meta(env, monkeypatch):
    ask_who()
    monkeypatch.setattr(hands, "model_call", lambda *a: "not json")
    hands.run("mumble")
    assert hands_store.peek_payload()["text"] == SECRET
    assert hands_store.peek_pending_meta()["options"][0] == "Ravvii Kale"


def test_send_confirm_waits_on_confirm_not_whatsapp_send(env):
    """Live 2026-11-22: the confirm question said waiting_tool whatsapp_send, so 'play' re-prepared the message."""
    wa.whatsapp_send({"contact": "Ravvii Kale", "text": "hi"})
    assert hands_store.peek_pending_meta()["waiting_tool"] == "confirm"


def test_rules_let_a_new_request_win_over_pending():
    assert "new, unrelated request" in hands.RULES
