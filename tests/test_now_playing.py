import json
import time

import pytest

from agentic_os import hands, now_playing, phone_link


@pytest.fixture
def on(monkeypatch):
    monkeypatch.delenv("NOW_PLAYING", raising=False)
    monkeypatch.setattr(now_playing, "_thread", None)


def _write(age, **kw):
    row = {"ts": time.time() - age, "sonora": "playing", "browser": "none", "other_audio": False, **kw}
    now_playing._path().write_text(json.dumps(row))


def test_fresh_reading_is_returned_without_ts():
    _write(2)
    assert now_playing.latest() == {"sonora": "playing", "browser": "none", "other_audio": False}


def test_old_reading_is_unknown():
    _write(11)
    assert now_playing.latest() is None
    assert now_playing.for_prompt() == "unknown"


def test_missing_or_broken_file_is_unknown():
    assert now_playing.for_prompt() == "unknown"
    now_playing._path().write_text("{nope")
    assert now_playing.for_prompt() == "unknown"


def test_refresh_writes_file_in_background(on, monkeypatch):
    monkeypatch.setattr(now_playing, "READER", lambda: {"sonora": "paused", "browser": "playing", "other_audio": True})
    assert now_playing.refresh_async() is True
    now_playing._thread.join(2)
    assert now_playing.latest()["browser"] == "playing"


def test_second_start_while_running_is_skipped(on, monkeypatch):
    import threading
    gate = threading.Event()
    monkeypatch.setattr(now_playing, "READER", lambda: (gate.wait(2), {"sonora": "paused"})[1])
    assert now_playing.refresh_async() is True
    assert now_playing.refresh_async() is False
    gate.set()
    now_playing._thread.join(2)


def test_for_prompt_never_waits_for_running_read(on, monkeypatch):
    """M4: a read in flight must not delay the command; the answer is "unknown" at once."""
    import threading
    gate = threading.Event()
    monkeypatch.setattr(now_playing, "READER", lambda: (gate.wait(3), {"sonora": "playing"})[1])
    now_playing.refresh_async()
    t0 = time.monotonic()
    assert now_playing.for_prompt() == "unknown"
    assert time.monotonic() - t0 < 0.3
    gate.set()
    now_playing._thread.join(2)
    assert now_playing.for_prompt()["sonora"] == "playing"  # the NEXT command sees it


def test_phone_command_does_not_start_a_read(on, monkeypatch):
    calls = []
    monkeypatch.setattr(now_playing, "refresh_async", lambda: calls.append(1) or True)
    monkeypatch.setattr(hands, "_run_once", lambda text, uid: 0)
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    hands.run("pause")
    assert calls == []


def test_reader_failure_means_unknown(on, monkeypatch):
    def boom():
        raise RuntimeError("x")
    monkeypatch.setattr(now_playing, "READER", boom)
    now_playing.refresh_async()
    now_playing._thread.join(2)
    assert now_playing.for_prompt() == "unknown"


def test_read_now_combines_sources(monkeypatch):
    from agentic_os import hands_media, hands_tools
    monkeypatch.setattr(hands_tools, "sonora_playing", lambda: False)
    monkeypatch.setattr(hands_media, "browser_tabs", lambda run: [(1, 1, "playing")])
    monkeypatch.setattr(hands_media, "audio_playing", lambda run: False)
    assert now_playing.read_now() == {"sonora": "paused", "browser": "playing", "other_audio": False}


def test_read_now_unreadable_is_unknown(monkeypatch):
    from agentic_os import hands_media, hands_tools
    monkeypatch.setattr(hands_tools, "sonora_playing", lambda: None)
    monkeypatch.setattr(hands_media, "browser_tabs", lambda run: None)
    monkeypatch.setattr(hands_media, "audio_playing", lambda run: False)
    assert now_playing.read_now()["sonora"] == "unknown" and now_playing.read_now()["browser"] == "unknown"


def test_context_holds_now_playing():
    _write(1, browser="playing")
    assert hands.build_context()["now_playing"]["browser"] == "playing"
    _write(30)
    assert hands.build_context()["now_playing"] == "unknown"


def test_listening_ping_starts_one_read(monkeypatch):
    calls, warms = [], []
    monkeypatch.setattr(now_playing, "refresh_async", lambda: calls.append(1) or True)
    monkeypatch.setattr(hands, "prewarm_async", lambda: warms.append(1) or True)
    monkeypatch.setattr(phone_link, "_paired", lambda: {"last_seen_seq": 0, "pair_id": "p"})
    monkeypatch.setattr(phone_link, "_save_pair", lambda p: None)
    monkeypatch.setattr(phone_link, "_poll", lambda pair, last, wait: [{"seq": 1, "expires": time.time() + 30}])
    monkeypatch.setattr(phone_link, "verify_envelope", lambda pair, env: True)
    monkeypatch.setattr(phone_link, "open_envelope", lambda pair, env: {"type": "listening"})
    monkeypatch.setattr(phone_link, "_ack", lambda pair, upto: None)
    monkeypatch.setattr(phone_link, "retry_pending_revoke", lambda: False)
    monkeypatch.setattr(phone_link, "log_event", lambda *a, **k: None)
    sent = []
    monkeypatch.setattr(phone_link, "send", lambda m, ttl=0: sent.append(m) or 1)
    r = phone_link._drain_locked(0)
    assert calls == [1] and warms == [1] and sent == [] and r["received"] == 1


def test_run_starts_read_when_none_fresh(on, monkeypatch):
    calls = []
    monkeypatch.setattr(now_playing, "refresh_async", lambda: calls.append(1) or True)
    monkeypatch.setattr(hands, "_run_once", lambda text, uid: 0)
    hands.run("pause")
    _write(1)
    hands.run("pause")
    assert calls == [1]  # the second run found a fresh file
