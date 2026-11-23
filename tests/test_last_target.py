import json
import time

from agentic_os import hands, last_target


def test_record_then_prompt_has_tool_args_result():
    last_target.record("mac_control", {"action": "volume", "value": "40"}, "volume 40")
    got = last_target.for_prompt()
    assert got["tool"] == "mac_control" and "40" in got["args"] and got["result"] == "volume 40"
    assert "ts" not in got


def test_old_or_missing_is_unknown():
    assert last_target.for_prompt() == "unknown"
    last_target.record("transport", {"action": "next"}, "ok")
    assert last_target.for_prompt(now=time.time() + 301) == "unknown"


def test_whatsapp_and_none_never_kept():
    for tool in ("whatsapp_send", "confirm", "none"):
        last_target.record(tool, {"text": "secret"}, "sent")
    assert last_target.for_prompt() == "unknown"


def test_env_override_for_eval(monkeypatch):
    monkeypatch.setenv("HANDS_LAST_TARGET", json.dumps({"tool": "timer"}))
    assert last_target.for_prompt() == {"tool": "timer"}
    monkeypatch.setenv("HANDS_LAST_TARGET", "{}")
    assert last_target.for_prompt() == "unknown"


def test_build_context_carries_last_target():
    last_target.record("open_app", {"name": "Notes"}, "opened")
    assert hands.build_context()["last_target"]["tool"] == "open_app"
    assert "last_target in Data" in hands.RULES
