import json
import re

import pytest

from agentic_os import ntfy


@pytest.fixture(autouse=True)
def _state(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))


_REAL_SIGN = ntfy.sign_body


@pytest.fixture(autouse=True)
def _plain_body(monkeypatch):
    """Older tests check the alert text, so they post it unsigned. The signing tests below restore the real signer."""
    monkeypatch.setattr(ntfy, "sign_body", lambda text, now=None: text)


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
    clock = [1000.0]
    monkeypatch.setattr(ntfy.time, "time", lambda: clock[0])
    assert ntfy.alert_ask()
    clock[0] += 31
    assert ntfy.alert_done()
    clock[0] += 31
    assert ntfy.alert_failed()
    assert [kw["content"] for _, kw in posts] == [
        b"A session needs your answer", b"Your job finished", b"A job failed"]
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


def _clock(monkeypatch, start=1_700_000_000.0):
    clock = [start]
    monkeypatch.setattr(ntfy.time, "time", lambda: clock[0])
    return clock


def test_min_gap_30s_between_alerts(monkeypatch, posts):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    clock = _clock(monkeypatch)
    assert ntfy.alert(ntfy.DONE_TEXT, force=True) is True
    clock[0] += 29
    assert ntfy.alert(ntfy.DONE_TEXT, force=True) is False
    clock[0] += 2
    assert ntfy.alert(ntfy.DONE_TEXT, force=True) is True
    assert len(posts) == 2


def test_at_most_six_per_hour_then_frees_up(monkeypatch, posts):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    clock = _clock(monkeypatch)
    for _ in range(6):
        assert ntfy.alert(ntfy.DONE_TEXT, force=True) is True
        clock[0] += 60
    assert ntfy.alert(ntfy.DONE_TEXT, force=True) is False  # 7th inside the hour
    clock[0] += 3600
    assert ntfy.alert(ntfy.DONE_TEXT, force=True) is True
    assert len(posts) == 7


def test_state_file_is_private(monkeypatch, posts):
    import os
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    assert ntfy.alert(ntfy.DONE_TEXT, force=True)
    assert os.stat(ntfy._state_path()).st_mode & 0o777 == 0o600


def test_failed_post_does_not_count_against_the_limit(monkeypatch):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    monkeypatch.setattr(ntfy.httpx, "post", lambda *a, **k: 1 / 0)
    assert ntfy.alert(ntfy.DONE_TEXT, force=True) is False
    assert ntfy.rate_ok()


def test_ask_repeat_once_per_project_per_6h(monkeypatch, posts):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    clock = _clock(monkeypatch)
    monkeypatch.setattr(ntfy, "idle_seconds", lambda: 9999.0)
    assert ntfy.alert_ask(["a"], repeat=False) is True      # a new ask always goes
    clock[0] += 3600
    assert ntfy.alert_ask(["a"], repeat=True) is False      # repeat inside 6 h: dropped
    assert ntfy.alert_ask(["a", "b"], repeat=True) is True  # b was never alerted
    clock[0] += 3600
    assert ntfy.alert_ask(["a"], repeat=True) is False
    clock[0] += 6 * 3600
    assert ntfy.alert_ask(["a"], repeat=True) is True
    assert ntfy.alert_ask([], repeat=True) is False


def test_unknown_text_still_refused_and_fail_text_known(monkeypatch, posts):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    assert ntfy.alert("A job failed: secret-project", force=True) is False
    assert ntfy.FAIL_TEXT == "A job failed"


# ---- signing (I3) ----

@pytest.fixture
def paired(tmp_path, monkeypatch):
    from agentic_os import phone_link
    monkeypatch.setenv("AGENTIC_PHONE_DIR", str(tmp_path / "phone"))
    monkeypatch.setattr(ntfy, "sign_body", _REAL_SIGN)
    phone_link._save_pair({"state": "paired", "pair_id": "p1"})
    return phone_link


def _check(phone_link, body):
    from nacl.signing import VerifyKey
    d = json.loads(body)
    vk = VerifyKey(phone_link._unb64(phone_link.public_keys()[0]))
    vk.verify(f"kai-alert-v1|{d['t']}|{d['ts']}".encode(), phone_link._unb64(d["sig"]))
    return d


def test_alert_body_is_signed_with_the_pair_key(paired, monkeypatch, posts):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    assert ntfy.alert(ntfy.DONE_TEXT, force=True)
    d = _check(paired, posts[0][1]["content"])
    assert d["t"] == ntfy.DONE_TEXT and d["v"] == 1


def test_tampered_text_or_time_fails_verification(paired):
    from nacl.exceptions import BadSignatureError
    body = ntfy.sign_body(ntfy.DONE_TEXT, now=1000)
    d = json.loads(body)
    for bad in ({**d, "t": ntfy.FAIL_TEXT}, {**d, "ts": 1001}):
        with pytest.raises(BadSignatureError):
            _check(paired, json.dumps(bad))


def test_unpaired_mac_sends_nothing(tmp_path, monkeypatch, posts):
    monkeypatch.setenv("AGENTIC_PHONE_DIR", str(tmp_path / "empty"))
    monkeypatch.setattr(ntfy, "sign_body", _REAL_SIGN)
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    assert ntfy.sign_body(ntfy.DONE_TEXT) is None
    assert ntfy.alert(ntfy.DONE_TEXT, force=True) is False
    assert posts == []


def test_rate_limit_still_applies_to_signed_alerts(paired, monkeypatch, posts):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    clock = [1000.0]
    monkeypatch.setattr(ntfy.time, "time", lambda: clock[0])
    assert ntfy.alert(ntfy.DONE_TEXT, force=True)
    clock[0] += 5
    assert ntfy.alert(ntfy.DONE_TEXT, force=True) is False


# ---- Kai call ring text (call block B3) ----

def test_call_text_is_known_and_fixed():
    assert ntfy.CALL_TEXT == "Kai is calling"
    assert ntfy.CALL_TEXT in ntfy.KNOWN_TEXTS


def test_alert_call_sends_signed_ring_text_even_when_mac_in_use(paired, monkeypatch, posts):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    monkeypatch.setattr(ntfy, "idle_seconds", lambda: 0.0)  # Mac in use: call.py decides that, not ntfy
    assert ntfy.alert_call() is True
    d = _check(paired, posts[0][1]["content"])
    assert d["t"] == ntfy.CALL_TEXT


def test_alert_call_obeys_rate_limit(monkeypatch, posts):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    clock = [1000.0]
    monkeypatch.setattr(ntfy.time, "time", lambda: clock[0])
    assert ntfy.alert_call() is True
    clock[0] += 5
    assert ntfy.alert_call() is False  # inside MIN_GAP_S


def test_alert_call_noop_without_topic(monkeypatch, posts):
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    assert ntfy.alert_call() is False
    assert posts == []
