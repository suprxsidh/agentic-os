"""I7: the Mac adds ms stage times to each command reply and logs them. phone_ts is optional."""
import time

from agentic_os import phone_link


def _drain(monkeypatch, cmd, runner):
    sent, logged = [], []
    monkeypatch.setattr(phone_link, "_paired", lambda: {"last_seen_seq": 0, "pair_id": "p"})
    monkeypatch.setattr(phone_link, "_save_pair", lambda p: None)
    monkeypatch.setattr(phone_link, "_poll", lambda pair, last, wait: [{"seq": 1, "expires": time.time() + 30}])
    monkeypatch.setattr(phone_link, "verify_envelope", lambda pair, env: True)
    monkeypatch.setattr(phone_link, "open_envelope", lambda pair, env: cmd)
    monkeypatch.setattr(phone_link, "_ack", lambda pair, upto: None)
    monkeypatch.setattr(phone_link, "retry_pending_revoke", lambda: False)
    monkeypatch.setattr(phone_link, "log_event", lambda kind, **f: logged.append((kind, f)))
    monkeypatch.setattr(phone_link, "send", lambda m, ttl=0, private=False: sent.append(m) or 2)
    phone_link._drain_locked(0, runner=runner)
    return sent, logged


def _runner(text, alts=None):
    phone_link._CURRENT.hands_start_ms = int(time.time() * 1000)
    return True, "done", "done", False, None, None


def test_reply_and_log_carry_mac_stage_times(monkeypatch):
    sent, logged = _drain(monkeypatch, {"type": "command", "text": "pause"}, _runner)
    mac = sent[0]["mac_ts"]
    assert mac["recv_ms"] <= mac["hands_start_ms"] <= mac["reply_ms"]
    assert "phone_ts" not in sent[0]  # absent from an old phone: tolerated
    stages = [f for k, f in logged if k == "stages"]
    assert stages and stages[0]["mac_ts"] == mac


def test_phone_ts_is_cleaned_echoed_and_logged(monkeypatch):
    cmd = {"type": "command", "text": "pause",
           "phone_ts": {"speech_end_ms": 1700000000000, "send_ms": 1700000000200, "bad": "x", "f": 1.5, "t": True}}
    sent, logged = _drain(monkeypatch, cmd, _runner)
    assert sent[0]["phone_ts"] == {"speech_end_ms": 1700000000000, "send_ms": 1700000000200}
    assert [f for k, f in logged if k == "stages"][0]["phone_ts"] == sent[0]["phone_ts"]


def test_garbage_phone_ts_does_not_break_the_reply(monkeypatch):
    sent, _ = _drain(monkeypatch, {"type": "command", "text": "pause", "phone_ts": "nope"}, _runner)
    assert sent[0]["ok"] is True and "phone_ts" not in sent[0]
