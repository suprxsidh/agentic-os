"""recent_commands: short-term memory for "again", "the same", "that"."""
import json
import time

from agentic_os import hands


def _row(text, steps, ts=None, rc=0):
    return json.dumps({"kind": "result", "ts": ts or time.time(), "text": text, "rc": rc, "steps": steps})


def test_recent_keeps_last_commands_and_hides_whatsapp(tmp_path, monkeypatch):
    log = tmp_path / "hands_log.jsonl"
    log.write_text("\n".join([
        _row("volume to 40", [{"tool": "mac_control", "args": {"action": "volume", "value": "40"}}]),
        _row("tell bro hi", [{"tool": "whatsapp_send", "args": {"contact": "bro", "text": "hi"}}]),
        _row("[whatsapp redacted]", [{"tool": "whatsapp_send", "args": {}}]),
        _row("too old", [{"tool": "timer", "args": {}}], ts=time.time() - 5000),
        _row("failed one", [{"tool": "timer", "args": {}}], rc=1),
    ]) + "\n")
    monkeypatch.setenv("HANDS_LOG", str(log))
    monkeypatch.delenv("HANDS_RECENT", raising=False)
    got = hands.recent_commands()
    assert [g["said"] for g in got] == ["volume to 40", "[message]"]  # message text never reaches the prompt
    assert got[1]["did"] == ["whatsapp_send"]  # tool name only: no name, no text
    assert "volume" in got[0]["did"][0]


def test_recent_env_override_and_missing_log(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "none.jsonl"))
    monkeypatch.delenv("HANDS_RECENT", raising=False)
    assert hands.recent_commands() == []
    monkeypatch.setenv("HANDS_RECENT", json.dumps([{"said": "a", "did": ["x"]}]))
    assert hands.recent_commands() == [{"said": "a", "did": ["x"]}]


def test_waiter_kill_checks_the_process(monkeypatch):
    import subprocess
    class R:  # fake `ps` output
        def __init__(self, out): self.stdout = out
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: R("/usr/bin/python3 /x/.venv/bin/agentic hands -- play"))
    assert hands._is_our_waiter(123)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: R("/Applications/Safari.app/Contents/MacOS/Safari"))
    assert not hands._is_our_waiter(123)
