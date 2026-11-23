"""The phone log never holds what he said or what a WhatsApp or name-saving reply says. Synthetic names only."""
import time

import pytest

from agentic_os import phone_link

SECRET = "ask Pinky how she is"


@pytest.fixture
def drain_env(tmp_path, monkeypatch):
    monkeypatch.setenv("PHONE_LOG_PATH", str(tmp_path / "phone_log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    sent = []

    def drain(cmds, runner):
        pair = {"pair_id": "p", "state": "paired", "send_seq": 0, "last_seen_seq": 0}
        monkeypatch.setattr(phone_link, "_paired", lambda: dict(pair))
        monkeypatch.setattr(phone_link, "_save_pair", lambda p: None)
        monkeypatch.setattr(phone_link, "retry_pending_revoke", lambda: True)
        monkeypatch.setattr(phone_link, "_poll", lambda p, a, w: [{"seq": n, "expires": int(time.time()) + 60} for n in cmds])
        monkeypatch.setattr(phone_link, "verify_envelope", lambda p, e: True)
        monkeypatch.setattr(phone_link, "open_envelope", lambda p, e: dict(cmds[e["seq"]]))
        monkeypatch.setattr(phone_link, "_ack", lambda p, u: None)
        monkeypatch.setattr(phone_link, "seal", lambda p, m, s, ttl=0: sent.append(m) or {"x": 1})
        monkeypatch.setattr(phone_link, "_post", lambda *a, **k: {})
        phone_link.drain(runner=runner)
        return (tmp_path / "phone_log.jsonl").read_text()
    return drain


def test_h2_command_text_never_logged_even_without_whatsapp_words(drain_env):
    log = drain_env({1: {"type": "command", "text": SECRET, "alts": ["ask Pinki how she is"]}},
                    lambda text, alts=None: (True, "ok", "ok", False, None))
    assert "Pinky" not in log and "Pinki" not in log
    assert "20 chars" in log  # length stays, for debugging


def test_h3_private_flag_hides_reply_text_say_and_spoken(drain_env):
    def runner(text, alts=None):
        phone_link._CURRENT.private = True  # hands printed PHONE_PRIVATE
        return True, "Sent.", "Sent to Ravi", False, None, "Sent to Ravi"
    log = drain_env({1: {"type": "command", "text": "yes"}}, runner)
    assert "Ravi" not in log
    assert log.count("[hidden]") >= 3


def test_h3_hands_private_line_is_parsed(monkeypatch):
    class R:
        returncode = 0
        stdout = "Saved\nPHONE_PRIVATE: 1\nPHONE_SPOKEN: Saved bro is Ravi\nPHONE_SAY: Saved bro is Ravi\n"
    monkeypatch.setattr(phone_link.subprocess, "run", lambda *a, **k: R())
    phone_link._CURRENT.private = False
    out = phone_link.run_command_spoken("remember bro")
    assert phone_link._CURRENT.private is True
    assert out[5] == "Saved bro is Ravi"
