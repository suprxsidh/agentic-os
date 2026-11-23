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


def test_state_dir_0700_and_files_0600(tmp_path, monkeypatch):
    import os
    import stat
    from agentic_os import now_playing
    d = tmp_path / "state"
    d.mkdir(mode=0o755)
    monkeypatch.setenv("AGENTIC_STATE", str(d))
    old = d / "last_target.json"
    old.write_text("{}")
    old.chmod(0o644)  # a file from before the fix
    last_target.record("open_app", {"app": "Notes"}, "ok")
    monkeypatch.setattr(now_playing, "READER", lambda: {"title": "x"})
    now_playing._work()
    assert stat.S_IMODE(os.stat(d).st_mode) == 0o700
    for n in ("last_target.json", "now_playing.json"):
        assert stat.S_IMODE(os.stat(d / n).st_mode) == 0o600, n


def test_chain_keeps_every_step_of_the_last_command():
    """L10: "pause and open Notes" must keep the media step, not only open_app."""
    steps = [("transport", {"action": "pause"}, "paused"), ("open_app", {"name": "Notes"}, "opened")]
    last_target.record_command(steps)
    got = last_target.for_prompt()
    assert [s["tool"] for s in got] == ["transport", "open_app"]


def test_chain_keeps_at_most_five_and_skips_private_steps():
    steps = [("mac_control", {"n": i}, "ok") for i in range(7)]
    steps.insert(3, ("whatsapp_send", {"text": "secret"}, "sent"))
    last_target.record_command(steps)
    got = last_target.for_prompt()
    assert len(got) == 5 and "secret" not in json.dumps(got)
    assert json.loads(got[-1]["args"]) == {"n": 6}


def test_new_command_replaces_the_old_chain_and_stays_fresh_300s():
    last_target.record_command([("transport", {"action": "pause"}, "ok"), ("open_app", {"name": "Notes"}, "ok")])
    last_target.record_command([("timer", {"s": 5}, "ok")])
    assert last_target.for_prompt()["tool"] == "timer"
    assert last_target.for_prompt(now=time.time() + 299) != "unknown"
    assert last_target.for_prompt(now=time.time() + 301) == "unknown"
