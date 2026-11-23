from agentic_os import phone_link, ntfy


def test_pong_carries_idle(monkeypatch):
    monkeypatch.setattr(ntfy, "idle_seconds", lambda: 725.4)
    m = phone_link.pong_message(7)
    assert m["type"] == "pong" and m["ack"] == 7 and m["idle_s"] == 725


def test_pong_without_idle_when_unknown(monkeypatch):
    monkeypatch.setattr(ntfy, "idle_seconds", lambda: None)
    assert "idle_s" not in phone_link.pong_message(1)
