"""Tests for legacy_kai2_voice/tts.py.

Skips cleanly when the `voice-legacy` extra (numpy, sounddevice) isn't
installed — it never is by default. kokoro itself is lazily imported inside
_get_pipeline, so it's never required just to exercise the wrapper logic
below (all tests here stub out _synthesize_sync / playback directly).
"""
import asyncio

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("sounddevice")

from agentic_os.legacy_kai2_voice import tts  # noqa: E402


def test_speak_empty_text_is_a_noop(monkeypatch):
    calls = []
    monkeypatch.setattr(tts, "_synthesize_sync", lambda text: calls.append(text) or [])
    asyncio.run(tts.speak(""))
    assert calls == []


def test_speak_synthesizes_and_plays_each_chunk(monkeypatch):
    chunks = [np.array([1.0], dtype=np.float32), np.array([2.0], dtype=np.float32)]
    monkeypatch.setattr(tts, "_synthesize_sync", lambda text: chunks)
    played = []
    monkeypatch.setattr(tts, "_play_chunk_blocking", lambda chunk: played.append(chunk))
    monkeypatch.setattr(tts.sd, "stop", lambda: None)

    asyncio.run(tts.speak("hello"))
    assert len(played) == 2


def test_speak_barge_in_before_synthesis_aborts(monkeypatch):
    tts._stop_playback.set()
    calls = []
    monkeypatch.setattr(tts, "_synthesize_sync", lambda text: calls.append(text) or [])
    asyncio.run(tts.speak("hello"))
    assert calls == []
    tts._stop_playback.clear()


def test_speak_barge_in_during_playback_stops_early(monkeypatch):
    chunks = [np.array([1.0], dtype=np.float32), np.array([2.0], dtype=np.float32)]
    monkeypatch.setattr(tts, "_synthesize_sync", lambda text: chunks)
    played = []

    def _fake_play(chunk):
        played.append(chunk)
        tts._stop_playback.set()  # simulate barge-in after first chunk

    monkeypatch.setattr(tts, "_play_chunk_blocking", _fake_play)
    monkeypatch.setattr(tts.sd, "stop", lambda: None)

    asyncio.run(tts.speak("hello"))
    assert len(played) == 1
    tts._stop_playback.clear()


def test_cancel_playback_sets_stop_flag_and_stops_sounddevice(monkeypatch):
    stopped = []
    monkeypatch.setattr(tts.sd, "stop", lambda: stopped.append(True))
    tts.cancel_playback()
    assert tts._stop_playback.is_set()
    assert stopped == [True]
    tts._stop_playback.clear()


def test_stop_audio_sets_stop_flag_and_stops_sounddevice(monkeypatch):
    stopped = []
    monkeypatch.setattr(tts.sd, "stop", lambda: stopped.append(True))
    tts.stop_audio()
    assert tts._stop_playback.is_set()
    assert stopped == [True]
    tts._stop_playback.clear()


def test_gpu_lock_is_reused_across_calls():
    lock1 = tts._gpu_lock()
    lock2 = tts._gpu_lock()
    assert lock1 is lock2


def test_warmup_calls_synthesize_sync_with_placeholder_text(monkeypatch):
    calls = []
    monkeypatch.setattr(tts, "_synthesize_sync", lambda text: calls.append(text) or [])
    asyncio.run(tts.warmup())
    assert calls == ["warmup"]
