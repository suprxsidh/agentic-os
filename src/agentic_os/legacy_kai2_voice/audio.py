"""audio.py — mic capture + resampling, ported from ~/Kai 2.0's audio.py.

See legacy_kai2_voice/__init__.py for status/scope. Adaptations from the
Kai 2.0 original:
  - config.toml + tomli replaced with env-var-overridable module constants
    (agentic-os's own convention is .env, not TOML — see config.py).
  - Otherwise the capture/resample/VAD logic is unchanged.

Requires the `voice-legacy` extra (numpy, scipy, sounddevice) — not part of
agentic-os's default install.
"""
from __future__ import annotations

import os
import threading
from math import gcd

import numpy as np
import sounddevice as sd
from scipy.signal import resample_poly

INPUT_SR: int = int(os.environ.get("LEGACY_KAI2_VOICE_INPUT_SR", "48000"))
TARGET_SR: int = int(os.environ.get("LEGACY_KAI2_VOICE_TARGET_SR", "16000"))
CHANNELS: int = int(os.environ.get("LEGACY_KAI2_VOICE_CHANNELS", "1"))
VAD_THRESHOLD: float = float(os.environ.get("LEGACY_KAI2_VOICE_VAD_THRESHOLD", "0.008"))


class AudioBuffer:
    """Thread-safe accumulator for raw microphone frames.

    sounddevice invokes its callback on a PortAudio background thread, so
    every mutation is guarded by a threading.Lock.
    """

    def __init__(self) -> None:
        self._chunks: list[np.ndarray] = []
        self._lock = threading.Lock()

    def append(self, chunk: np.ndarray) -> None:
        with self._lock:
            self._chunks.append(chunk.copy())

    def drain(self) -> np.ndarray | None:
        """Return concatenated audio and clear the buffer. None if empty."""
        with self._lock:
            if not self._chunks:
                return None
            merged = np.concatenate(self._chunks, axis=0)
            self._chunks.clear()
        return merged

    def clear(self) -> None:
        with self._lock:
            self._chunks.clear()


_buffer = AudioBuffer()
_stream: sd.InputStream | None = None


def _audio_callback(indata, frames, time_info, status) -> None:  # noqa: ARG001
    """PortAudio callback — runs on a dedicated C-level thread."""
    if status:
        print(f"[LEGACY_KAI2_VOICE][AUDIO] sounddevice status: {status}")
    _buffer.append(indata[:, 0] if indata.ndim > 1 else indata.ravel())


def start_recording() -> None:
    """Open the mic stream and begin accumulating frames."""
    global _stream
    _buffer.clear()
    _stream = sd.InputStream(
        samplerate=INPUT_SR,
        channels=CHANNELS,
        dtype="float32",
        callback=_audio_callback,
    )
    _stream.start()
    print(f"[LEGACY_KAI2_VOICE][AUDIO] Recording started @ {INPUT_SR} Hz")


def stop_recording() -> np.ndarray | None:
    """Stop the mic stream, downsample to 16 kHz mono float32, and return it.

    Returns None if the buffer was empty or the audio fails the VAD energy
    check.
    """
    global _stream
    if _stream is not None:
        _stream.stop()
        _stream.close()
        _stream = None
        print("[LEGACY_KAI2_VOICE][AUDIO] Recording stopped.")

    raw = _buffer.drain()
    if raw is None or raw.size == 0:
        print("[LEGACY_KAI2_VOICE][AUDIO] Empty buffer — nothing recorded.")
        return None

    audio_16k = _downsample(raw, INPUT_SR, TARGET_SR)

    energy = float(np.abs(audio_16k).mean())
    if energy < VAD_THRESHOLD:
        print(
            f"[LEGACY_KAI2_VOICE][AUDIO] VAD reject — energy {energy:.6f} "
            f"< threshold {VAD_THRESHOLD}"
        )
        return None

    print(
        f"[LEGACY_KAI2_VOICE][AUDIO] Captured {len(audio_16k) / TARGET_SR:.2f}s "
        f"@ {TARGET_SR} Hz (energy={energy:.6f})"
    )
    return audio_16k


def _downsample(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Polyphase rational resampling from src_sr to dst_sr.

    Uses scipy.signal.resample_poly, which applies an anti-aliasing FIR
    filter internally — no manual low-pass needed.
    """
    if src_sr == dst_sr:
        return audio.astype(np.float32)

    divisor = gcd(src_sr, dst_sr)
    up = dst_sr // divisor
    down = src_sr // divisor
    return resample_poly(audio, up, down).astype(np.float32)


def flush_stream() -> None:
    """Hard-stop any active stream and discard buffered audio."""
    global _stream
    if _stream is not None:
        try:
            _stream.abort()
            _stream.close()
        except Exception:
            pass
        _stream = None
    _buffer.clear()
    print("[LEGACY_KAI2_VOICE][AUDIO] Stream flushed.")
