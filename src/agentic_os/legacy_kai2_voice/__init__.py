"""Voice capability modules ported from ~/Kai 2.0 (audio.py, stt.py, tts.py).

STATUS — read before touching this package:

This is a faithful port of Kai 2.0's mic-capture / MLX-Whisper STT / Kokoro
TTS pipeline, done per the 2026-07-12 kai-active-design spec's §1.5 ("Hands":
port Spotify/audio/iTerm from Kai 2.0 into actions.py, archive Kai 2.0). It is
NOT wired into agentd's chat/panel loop — importing this package has zero
effect on the running daemon, and nothing in the rest of agentic-os imports
it. All three heavy dependencies (mlx, mlx-whisper, kokoro) are declared only
under the optional `voice-legacy` extra in pyproject.toml, so a normal
`uv sync` never installs them and idle RAM is unaffected.

CONFLICT WITH A NEWER, UNAPPROVED DRAFT — flag this before building on it:
`docs/superpowers/specs/2026-08-19-kai-voice-design.md` (status: draft,
awaiting user review as of the date it was written) proposes a *different*
architecture for real voice interaction: a self-terminating helper
subprocess (`faster-whisper` + `kokoro-onnx`, ported from
`~/opencode-projects/Interviewer`, NOT from Kai 2.0) that loads models
out-of-process specifically because in-process loading — which is exactly
what this package's stt.py/tts.py do (mlx_whisper + torch-backed Kokoro
loaded directly into the calling process) — is called out there as
"disqualified, not merely disfavored" for RAM reasons on this project's
hard ≤200MB-idle / no-local-LLM constraint.

In short: this package preserves Kai 2.0's original hands faithfully (per
explicit instruction), but if/when voice actually gets built, the 2026-08-19
draft's helper-process design is the one under active consideration, using
different libraries entirely. Don't extend this package into "real" voice
wiring without checking whether that draft got approved first — ask.
"""
from __future__ import annotations
