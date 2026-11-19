"""Phone block 2 tests (plan items 1, 4, 5), written from the plan only.

A real local relay carries the traffic. `drain` runs in-process with a fake runner,
so no real `agentic hands` ever starts.
"""
import re
import subprocess
import time

import pytest

from agentic_os import phone_link


@pytest.fixture
def mac(phone_env, monkeypatch):
    """Paired Mac + stand-in phone. The Mac library reads the harness dirs."""
    monkeypatch.setenv("AGENTIC_PHONE_DIR", str(phone_env.mac_dir))
    monkeypatch.setenv("PHONE_LOG_PATH", str(phone_env.log))
    monkeypatch.setenv("PHONE_RELAY_URL", phone_env.proxy.url)
    phone_env.pair()
    return phone_env


def _send_command(env, text, *extra):
    r = env.phone("command", "--text", text, *extra)
    assert r.returncode == 0, r.stdout + r.stderr
    return int(re.search(r"seq=(\d+)", r.stdout).group(1))


def _reply(env):
    r = env.phone("wait", "--timeout", "20")
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


# 1
def test_command_runs_once_and_replies_with_same_ack(mac):
    seq = _send_command(mac, "volume 30")
    calls = []
    res = phone_link.drain(runner=lambda t: calls.append(t) or (True, "Volume set to 30."))
    assert calls == ["volume 30"]
    assert res["commands"] == 1
    out = _reply(mac)
    assert "type=reply" in out and f"ack={seq} " in out
    assert "ok=True" in out and "Volume set to 30." in out
    # a second drain must not run it again, nor send another reply
    sends_before = len(mac.proxy.sends)
    phone_link.drain(runner=lambda t: calls.append(t) or (True, "again"))
    assert calls == ["volume 30"]
    assert len(mac.proxy.sends) == sends_before


# 4
@pytest.mark.parametrize("how", ["crash", "timeout", "failed"])
def test_runner_failure_still_replies_ok_false(mac, how):
    seq = _send_command(mac, "do a thing")

    def runner(t):
        if how == "crash":
            raise RuntimeError("boom")
        if how == "timeout":
            raise subprocess.TimeoutExpired("agentic", 90)
        return False, "Timed out after 90 s."

    phone_link.drain(runner=runner)
    out = _reply(mac)
    assert f"ack={seq} " in out and "ok=False" in out


def test_run_command_timeout_and_env(monkeypatch):
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"], seen["env"] = argv, kw["env"]
        raise subprocess.TimeoutExpired(argv, kw["timeout"])

    monkeypatch.setattr(phone_link.subprocess, "run", fake_run)
    ok, line = phone_link.run_command("volume 30")
    assert ok is False and "Timed out" in line
    assert seen["env"]["HANDS_SOURCE"] == "phone"
    assert seen["argv"][-1] == "volume 30"


# 5
def test_expired_command_does_not_run(mac):
    _send_command(mac, "volume 99", "--expires", "2")
    time.sleep(3.5)
    calls = []
    sends_before = len(mac.proxy.sends)
    res = phone_link.drain(runner=lambda t: calls.append(t) or (True, "x"))
    assert calls == []
    assert res["commands"] == 0
    assert len(mac.proxy.sends) == sends_before  # no reply sent either


# extra: the size rule is enforced on the Mac too
def test_oversize_command_not_run(mac):
    _send_command(mac, "x" * 501)
    calls = []
    phone_link.drain(runner=lambda t: calls.append(t) or (True, "x"))
    assert calls == []
    assert "ok=False" in _reply(mac)
