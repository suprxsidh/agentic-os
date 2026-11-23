"""WhatsApp sending from the phone: prepare returns a card, only a signed tap sends.

Every sender is a stub. Names and texts here are synthetic."""
import json
import time

import pytest

from agentic_os import hands, hands_store, hands_tools, mac_apps, phone_link
from agentic_os import hands_whatsapp as wa

CONTACT = {"name": "Zed Quill", "nickname": "", "phones": [{"label": "mobile", "value": "+91 90000 00001"}]}
TEXT = "secret-message-xyz"
_uid = iter(range(10_000))


@pytest.fixture
def env(tmp_path, monkeypatch):
    for k, v in (("HANDS_PENDING_FILE", "pending.json"), ("HANDS_ALIAS_FILE", "aliases.json"),
                 ("HANDS_LOG", "hands_log.jsonl")):
        monkeypatch.setenv(k, str(tmp_path / v))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setenv("PHONE_LOG_PATH", str(tmp_path / "phone_log.jsonl"))
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    monkeypatch.delenv("HANDS_TAP", raising=False)
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))
    monkeypatch.setattr(hands_tools, "RUNNER", lambda *a, **k: pytest.fail("real tool"))
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: [])
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: [dict(CONTACT)])
    monkeypatch.setattr(wa, "_remember_front_app", lambda: None)
    sent = []
    monkeypatch.setattr(wa, "_send", lambda payload: sent.append(dict(payload)) or f"Sent to {payload['name']}")
    replies = []  # what decide() answers next, one per call
    seen = []

    def decide(text, pending, meta=None):
        seen.append(pending)
        return replies.pop(0)
    monkeypatch.setattr(hands, "decide", decide)
    return {"sent": sent, "replies": replies, "seen": seen, "tmp": tmp_path}


def reply(*steps, ask=None):
    return {"steps": [{"tool": t, "args": a} for t, a in steps] or [{"tool": "none", "args": {}}],
            "say": "", "actions_heard": 1, "ask": ask, "tier": "cheap"}


def run(text):
    return hands.run(text, utterance_id=f"u{next(_uid)}")


def prepare(env, capsys):
    env["replies"].append(reply(("whatsapp_send", {"contact": "zed", "text": TEXT})))
    assert run("send zed hi") == 0
    return capsys.readouterr().out


def card_of(out):
    line = next(x for x in out.splitlines() if x.startswith(hands.CARD_PREFIX))
    return json.loads(line[len(hands.CARD_PREFIX):])


def test_prepare_returns_card_and_sends_nothing(env, capsys):
    out = prepare(env, capsys)
    card = card_of(out)
    assert card["kind"] == "whatsapp" and card["to"] == "Zed Quill" and card["text"] == TEXT and card["id"]
    assert out.splitlines()[-1] == f"PHONE_SAY: Send to Zed Quill: {TEXT}?"
    assert TEXT not in out.replace(out.splitlines()[-2], "").replace(out.splitlines()[-1], "")  # only card + say carry it
    assert env["sent"] == []
    assert hands_store.peek_payload()["id"] == card["id"]


def tap(card_id, answer, monkeypatch):
    monkeypatch.setenv("HANDS_TAP", f"{card_id}:{answer}")
    try:
        return hands.run("[tap]", utterance_id=f"u{next(_uid)}")
    finally:
        monkeypatch.delenv("HANDS_TAP")


def test_tap_yes_with_matching_id_sends_once(env, capsys, monkeypatch):
    card = card_of(prepare(env, capsys))
    assert tap(card["id"], "yes", monkeypatch) == 0
    out = capsys.readouterr().out
    assert len(env["sent"]) == 1 and env["sent"][0]["text"] == TEXT
    assert out.splitlines()[-1] == "PHONE_SAY: Sent."
    assert "Zed" not in out and TEXT not in out
    assert tap(card["id"], "yes", monkeypatch) == 1  # a second tap finds nothing
    assert len(env["sent"]) == 1


def test_unverified_send_is_not_called_sent(env, capsys, monkeypatch):
    monkeypatch.setattr(wa, "_send", lambda p: "Pressed Return for Zed Quill, not confirmed")
    card = card_of(prepare(env, capsys))
    assert tap(card["id"], "yes", monkeypatch) == 1
    assert "Not confirmed" in capsys.readouterr().out


def test_voice_yes_from_phone_does_not_send_and_keeps_pending(env, capsys):
    card = card_of(prepare(env, capsys))
    env["replies"].append(reply(("confirm", {"answer": "yes"})))
    assert run("yes") == 0
    out = capsys.readouterr().out
    assert env["sent"] == []
    assert "Tap Send on the card" in out
    assert card_of(out)["id"] == card["id"]  # the card comes back
    assert hands_store.peek_payload()["id"] == card["id"]
    assert hands_store.peek_sendable_question() == f"Send to Zed Quill: {TEXT}?"
    assert tap(card["id"], "yes", monkeypatch=pytest.MonkeyPatch()) == 0  # the tap still works
    assert len(env["sent"]) == 1


def test_stale_id_refused_and_pending_kept(env, capsys, monkeypatch):
    card = card_of(prepare(env, capsys))
    assert tap("deadbeef", "yes", monkeypatch) == 1
    out = capsys.readouterr().out
    assert "old" in out.lower() and env["sent"] == []
    assert hands_store.peek_payload()["id"] == card["id"]
    assert tap("deadbeef", "no", monkeypatch) == 1  # a stale cancel is refused too
    assert hands_store.peek_payload()["id"] == card["id"]


def test_new_prepare_makes_old_card_stale(env, capsys, monkeypatch):
    old = card_of(prepare(env, capsys))
    new = card_of(prepare(env, capsys))
    assert old["id"] != new["id"]
    assert tap(old["id"], "yes", monkeypatch) == 1
    assert env["sent"] == []


def test_cancel_drops(env, capsys, monkeypatch):
    card = card_of(prepare(env, capsys))
    assert tap(card["id"], "no", monkeypatch) == 0
    assert "Cancelled" in capsys.readouterr().out
    assert env["sent"] == [] and hands_store.peek_payload() is None
    assert tap(card["id"], "yes", monkeypatch) == 1  # nothing left to send
    assert env["sent"] == []


def test_who_is_answer_from_phone_works(env, capsys):
    env["replies"].append(reply(("whatsapp_send", {"contact": "qq", "text": TEXT})))
    run("send qq hi")
    out = capsys.readouterr().out
    assert "Who is qq?" in out and hands_store.peek_pending_meta()["waiting_tool"] == "whatsapp_send"
    env["replies"].append(reply(("whatsapp_send", {"contact": "Zed Quill", "text": ""})))
    run("zed quill")
    out = capsys.readouterr().out
    assert env["seen"][-1] == "Who is qq?"  # the phone answered the pending question
    card = card_of(out)
    assert card["to"] == "Zed Quill" and card["text"] == TEXT  # payload survived
    assert env["sent"] == []


def test_voice_no_from_phone_drops_without_sending(env, capsys):
    prepare(env, capsys)
    env["replies"].append(reply(("confirm", {"answer": "no"})))
    run("no")
    assert env["sent"] == [] and hands_store.peek_payload() is None


def test_other_held_tools_stay_held(env, capsys):
    env["replies"].append(reply(("claude_in_wezterm", {"project": "kai"})))
    run("start claude")
    assert "tap" in capsys.readouterr().out.lower()


def test_trace_log_hides_text_and_name(env, capsys, monkeypatch):
    card = card_of(prepare(env, capsys))
    tap(card["id"], "yes", monkeypatch)
    blob = ""
    for p in env["tmp"].rglob("*.jsonl"):
        blob += p.read_text()
    assert blob and TEXT not in blob and "Zed" not in blob


# ---- phone_log ----
def _log_text(env):
    p = env["tmp"] / "phone_log.jsonl"
    return p.read_text() if p.exists() else ""


def test_phone_log_redacts_card_reply(env):
    msg = {"type": "reply", "ack": 3, "ok": True, "text": "Heard: [hidden]", "say": f"Send to Zed Quill: {TEXT}?",
           "confirm": {"kind": "whatsapp", "to": "Zed Quill", "text": TEXT, "id": "ab12cd34"}}
    phone_link.log_event("sent", seq=1, type="reply", message=phone_link._loggable(msg))
    log = _log_text(env)
    assert TEXT not in log and "Zed" not in log and "ab12cd34" in log


def test_phone_log_redacts_whatsapp_turns_in_drain(env, monkeypatch):
    pair = {"pair_id": "p", "state": "paired", "send_seq": 0, "last_seen_seq": 0}
    cmds = {1: {"type": "command", "text": f"send zed {TEXT}"},
            2: {"type": "confirm", "tap": True, "id": "ab12cd34", "answer": "yes"},
            3: {"type": "confirm", "answer": "yes", "id": "ab12cd34"}}
    sent = []
    monkeypatch.setattr(phone_link, "_paired", lambda: dict(pair))
    monkeypatch.setattr(phone_link, "_save_pair", lambda p: None)
    monkeypatch.setattr(phone_link, "retry_pending_revoke", lambda: True)
    monkeypatch.setattr(phone_link, "_poll", lambda p, a, w: [{"seq": n, "expires": int(time.time()) + 60} for n in cmds])
    monkeypatch.setattr(phone_link, "verify_envelope", lambda p, e: True)
    monkeypatch.setattr(phone_link, "open_envelope", lambda p, e: dict(cmds[e["seq"]]))
    monkeypatch.setattr(phone_link, "_ack", lambda p, u: None)
    monkeypatch.setattr(phone_link, "seal", lambda p, m, s, ttl=0: sent.append(m) or {"x": 1})
    monkeypatch.setattr(phone_link, "_post", lambda *a, **k: {})
    taps = []

    def runner(text):
        hands_store.set_pending(f"Send to Zed Quill: {TEXT}?", payload={"number": "1", "text": TEXT, "name": "Zed Quill",
                                                                         "id": "ab12cd34"}, waiting_tool="confirm")
        return True, "Heard: [hidden]", f"Send to Zed Quill: {TEXT}?", False, \
            {"kind": "whatsapp", "to": "Zed Quill", "text": TEXT, "id": "ab12cd34"}
    phone_link.drain(runner=runner, tapper=lambda i, a: taps.append((i, a)) or (True, "Sent.", "Sent.", False, None))
    log = _log_text(env)
    assert TEXT not in log and "Zed" not in log
    assert taps == [("ab12cd34", "yes")]  # the untapped confirm (seq 3) never reached the sender
    replies = [m for m in sent if m["type"] == "reply"]
    assert replies[0]["confirm"]["text"] == TEXT  # the phone gets the exact card
    assert replies[2]["ok"] is False and "Tap Send" in replies[2]["text"]


def test_parse_card_rejects_junk():
    assert phone_link._parse_card("not json") is None
    assert phone_link._parse_card(json.dumps({"kind": "other", "to": "a", "text": "b", "id": "c"})) is None
    assert phone_link._parse_card(json.dumps({"kind": "whatsapp", "to": "a", "text": "", "id": "c"})) is None


def test_phone_private_line_for_send_tap_and_remember_name(env, capsys, monkeypatch):
    out = prepare(env, capsys)
    assert hands.PRIVATE_LINE in out.splitlines()
    card = card_of(out)
    tap(card["id"], "yes", monkeypatch)
    assert hands.PRIVATE_LINE in capsys.readouterr().out.splitlines()
    monkeypatch.setitem(hands.REGISTRY, "remember_name",
                        (hands.REGISTRY["remember_name"][0], lambda a: f"Saved: {a['alias']} is {a['contact']}"))
    env["replies"].append(reply(("remember_name", {"alias": "bro", "contact": "Ravi Kumar"})))
    run("remember bro is ravi kumar")
    out = capsys.readouterr().out
    assert hands.PRIVATE_LINE in out.splitlines() and "Ravi" not in out.splitlines()[0]  # line 1 lands in a log file
    env["replies"].append(reply(("none", {})))
    run("hello")
    assert hands.PRIVATE_LINE not in capsys.readouterr().out
