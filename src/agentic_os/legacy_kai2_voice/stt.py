"""stt.py — MLX Whisper speech-to-text, ported from ~/Kai 2.0's stt.py.

See legacy_kai2_voice/__init__.py for status/scope. Adaptations from the
Kai 2.0 original:
  - config.toml + tomli replaced with an env-var-overridable module constant.
  - Kai 2.0's shared.py (GPU_LOCK / EXECUTOR bound to main.py's event loop)
    replaced with a self-contained module-level asyncio.Lock + ThreadPoolExecutor
    — this module no longer depends on an external "shared" singleton module
    that doesn't exist in agentic-os.
  - Inference logic itself (transcribe/warm_up) is otherwise unchanged.

Requires the `voice-legacy` extra (mlx, mlx-whisper, numpy) — not part of
agentic-os's default install.
"""
from __future__ import annotations

import asyncio
import functools
import os
from concurrent.futures import ThreadPoolExecutor

import mlx.core as mx
import mlx_whisper
import numpy as np

MODEL_ID: str = os.environ.get("LEGACY_KAI2_VOICE_STT_MODEL", "mlx-community/whisper-tiny")

_EXECUTOR = ThreadPoolExecutor(max_workers=3)
_GPU_LOCK: asyncio.Lock | None = None


def _gpu_lock() -> asyncio.Lock:
    """Lazily bind the lock to whichever event loop is running now.

    Mirrors Kai 2.0's init_shared() intent (bind after an event loop
    exists) without requiring an explicit init call from an external
    caller — there's no agentic-os equivalent of Kai 2.0's main.py to
    call it for us.
    """
    global _GPU_LOCK
    if _GPU_LOCK is None:
        _GPU_LOCK = asyncio.Lock()
    return _GPU_LOCK


def _transcribe_sync(audio: np.ndarray) -> str:
    """Blocking Whisper transcription.

    Called inside a ThreadPoolExecutor worker — never on the event-loop
    thread. Explicitly calls mx.eval() afterward to flush any lazy MLX
    arrays and release unified memory promptly.
    """
    result = mlx_whisper.transcribe(
        audio,
        path_or_hf_repo=MODEL_ID,
        language="en",
        fp16=True,
        condition_on_previous_text=False,
    )
    mx.eval(mx.zeros(1))
    return str(result.get("text", "")).strip()


async def transcribe(audio: np.ndarray) -> str:
    """Transcribe a 16 kHz mono float32 NumPy array to text.

    Acquires the module GPU lock, then dispatches the blocking MLX call to
    the shared ThreadPoolExecutor so the event loop stays responsive.
    """
    if audio is None or audio.size == 0:
        return ""

    loop = asyncio.get_running_loop()
    async with _gpu_lock():
        print("[LEGACY_KAI2_VOICE][STT] GPU lock acquired — running Whisper inference…")
        text = await loop.run_in_executor(_EXECUTOR, functools.partial(_transcribe_sync, audio))
        print(f"[LEGACY_KAI2_VOICE][STT] GPU lock released — transcript: {text!r}")

    return text


async def warm_up() -> None:
    """Run a throwaway inference on silence to force-load Whisper weights."""
    print("[LEGACY_KAI2_VOICE][STT] Warming up Whisper model…")
    silence = np.zeros(16000, dtype=np.float32)
    _ = await transcribe(silence)
    print("[LEGACY_KAI2_VOICE][STT] Whisper warm-up complete.")
