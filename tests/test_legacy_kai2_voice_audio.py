"""Tests for legacy_kai2_voice/audio.py.

Skips cleanly (not a failure) when the `voice-legacy` extra isn't installed
— it never is by default, per the RAM/heavy-deps discipline documented in
CLAUDE.md and legacy_kai2_voice/__init__.py.
"""
import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("sounddevice")
pytest.importorskip("scipy")

from agentic_os.legacy_kai2_voice import audio  # noqa: E402


def test_downsample_is_identity_when_rates_match():
    signal = np.array([0.1, 0.2, 0.3], dtype=np.float32)
    result = audio._downsample(signal, 16000, 16000)
    assert np.allclose(result, signal)
    assert result.dtype == np.float32


def test_downsample_halves_length_for_2x_ratio():
    signal = np.zeros(1000, dtype=np.float32)
    result = audio._downsample(signal, 32000, 16000)
    assert len(result) == 500


def test_audio_buffer_drain_returns_none_when_empty():
    buf = audio.AudioBuffer()
    assert buf.drain() is None


def test_audio_buffer_append_then_drain_concatenates_and_clears():
    buf = audio.AudioBuffer()
    buf.append(np.array([1.0, 2.0], dtype=np.float32))
    buf.append(np.array([3.0], dtype=np.float32))
    result = buf.drain()
    assert np.allclose(result, [1.0, 2.0, 3.0])
    assert buf.drain() is None  # drained buffer is empty again


def test_audio_buffer_clear_discards_pending_chunks():
    buf = audio.AudioBuffer()
    buf.append(np.array([1.0], dtype=np.float32))
    buf.clear()
    assert buf.drain() is None


def test_stop_recording_returns_none_when_buffer_empty(monkeypatch):
    monkeypatch.setattr(audio, "_stream", None)
    audio._buffer.clear()
    assert audio.stop_recording() is None


def test_stop_recording_rejects_audio_below_vad_threshold(monkeypatch):
    monkeypatch.setattr(audio, "_stream", None)
    monkeypatch.setattr(audio, "INPUT_SR", 16000)
    monkeypatch.setattr(audio, "TARGET_SR", 16000)
    monkeypatch.setattr(audio, "VAD_THRESHOLD", 0.5)
    audio._buffer.clear()
    audio._buffer.append(np.zeros(1600, dtype=np.float32))  # silence
    assert audio.stop_recording() is None


def test_stop_recording_returns_audio_above_vad_threshold(monkeypatch):
    monkeypatch.setattr(audio, "_stream", None)
    monkeypatch.setattr(audio, "INPUT_SR", 16000)
    monkeypatch.setattr(audio, "TARGET_SR", 16000)
    monkeypatch.setattr(audio, "VAD_THRESHOLD", 0.01)
    audio._buffer.clear()
    audio._buffer.append(np.ones(1600, dtype=np.float32) * 0.5)
    result = audio.stop_recording()
    assert result is not None
    assert len(result) == 1600


def test_flush_stream_clears_buffer_and_stream(monkeypatch):
    monkeypatch.setattr(audio, "_stream", None)
    audio._buffer.append(np.array([1.0], dtype=np.float32))
    audio.flush_stream()
    assert audio._buffer.drain() is None
