"""tts.py — Kokoro text-to-speech, ported from ~/Kai 2.0's tts.py.

See legacy_kai2_voice/__init__.py for status/scope. Adaptations from the
Kai 2.0 original:
  - config.toml + tomli replaced with env-var-overridable module constants.
  - Kai 2.0's shared.py (GPU_LOCK / EXECUTOR / _stop_playback) replaced with
    self-contained module-level equivalents — no external "shared" module.
  - Synthesis/playback logic itself is otherwise unchanged.

Requires the `voice-legacy` extra (kokoro, sounddevice, numpy) — not part of
agentic-os's default install.
"""
from __future__ import annotations

import asyncio
import functools
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import sounddevice as sd

TTS_VOICE: str = os.environ.get("LEGACY_KAI2_VOICE_TTS_VOICE", "af_heart")
TTS_SPEED: float = float(os.environ.get("LEGACY_KAI2_VOICE_TTS_SPEED", "1.0"))
OUTPUT_SR: int = int(os.environ.get("LEGACY_KAI2_VOICE_OUTPUT_SR", "24000"))

_EXECUTOR = ThreadPoolExecutor(max_workers=3)
_GPU_LOCK: asyncio.Lock | None = None
_stop_playback = threading.Event()

_pipeline = None


def _gpu_lock() -> asyncio.Lock:
    global _GPU_LOCK
    if _GPU_LOCK is None:
        _GPU_LOCK = asyncio.Lock()
    return _GPU_LOCK


def _get_pipeline():
    """Lazy-init the Kokoro pipeline on first call.

    kokoro is imported here (not at module load time) to avoid paying the
    PyTorch import tax just from importing this module, and to ensure the
    pipeline is constructed on a thread that can safely talk to MPS.
    """
    global _pipeline
    if _pipeline is None:
        from kokoro import KPipeline

        _pipeline = KPipeline(lang_code="a", device="mps")
        print("[LEGACY_KAI2_VOICE][TTS] Kokoro pipeline initialized (device=mps).")
    return _pipeline


def _synthesize_sync(text: str) -> list[np.ndarray]:
    """Generate audio chunks from text.

    Returns a list of float32 NumPy arrays (one per Kokoro segment). Runs
    inside a ThreadPoolExecutor worker — never on the event-loop thread.
    """
    pipeline = _get_pipeline()
    chunks: list[np.ndarray] = []
    for result in pipeline(text, voice=TTS_VOICE, speed=TTS_SPEED):
        if result.audio is not None:
            chunks.append(result.audio.detach().cpu().numpy().astype(np.float32))
    return chunks


async def speak(text: str) -> None:
    """Synthesize *text* to speech and play it through the default output device.

    - The GPU lock is held only during the synthesis phase, NOT during
      playback, so STT can reclaim the GPU while audio streams out.
    - Between chunk playbacks, _stop_playback is checked so barge-in
      interrupts take effect within one chunk boundary.
    """
    if not text:
        return

    _stop_playback.clear()
    loop = asyncio.get_running_loop()

    async with _gpu_lock():
        if _stop_playback.is_set():
            print("[LEGACY_KAI2_VOICE][TTS] Barge-in detected before synthesis — aborting.")
            return
        print("[LEGACY_KAI2_VOICE][TTS] GPU lock acquired — synthesizing…")
        chunks = await loop.run_in_executor(_EXECUTOR, functools.partial(_synthesize_sync, text))
        print(f"[LEGACY_KAI2_VOICE][TTS] Synthesis complete — {len(chunks)} chunk(s).")

    for i, chunk in enumerate(chunks):
        if _stop_playback.is_set():
            print(f"[LEGACY_KAI2_VOICE][TTS] Barge-in during playback (chunk {i}) — stopping.")
            break
        try:
            await loop.run_in_executor(_EXECUTOR, functools.partial(_play_chunk_blocking, chunk))
        except sd.PortAudioError as exc:
            print(f"[LEGACY_KAI2_VOICE][TTS] Playback error: {exc}")
            break

    sd.stop()
    _stop_playback.clear()
    print("[LEGACY_KAI2_VOICE][TTS] Playback finished.")


def _play_chunk_blocking(chunk: np.ndarray) -> None:
    """Blocking helper that plays one audio chunk and waits for completion.

    Must only be called inside the executor.
    """
    if _stop_playback.is_set():
        return
    sd.play(chunk, samplerate=OUTPUT_SR)
    sd.wait()


def cancel_playback() -> None:
    """Immediately signal all playback loops to stop and flush sounddevice."""
    _stop_playback.set()
    try:
        sd.stop()
    except Exception:
        pass
    print("[LEGACY_KAI2_VOICE][TTS] Playback cancelled via barge-in.")


def stop_audio() -> None:
    """Instantly flush the hardware buffer and stop playback."""
    _stop_playback.set()
    try:
        sd.stop()
    except Exception:
        pass
    print("[LEGACY_KAI2_VOICE][TTS] Hardware buffer flushed via stop_audio.")


async def warmup() -> None:
    """Force-compile Kokoro's Metal/MPS shaders with a throwaway string."""
    loop = asyncio.get_running_loop()
    async with _gpu_lock():
        print("[LEGACY_KAI2_VOICE][TTS] Compiling Kokoro pipeline (warmup)…")
        await loop.run_in_executor(_EXECUTOR, functools.partial(_synthesize_sync, "warmup"))
    print("[LEGACY_KAI2_VOICE][TTS] Kokoro warm-up complete.")
