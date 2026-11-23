import re

import pytest

from agentic_os import ntfy


@pytest.fixture
def posts(monkeypatch):
    sent = []

    class R:
        def raise_for_status(self): pass

    monkeypatch.setattr(ntfy.httpx, "post", lambda url, **kw: sent.append((url, kw)) or R())
    return sent


def test_noop_without_topic(monkeypatch, posts):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    monkeypatch.setattr(ntfy, "idle_seconds", lambda: 9999.0)
    assert ntfy.alert_ask() is False
    assert posts == []


def test_sends_fixed_text_when_idle(monkeypatch, posts):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    monkeypatch.setattr(ntfy, "idle_seconds", lambda: 181.0)
    assert ntfy.alert_ask() and ntfy.alert_done()
    assert [kw["content"] for _, kw in posts] == [b"A session needs your answer", b"Your job finished"]
    assert posts[0][0].endswith("/abc")


@pytest.mark.parametrize("idle", [0.0, 179.0, None])
def test_skips_when_not_idle_or_unknown(monkeypatch, posts, idle):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    monkeypatch.setattr(ntfy, "idle_seconds", lambda: idle)
    assert ntfy.alert_done() is False
    assert posts == []


def test_force_ignores_idle(monkeypatch, posts):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    monkeypatch.setattr(ntfy, "idle_seconds", lambda: 0.0)
    assert ntfy.alert(ntfy.DONE_TEXT, force=True) is True


def test_other_text_refused(monkeypatch, posts):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    assert ntfy.alert("project secret name", force=True) is False
    assert posts == []


def test_failed_post_logs_without_topic(monkeypatch, capsys):
    monkeypatch.setenv("NTFY_TOPIC", "SECRETTOPIC")

    def boom(url, **kw):
        raise RuntimeError(f"failed for {url}")

    monkeypatch.setattr(ntfy.httpx, "post", boom)
    assert ntfy.alert(ntfy.ASK_TEXT, force=True) is False
    out = capsys.readouterr().out
    assert "SECRETTOPIC" not in out and out.count("\n") == 1


def test_setup_creates_once(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text("A=1")
    t = ntfy.setup(env)
    assert re.fullmatch(r"[A-Za-z0-9]{32}", t)
    assert env.read_text() == f"A=1\nNTFY_TOPIC={t}\n"
    assert ntfy.setup(env) is None
    assert env.read_text().count("NTFY_TOPIC") == 1


def test_idle_seconds_parses_ioreg(monkeypatch):
    class P: stdout = '| |   "HIDIdleTime" = 179460916\n'
    monkeypatch.setattr(ntfy.subprocess, "run", lambda *a, **k: P())
    assert round(ntfy.idle_seconds(), 2) == 0.18


def test_cli_setup_never_prints_topic(tmp_path, monkeypatch, capsys):
    env = tmp_path / ".env"
    monkeypatch.setattr("agentic_os.config.load_env", lambda *a: None)
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    real = ntfy.setup
    monkeypatch.setattr(ntfy, "setup", lambda: real(env))
    assert ntfy.run("setup") == 0
    topic = env.read_text().split("NTFY_TOPIC=")[1].strip()
    out = capsys.readouterr().out
    assert topic not in out and "phone" in out
