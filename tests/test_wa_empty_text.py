"""Live failure 2026-11-22: a model ask lost the saved text, so an empty message was prepared and Return pressed.

Stubbed model and runners. Nothing real runs.
"""
import json

import pytest

from agentic_os import hands, hands_store, hands_whatsapp as wa

RAVVII = {"name": "Ravvii Kale", "nickname": "", "phones": [{"label": "mobile", "value": "+91 90000 00009"}]}
TEXT = "running ten minutes late, start without me"


@pytest.fixture
def env(tmp_path, monkeypatch):
    for k, f in (("HANDS_PENDING_FILE", "pending.json"), ("HANDS_ALIAS_FILE", "aliases.json"),
                 ("HANDS_LOG", "hands_log.jsonl")):
        monkeypatch.setenv(k, str(tmp_path / f))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.delenv("HANDS_SOURCE", raising=False)
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: [dict(RAVVII)])
    monkeypatch.setattr(wa, "_remember_front_app", lambda: None)
    monkeypatch.setattr(wa, "_frontmost_name", lambda: "Finder")
    monkeypatch.setattr(wa, "_was_running", lambda: True)
    monkeypatch.setattr(wa, "_give_screen_back", lambda *a: None)
    monkeypatch.setattr(hands, "banner", lambda *a, **k: None)
    sent, asked = [], []
    monkeypatch.setattr(wa, "_send_in_front", lambda p: sent.append(p["text"]) or f"Sent to {p['name']}")
    monkeypatch.setattr(hands, "_ask_with_buttons", lambda q, label="Send": asked.append(q) or 0)
    return {"sent": sent, "asked": asked}


def _reply(steps=(), ask=None):
    return {"steps": [{"tool": t, "args": a} for t, a in steps], "say": "", "ask": ask,
            "actions_heard": len(steps), "tier": "cheap"}


def _model(monkeypatch, *replies):
    queue = list(replies)
    monkeypatch.setattr(hands, "decide", lambda text, pending, meta=None: queue.pop(0))


def _pending():
    return json.loads(hands_store._kai_file("HANDS_PENDING_FILE", "x").read_text())


def test_who_is_then_model_ask_then_answer_keeps_original_text(env, monkeypatch):
    _model(monkeypatch,
           _reply([("whatsapp_send", {"contact": "Ravvi", "text": TEXT})]),
           _reply(ask="Who do you mean?"),
           _reply([("whatsapp_send", {"contact": "Ravvii", "text": "saved"})]),
           _reply([("confirm", {"answer": "yes"})]))
    monkeypatch.setattr(wa, "_candidates", lambda c, s: None if s == "Ravvi" else [RAVVII])
    hands.run("message Ravvi " + TEXT)
    assert _pending()["question"].startswith("Who is Ravvi?")
    hands.run("I mean, send it to Ravvii.")  # model ask: payload, waiting_tool must survive
    p = _pending()
    assert p["question"] == "Who do you mean?" and p["payload"]["text"] == TEXT
    assert p["waiting_tool"] == "whatsapp_send"
    hands.run("Ravvii Kale")
    assert env["asked"] == [f"Send to Ravvii Kale: {TEXT}?"]
    hands.run("yes")
    assert env["sent"] == [TEXT]


def test_model_ask_carries_payload_waiting_tool_and_options(env, monkeypatch):
    hands_store.set_pending("Which one?", payload={"text": TEXT, "alias": "Rav"}, waiting_tool="whatsapp_send",
                            options=["A", "B"])
    _model(monkeypatch, _reply(ask="Say again?"))
    hands.run("hmm")
    p = _pending()
    assert p["payload"] == {"text": TEXT, "alias": "Rav"}
    assert p["waiting_tool"] == "whatsapp_send" and p["options"] == ["A", "B"]


def test_empty_text_asks_what_to_say_and_keeps_contact(env):
    with pytest.raises(hands.HandsError, match="What should I say to Ravvii Kale\\?"):
        wa.whatsapp_send({"contact": "Ravvii Kale", "text": "  "})
    p = _pending()
    assert p["waiting_tool"] == "whatsapp_send" and p["payload"]["contact"] == "Ravvii Kale"
    assert env["sent"] == []
    # the answer becomes the text, and the kept contact wins over what the model repeats
    q = wa.whatsapp_send({"contact": "saved", "text": "see you at six"})
    assert q == "Send to Ravvii Kale: see you at six?"


@pytest.mark.parametrize("word", ["saved", "<saved>", "Saved.", "", "placeholder"])
def test_placeholder_without_saved_text_asks(env, word):
    with pytest.raises(hands.HandsError, match="What should I say"):
        wa.whatsapp_send({"contact": "Ravvii Kale", "text": word})


@pytest.mark.parametrize("word", ["saved", "<saved>", ""])
def test_placeholder_is_replaced_by_saved_text(env, monkeypatch, word):
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: [dict(RAVVII)])
    hands_store.set_pending("Who is Ravi?", payload={"text": TEXT, "alias": "Ravi"}, waiting_tool="whatsapp_send")
    q = wa.whatsapp_send({"contact": "Ravvii Kale", "text": word})
    assert q == f"Send to Ravvii Kale: {TEXT}?"
    assert _pending()["payload"]["text"] == TEXT


@pytest.mark.parametrize("text", ["", "   ", None])
def test_send_in_front_refuses_empty_text(env, monkeypatch, text):
    monkeypatch.undo()  # use the real _send_in_front
    calls = []
    monkeypatch.setattr(wa, "RUNNER", lambda *a, **k: calls.append(a) or pytest.fail("ran something"))
    with pytest.raises(wa.HandsError, match="empty"):
        wa._send_in_front({"name": "Ravvii Kale", "number": "+91 90000 00009", "text": text})
    assert calls == []
