"""Schema 2 result rows: one complete row per command, WhatsApp content redacted."""
import json
import stat
import subprocess
from pathlib import Path

import pytest

from agentic_os import hands, hands_store, hands_tools, hands_trace, hands_whatsapp as wa, mac_apps

FIXTURE = Path(__file__).parent / "fixtures" / "arc_sidebar_synthetic.json"


def reply(*steps, say="", heard=None):
    n = sum(1 for t, _ in steps if t != "none") if heard is None else heard
    return json.dumps({"steps": [{"tool": t, "args": a} for t, a in steps], "say": say,
                       "actions_heard": n})


OPEN = reply(("open_app", {"name": "Sonora"}))
NONE = reply(("none", {}))


@pytest.fixture
def env(tmp_path, monkeypatch):
    stub = tmp_path / "stub"
    stub.mkdir()
    tn = stub / "terminal-notifier"
    tn.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/banner.log"\n')
    tn.chmod(tn.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("KAI_STUB_BIN", str(stub))
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.delenv("HANDS_FAST", raising=False)
    monkeypatch.delenv("HANDS_SMART", raising=False)
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))
    # no test may reach a real tool: fakes either record or fail loudly
    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(hands_tools, "RUNNER", no_real)
    monkeypatch.setattr(hands_tools._launcher, "wezterm_launch", no_real)
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: ["Sonora", "Arc"])
    opened = []
    import subprocess

    def fake_open(argv, timeout=10):
        assert argv[:2] == ["open", "-a"], f"real tool call attempted: {argv!r}"
        opened.append(argv[2])
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(hands_tools, "RUNNER", fake_open)
    monkeypatch.setenv("HANDS_ARC_SIDEBAR", str(FIXTURE))
    monkeypatch.setenv("HANDS_PROJECT_ROOTS", str(tmp_path / "proj"))
    return tmp_path




def results(tmp):
    p = tmp / "hands_log.jsonl"
    rows = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
    return [r for r in rows if r.get("kind") == "result"]


def test_done_row_has_tools_args_result_timing(env, monkeypatch):
    monkeypatch.setenv("HANDS_STUB_REPLY", OPEN)
    assert hands.run("open sonora") == 0
    (row,) = results(env)
    assert row["schema"] == 2 and row["kind"] == "result" and row["rc"] == 0
    assert row["outcome"] == "done" and row["source"] == "voice" and row["text"] == "open sonora"
    (step,) = row["steps"]
    assert step["tool"] == "open_app" and step["args"] == {"name": "Sonora"} and step["ok"] is True
    assert "Sonora" in step["result"] and isinstance(step["ms"], int)
    assert row["tier"] and isinstance(row["model_ms"], int) and row["total_ms"] >= 0
    assert row["answered_pending"] is False and len(row["cmd"]) == 8


def test_source_comes_from_env(env, monkeypatch):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    monkeypatch.setenv("HANDS_STUB_REPLY", OPEN)
    hands.run("open sonora")
    assert results(env)[0]["source"] == "phone"


def test_not_understood_row(env, monkeypatch):
    monkeypatch.setenv("HANDS_STUB_REPLY", NONE)
    assert hands.run("blah blah") == 0
    assert results(env)[0]["outcome"] == "not_understood"


def test_no_speech_row(env):
    assert hands.run("   ") == 1
    (row,) = results(env)
    assert row["outcome"] == "no_speech" and row["rc"] == 1 and row["steps"] == []


def test_model_failure_row(env, monkeypatch):
    def boom(*a):
        raise hands.ProviderError("down")
    monkeypatch.setattr(hands, "model_call", boom)
    monkeypatch.setattr(hands, "_offline", lambda: False)
    assert hands.run("open sonora") == 1
    assert results(env)[0]["outcome"] == "model_failed"


def test_step_failure_row_names_error(env, monkeypatch):
    monkeypatch.setenv("HANDS_STUB_REPLY", OPEN)

    def broken(args):
        raise RuntimeError("no such app")
    monkeypatch.setitem(hands.REGISTRY, "open_app", (hands.REGISTRY["open_app"][0], broken))
    assert hands.run("open sonora") == 1
    row = results(env)[0]
    assert row["outcome"] == "step_failed" and row["error_class"] == "RuntimeError"
    assert row["steps"][0]["ok"] is False and row["steps"][0]["error"] == "no such app"


def test_ask_row_and_answered_pending(env, monkeypatch):
    hands_store.set_pending("Which one?")
    monkeypatch.setenv("HANDS_STUB_REPLY", OPEN)
    hands.run("the first")
    assert results(env)[0]["answered_pending"] is True


def test_failed_message_command_is_redacted(env, monkeypatch):
    def boom(*a):
        raise hands.ProviderError("down")
    monkeypatch.setattr(hands, "model_call", boom)
    monkeypatch.setattr(hands, "_offline", lambda: False)
    hands.run("send a message to Rahul saying the secret plan")
    row = results(env)[0]
    assert row["text"] == "[whatsapp redacted]" and "secret" not in json.dumps(row)


def test_whatsapp_row_has_no_text_name_or_number(env, monkeypatch):
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: [
        {"name": "Rahul Sharma", "nickname": "", "phones": [{"label": "mobile", "value": "+91 98765 43210"}]}])
    monkeypatch.setenv("HANDS_STUB_REPLY", json.dumps({
        "steps": [{"tool": "whatsapp_send", "args": {"contact": "Rahul Sharma", "text": "the secret plan"}}],
        "say": "", "ask": "", "actions_heard": 1}))
    monkeypatch.setattr(hands, "banner", lambda *a, **k: None)
    hands.run("message Rahul Sharma saying the secret plan")
    raw = (env / "hands_log.jsonl").read_text()
    assert "secret" not in raw and "98765" not in raw  # the spec allows the contact name and text length
    row = results(env)[0]
    assert row["text"] == "[whatsapp redacted]" and row["steps"][0]["tool"] == "whatsapp_send"
    assert row["steps"][0]["args"] == {"text_len": 15} and "Rahul" not in json.dumps(row)


def test_log_failure_never_raises(env, monkeypatch):
    monkeypatch.setenv("HANDS_LOG", "/proc/not/writable/hands.jsonl")
    monkeypatch.setenv("HANDS_STUB_REPLY", OPEN)
    assert hands.run("open sonora") == 0


def test_finish_without_start_is_a_noop():
    hands_trace._state.clear()
    hands_trace.finish(0)
    hands_trace.note(x=1)
    hands_trace.step("t", {}, "r", True, 1)


def test_finish_never_runs_git(tmp_path, monkeypatch):
    """M5: the trace row takes the version from agentd's record, with no subprocess."""
    import subprocess
    from agentic_os import code_version
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    monkeypatch.delenv("AGENTD_CODE_VERSION", raising=False)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("subprocess in finish"))
    monkeypatch.setattr(code_version, "_cache", {})
    code_version.read_record  # state dir exists via config
    (tmp_path / "state").mkdir(exist_ok=True)
    (tmp_path / "state" / "agentd_version.json").write_text('{"version": "abc1234"}')
    hands_trace.start("hello")
    hands_trace.finish(0)
    row = json.loads((tmp_path / "log.jsonl").read_text().splitlines()[-1])
    assert row["version"] == "abc1234"
