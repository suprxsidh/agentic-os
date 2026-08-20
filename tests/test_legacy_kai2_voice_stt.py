"""Tests for legacy_kai2_voice/stt.py.

Skips cleanly when the `voice-legacy` extra (mlx, mlx-whisper, numpy) isn't
installed — it never is by default.
"""
import asyncio

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("mlx")
pytest.importorskip("mlx_whisper")

from agentic_os.legacy_kai2_voice import stt  # noqa: E402


def test_transcribe_empty_audio_returns_empty_string_without_inference(monkeypatch):
    called = []
    monkeypatch.setattr(stt, "_transcribe_sync", lambda audio: called.append(audio) or "should not run")
    result = asyncio.run(stt.transcribe(np.array([], dtype=np.float32)))
    assert result == ""
    assert called == []


def test_transcribe_none_audio_returns_empty_string():
    result = asyncio.run(stt.transcribe(None))
    assert result == ""


def test_transcribe_dispatches_to_transcribe_sync_and_returns_its_text(monkeypatch):
    monkeypatch.setattr(stt, "_transcribe_sync", lambda audio: "hello world")
    audio_arr = np.ones(1600, dtype=np.float32)
    result = asyncio.run(stt.transcribe(audio_arr))
    assert result == "hello world"


def test_gpu_lock_is_reused_across_calls():
    lock1 = stt._gpu_lock()
    lock2 = stt._gpu_lock()
    assert lock1 is lock2


def test_warm_up_transcribes_silence(monkeypatch):
    seen = []
    monkeypatch.setattr(stt, "_transcribe_sync", lambda audio: seen.append(audio) or "")
    asyncio.run(stt.warm_up())
    assert len(seen) == 1
    assert seen[0].shape == (16000,)
