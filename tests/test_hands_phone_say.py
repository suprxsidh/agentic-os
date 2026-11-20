"""Phone block 3, plan item 5 (Mac side): hands prints a PHONE_SAY line for the phone, and phone_link parses it."""
import subprocess

import pytest

from agentic_os import hands, hands_store, hands_tools, mac_apps, phone_link


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.delenv("HANDS_SOURCE", raising=False)
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))
    monkeypatch.setattr(hands_tools, "RUNNER", lambda *a, **k: pytest.fail("real tool call"))
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: [])
    calls = []
    for name, (schema, _) in list(hands.REGISTRY.items()):
        monkeypatch.setitem(hands.REGISTRY, name,
                            (schema, lambda args, n=name: calls.append((n, args)) or "ok"))
    monkeypatch.setattr(hands.subprocess, "run", lambda *a, **k: pytest.fail("subprocess in hands"))
    monkeypatch.setattr(hands.shutil, "which", lambda *a, **k: "/nonexistent/terminal-notifier")
    monkeypatch.setattr(hands, "_wait_for_click", lambda *a, **k: None)
    monkeypatch.setattr(hands, "VERIFY", {})  # effect checks are tested in test_hands_verify.py
    return calls


def _decide(monkeypatch, steps, say="", ask=None):
    reply = {"steps": [{"tool": t, "args": a} for t, a in steps], "say": say, "actions_heard": len(steps),
             "ask": ask, "tier": "cheap"}
    monkeypatch.setattr(hands, "decide", lambda text, pending: reply)


def _run(capsys, text="do it"):
    hands.run(text)
    return [x for x in capsys.readouterr().out.splitlines() if x.strip()]


def test_phone_say_is_built_from_tool_results_never_the_model_say(env, monkeypatch, capsys):
    # Kai generic fixes step 1.4: the spoken reply comes from what ran, not from the model's say.
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    _decide(monkeypatch, [("open_app", {"name": "Arc"})], say="Opened Arc for you.")
    lines = _run(capsys)
    assert lines[-1] == "PHONE_SAY: " + hands.short_say([{"tool": "open_app", "args": {"name": "Arc"}}])
    assert "Opened Arc for you" not in "\n".join(lines)
    assert sum(l.startswith("PHONE_SAY") for l in lines) == 1


def test_phone_say_falls_back_to_code_built_line(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    _decide(monkeypatch, [("open_app", {"name": "Arc"})], say="   ")
    lines = _run(capsys)
    assert lines[-1].startswith("PHONE_SAY: ")
    assert lines[-1] != "PHONE_SAY: "
    assert "open app" in lines[-1] and "Arc" in lines[-1]


def test_phone_say_is_one_line_and_capped(env, monkeypatch, capsys):
    # a long, multi-line model say is ignored; the code-built line is one line and at most 300 characters
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    _decide(monkeypatch, [("open_app", {"name": "Arc"})], say="line one\nline two " + "x" * 600)
    lines = _run(capsys)
    assert sum(l.startswith("PHONE_SAY") for l in lines) == 1
    assert "line two" not in lines[-1] and "xxxx" not in "\n".join(lines)
    assert len(lines[-1]) <= len("PHONE_SAY: ") + 300


@pytest.mark.parametrize("tool", ["whatsapp_send", "confirm"])
def test_whatsapp_never_leaks_text_into_phone_say(env, monkeypatch, capsys, tool):
    # HANDS_SOURCE=phone holds these tools; the held path must also say nothing about the content.
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    secret = "TOPSECRET-meet-at-9"
    _decide(monkeypatch, [(tool, {"contact": "Mum", "text": secret, "answer": secret})], say=f"Sent {secret}")
    out = "\n".join(_run(capsys))
    assert secret not in out
    last = out.splitlines()[-1]
    assert last.startswith("PHONE_SAY: ")
    assert "Mum" not in last


def test_whatsapp_step_after_other_steps_does_not_leak_in_say(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    secret = "TOPSECRET-pin-1234"
    _decide(monkeypatch, [("open_app", {"name": "Arc"}), ("whatsapp_send", {"contact": "Mum", "text": secret})],
            say=f"Told Mum {secret}")
    out = "\n".join(_run(capsys))
    assert secret not in out.splitlines()[-1]


def test_ask_is_spoken(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    _decide(monkeypatch, [], ask="Which Arc, the app or the site?")
    lines = _run(capsys)
    assert lines[-1] == "PHONE_SAY: Which Arc, the app or the site?"


def test_no_phone_say_without_hands_source(env, monkeypatch, capsys):
    monkeypatch.setattr(hands, "banner", lambda *a, **k: None)  # Mac runs post a banner; not under test
    _decide(monkeypatch, [("open_app", {"name": "Arc"})], say="Opened Arc.")
    assert "PHONE_SAY" not in "\n".join(_run(capsys))


def test_no_phone_say_for_other_source_value(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_SOURCE", "mac")
    monkeypatch.setattr(hands, "banner", lambda *a, **k: None)
    _decide(monkeypatch, [("open_app", {"name": "Arc"})], say="Opened Arc.")
    assert "PHONE_SAY" not in "\n".join(_run(capsys))


# run_command_full parses the line
def _fake_run(stdout, rc=0):
    seen = {}

    def run(argv, **kw):
        seen["env"] = kw.get("env", {})
        return subprocess.CompletedProcess(argv, rc, stdout=stdout, stderr="")
    return run, seen


def test_run_command_full_parses_say_and_reply(monkeypatch):
    run, seen = _fake_run("Heard: volume 30. Did: volume 30.\nPHONE_SAY: volume 30, done\n")
    monkeypatch.setattr(phone_link.subprocess, "run", run)
    ok, line, say = phone_link.run_command_full("volume 30")
    assert (ok, line, say) == (True, "Heard: volume 30. Did: volume 30.", "volume 30, done")
    assert seen["env"].get("HANDS_SOURCE") == "phone"


def test_run_command_full_without_say_line(monkeypatch):
    run, _ = _fake_run("Heard: x. Did: y.\n")
    monkeypatch.setattr(phone_link.subprocess, "run", run)
    assert phone_link.run_command_full("x") == (True, "Heard: x. Did: y.", "")


def test_run_command_full_say_in_the_middle_is_not_parsed(monkeypatch):
    run, _ = _fake_run("PHONE_SAY: early\nHeard: x. Did: y.\n")
    monkeypatch.setattr(phone_link.subprocess, "run", run)
    _, line, say = phone_link.run_command_full("x")
    assert say == "" and line == "Heard: x. Did: y."


def test_run_command_full_caps_say_and_keeps_failure(monkeypatch):
    run, _ = _fake_run("Model failed, try again.\nPHONE_SAY: " + "y" * 900 + "\n", rc=1)
    monkeypatch.setattr(phone_link.subprocess, "run", run)
    ok, line, say = phone_link.run_command_full("x")
    assert ok is False and line == "Model failed, try again." and len(say) <= 300


def test_run_command_full_timeout_gives_say(monkeypatch):
    def run(*a, **k):
        raise subprocess.TimeoutExpired("x", 1)
    monkeypatch.setattr(phone_link.subprocess, "run", run)
    ok, line, say = phone_link.run_command_full("x")
    assert ok is False and say
