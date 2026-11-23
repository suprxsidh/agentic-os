import json

from agentic_os import phone_link


def test_config_reply_carries_topic(monkeypatch):
    monkeypatch.setenv("NTFY_TOPIC", "abc123topic")
    m = phone_link.config_message(9)
    assert m["type"] == "config_reply" and m["ack"] == 9 and m["ntfy_topic"] == "abc123topic"


def test_config_reply_without_topic(monkeypatch):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    m = phone_link.config_message(2)
    assert m["type"] == "config_reply" and "ntfy_topic" not in m


def test_topic_never_reaches_the_log(monkeypatch):
    monkeypatch.setenv("NTFY_TOPIC", "abc123topic")
    logged = phone_link._loggable(phone_link.config_message(1))
    assert "abc123topic" not in json.dumps(logged)
