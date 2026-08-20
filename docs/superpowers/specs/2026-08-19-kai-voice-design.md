# Kai voice (push-to-talk STT + spoken replies) — design

Date: 2026-08-19
Status: draft — awaiting user review before any implementation plan

## Context

Voice was parked in Phase 6 of the 2026-07-12 kai-active design ("August:
voice, dispatch v2, polish") and explicitly kept out of scope in the
2026-08-02 persona cycle. This design un-parks it. The dominant constraint,
re-stated by the user harder than any prior doc: **"can't take too much RAM
at all."** Every fork below is resolved RAM-first, ahead of latency and
ahead of implementation convenience. Baseline for reference (RAM_GATE.md):
agentd idle 88.6MB (Kai Phase 1), 117.9MB post-chat (panel v2), target band
~100–120MB idle.

Decisions already made with the user (fixed requirements, not re-litigated
here):

1. **Push-to-talk only.** No hotword, no always-listening.
2. **Two triggers:** (a) a global hold-to-record hotkey that also opens the
   panel if closed (adjacent to the existing ⌥Space toggle); (b) a
   press-and-hold mic button in the panel (mouse-down records, mouse-up
   sends — a real hold, not click-to-toggle).
3. **Symmetric output:** voice in → spoken reply out (plus text on screen);
   typed in → text only. No global "always speak" mode.
4. **Local-only, no personal-key spend** (kai-active §1.7): STT/TTS run
   on-device. No cloud speech APIs.

Prior art being ported (proven in `~/opencode-projects/Interviewer`, a
retired project): `voice/stt.py` (faster-whisper "tiny", int8, CPU,
lazy-loaded, temp-WAV transcribe) and `voice/tts.py` (kokoro-onnx,
lazy-loaded, returns `(sample_rate, float32 array)`). What ports is the
inference logic; Interviewer's Gradio plumbing does not apply here.

## The real numbers (why the architecture looks the way it does)

Model artifacts (verified against kokoro-onnx GitHub releases and the
faster-whisper/CTranslate2 ecosystem, 2026-08-19):

| Component | Disk | Resident when loaded (est., M3, CPU) |
|---|---|---|
| faster-whisper "tiny" int8 (CT2) | ~43MB | ~200–300MB process RSS (weights + CTranslate2 workspace + Python/numpy baseline) |
| kokoro-v1.0.int8.onnx | 88MB | +~120–180MB (weights + onnxruntime arena) |
| voices-v1.0.bin | 28MB | +~30MB (npz style vectors) |
| kokoro fp32 (rejected) | 310–326MB | +~400–500MB |
| kokoro fp16 (fallback if int8 voice sounds rough) | 164–169MB | +~200–250MB |

A single Python process with both int8 models loaded lands around
**300–400MB RSS peak**. That is 3–4× agentd's *entire* idle budget. Two
consequences fall straight out of this:

- **In-process is disqualified**, not merely disfavored. Beyond the raw
  number, CPython effectively never returns onnxruntime/CTranslate2 arena
  pages to the OS — even "unloading" the models in-process would leave
  agentd's RSS permanently inflated. One voice exchange would blow the RAM
  gate for the daemon's remaining lifetime.
- **An always-warm helper is also disqualified** under the re-tightened
  constraint: ~300–400MB resident 24/7 for a feature used in bursts is
  exactly "too much RAM at all," even though it lives outside agentd's RSS.

## Part 1 — Process boundary (the architectural fork)

Three approaches considered:

**A. In-process (agentd loads models directly).** Zero IPC, lowest latency.
Rejected: permanent +250–400MB on agentd RSS after first use (see above).
Not survivable under the RAM gate.

**B. Always-warm helper process (spawn on first use, keep alive).** agentd
stays clean; ~1–2s exchange latency after first use. Rejected: 300–400MB
resident steady-state on a machine with a 1.5GB app budget, for a
push-to-talk feature that is idle the vast majority of the time.

**C. Self-terminating helper (RECOMMENDED).** `agentd` spawns
`voice_helper` (same venv, `python -m agentic_os.voice.helper`) on the
first voice action, talks to it over a pipe, and the helper **exits on its
own after a configurable idle TTL (default 120s, env `VOICE_HELPER_TTL`)**
or when its stdin closes (agentd quit ⇒ pipe EOF ⇒ helper exits — no
orphans, no lifecycle bookkeeping). Steady-state cost when not talking:
**0MB**. Cost during a voice conversation: ~300–400MB, transient. The trade
is a cold start on the first exchange after a quiet spell:

- helper spawn + interpreter + lazy imports: ~1–2s
- whisper tiny int8 load: ~1–2s; kokoro int8 load: ~1–3s (on first tts op)

Mitigation that makes the cold start mostly invisible: agentd sends a
`warm` op **at keydown**, so the helper spawns and loads whisper *while
the user is still speaking*. A 3–5s utterance covers most of the STT cold
path; only the very first TTS of a session pays visible load time. Within
a conversation (exchanges <120s apart) everything is warm.

Verdict: **C.** RAM discipline wins; the cold-start cost is bounded,
overlappable, and only paid on the first exchange after idle.

## Part 2 — IPC: newline-JSON over stdin/stdout, audio as WAV files

The kai-active §1.2 files philosophy governs the *memory spine* (durable,
portable, human-readable state in ~/brain). Live push-to-talk is hot-path
signaling, not durable state — files+polling would add 100–500ms of poll
jitter per hop for zero portability benefit, and a local HTTP server or
Unix socket adds ports/paths/lifecycle for a strictly 1:1 parent-child
link. The pipe is the natural fit:

- **Control plane:** line-delimited JSON on the helper's stdin/stdout.
  - → `{"op": "warm"}` — spawn-time no-op that triggers whisper lazy-load.
  - → `{"op": "stt", "id": 3, "wav": "/path/in.wav"}`
  - ← `{"id": 3, "ok": true, "text": "move the standup to friday"}`
  - → `{"op": "tts", "id": 4, "text": "Done. Friday 10:00."}`
  - ← `{"id": 4, "ok": true, "wav": "/path/out.wav"}`
  - ← `{"id": N, "ok": false, "error": "..."}` on any per-op failure.
  Helper stderr goes to agentd's log. Unknown ops answered with an error
  line, never a crash.
- **Data plane:** audio payloads are **plain WAV files** in
  `state_dir()/voice/` (`in-<ts>.wav`, `out-<ts>.wav`), deleted after each
  exchange (best-effort; the dir is also swept at helper spawn). This is
  where the files philosophy *does* apply and is honored: when something
  mishears, the actual audio is a file a human can play back, not a blob
  inside a socket. No base64 megabytes through the pipe.

agentd-side client (`voice/client.py`): keeps the Popen handle; on write
failure or dead process, respawns once and retries the op; second failure
surfaces as a text fallback (Part 7). Request ids pair responses to
requests; a generation counter (same pattern as `_chat_gen`) drops
responses that arrive after the conversation they belonged to was closed.

## Part 3 — Audio capture (and the TCC gotcha)

**Capture lives in agentd, not the helper and not the webview.** Reasons:

- Recording must start at keydown. The helper's cold spawn (~1–2s before
  it could open a stream) would eat the first words — fatal for PTT.
- The webview cannot be the recorder: the global-hotkey path must record
  with the panel closed, and the shell is loaded via
  `loadHTMLString_baseURL_(…, None)` — a null/opaque origin where
  `getUserMedia` is unreliable at best. One native capture path serves
  both triggers; the webview mic button is just a button (Part 4).

**Mechanism: `sounddevice.RawInputStream`** (PortAudio), 16kHz mono int16,
written to WAV via the stdlib `wave` module on stop. Chosen over
AVFoundation-via-PyObjC (AVAudioEngine tap callbacks into Python are
fiddly and error-prone) and over `pyaudio` (sounddevice is the maintained,
simpler API). Crucially, `RawInputStream` yields raw bytes — **numpy is
not imported in agentd**. The int16→float32 conversion from Interviewer's
`stt.py` moves into the helper, which owns numpy anyway.

RAM cost to agentd: PortAudio dylib + sounddevice, lazily imported on the
first voice action — roughly **+8–15MB resident after first use**, ~0
before. This is the only permanent voice cost inside agentd and is
budgeted in Part 8.

**TCC risk (flagged, with mitigation and contingency):** agentd is a bare
venv Python under a LaunchAgent — no .app bundle, no Info.plist, no
`NSMicrophoneUsageDescription`. What we know: mic TCC for unbundled
executables attributes to the binary's code identity; LaunchAgents run in
the user's GUI session, so the consent prompt *can* appear (it will name
"python" or the venv binary, which is ugly but functional). What we cannot
guarantee from here: that the prompt fires reliably under launchd on
current macOS, and the grant will not survive venv rebuilds or Python
upgrades (binary identity changes ⇒ silent re-deny). Design response:

1. **Pre-flight check, never blind capture:** before the first recording,
   call `AVCaptureDevice.authorizationStatusForMediaType_` /
   `requestAccessForMediaType_` ("soun") via pyobjc-framework-AVFoundation
   (already in the pyobjc family agentd ships). Denied ⇒ her-line text:
   "mic access needed — System Settings → Privacy & Security →
   Microphone", mirroring the existing calendar-access message. Never
   record into a TCC-denied stream (it yields silence and a confusing
   "(didn't catch that)").
2. **Silence heuristic as backstop:** if a capture comes back essentially
   flat (peak amplitude below a floor) despite authorized status, surface
   "(couldn't hear you — mic muted?)" instead of transcribing noise.
3. **Contingency, explicitly not built now:** if launchd-context prompts
   prove flaky in live smoke, the fix is a minimal stub .app bundle whose
   executable execs the venv python (stable bundle ID for TCC). That is a
   packaging change, deferred until the smoke test proves it necessary.

This is the highest-uncertainty item in the design; the smoke checklist
(Testing) makes it the first thing verified live.

## Part 4 — Panel UI wiring and playback

**Mic button (panel open):** a small mic control next to the input dot in
the aurora shell. JS posts through the existing `board` message handler:
`mousedown` → `{action: "voice_start"}`; `mouseup`/`mouseleave`/`Escape` →
`{action: "voice_stop"}` (leave/Escape = cancel, not send). No audio ever
touches JS — the native side records (Part 3), so both triggers share one
capture path. Recording state is pushed back with the existing
`applyState`/`evaluateJavaScript` pattern (a `voiceState` field:
`"recording" | "transcribing" | null`) so the button and her line can show
"listening…" / "…" without restarting the shader.

**Transcript into chat:** on `voice_stop`, agentd finalizes the WAV, sends
`stt` to the helper, and on success feeds the transcript through the
**identical** `_dispatch_input` path typed text uses — so voice "yes"
confirms pending calendar actions, `route_input` routing applies
unchanged, and history/distill see nothing special. The only addition is
an origin flag carried alongside the dispatch (Part 6).

**Playback: `afplay` subprocess**, not webview `<audio>`, not
AVAudioPlayer. The helper writes `out-<ts>.wav`; agentd runs
`subprocess.Popen(["afplay", path])`. Rationale: zero resident RAM, zero
new dependencies, macOS-native, and trivially interruptible — a new PTT
keydown or panel close calls `.terminate()` on the current playback (she
stops talking when you start). A data-URI `<audio>` push would mean
megabytes of base64 through `evaluateJavaScript` and dies with the
webview; AVAudioPlayer keeps audio frameworks resident in agentd for no
benefit.

## Part 5 — Global hotkey + the panel-closed state machine

**Hotkey:** `hotkey.py` today installs a handler only for
`kEventHotKeyPressed` (kind 5). Carbon also delivers
`kEventHotKeyReleased` (kind 6) for registered hotkeys — same
`RegisterEventHotKey` mechanism, still no Accessibility permission
(preserving the reason Carbon was chosen in the first place). Extension:
`HotKeyManager` installs the handler for both kinds and `register` grows
an optional release callback. Existing ⌥Space toggle behavior is
untouched. The PTT combo is **⌥⇧Space** (adjacent to ⌥Space as agreed);
`KEYCODES` needs no new entries.

**State machine (single-owner state on the main thread, same stance as
the panel's existing threading model; worker threads only do blocking
I/O and marshal results back):**

```
IDLE
 └─ PTT keydown ──────────────► RECORDING
      • pre-flight TCC check (first time; denied → her-line msg, back to IDLE)
      • start RawInputStream immediately (before panel animation)
      • spawn/ping helper with {"op":"warm"}   (whisper loads while user talks)
      • if panel closed: open it; voiceState="recording", line "listening…"
RECORDING
 ├─ keyup < 300ms ────────────► IDLE          (accidental tap; hint "hold to talk")
 ├─ mouseleave/Escape (button path) ► IDLE    (cancel, WAV discarded)
 └─ PTT keyup ────────────────► TRANSCRIBING
      • stop stream, write WAV, send {"op":"stt", ...} on a worker thread
      • voiceState="transcribing", line shows the existing thinking dots
TRANSCRIBING
 ├─ transcript "" ────────────► IDLE          ("(didn't catch that — hold and try again)")
 ├─ helper error/timeout(10s) ► IDLE          ("(couldn't hear you — try typing)")
 └─ transcript text ──────────► _dispatch_input(text, origin="voice") → existing chat flow
                                 reply → Part 6 decides whether to speak
```

Ordering guarantee: recording starts on keydown *before* the panel-open
work — capture must not wait on WebKit. A keydown during active `afplay`
playback terminates the playback first (barge-in), then records.
Generation counter: panel close/reopen bumps the voice generation exactly
like `_chat_gen`; stale transcripts and stale TTS for a dead conversation
are dropped, and the helper is left to time out on its own.

## Part 6 — Symmetric TTS policy

The origin flag rides the dispatch: `_dispatch_input(raw, origin)` where
origin ∈ {"typed", "voice"}; `_chat_` passes it through untouched.
`handle_chat_message` is **not** modified — voice is a UI concern, not a
chat-engine concern. When the reply returns and origin was "voice":

- Speak `result.reply` only — never the actions-taken lines, never
  pending-proposal descriptions (those render as text/buttons as today).
- Sanitize for speech: strip markdown emphasis/links/code fences, drop
  URLs, collapse whitespace. Cap at ~500 chars, trimmed at a sentence
  boundary — bounds Kokoro synth time on CPU; persona already mandates
  short replies, so the cap is a guard rail, not a truncation users will
  routinely hit.
- TTS failure (helper died, model missing) degrades to text-only with a
  one-line marker appended in her line: "(voice is down — reply's on
  screen)". The reply text always renders regardless.

Typed input: no TTS call is ever made, no helper spawn — a typed-only
session never pays a single MB of voice cost.

## Part 7 — Failure modes (her-line convention, never a crash)

Following the `_fetch_events`/`_chat_` convention — failures surface as
text in her line, the app never dies:

| Failure | Surface |
|---|---|
| Mic TCC denied / not determined+refused | "mic access needed — System Settings → Privacy & Security → Microphone" |
| Capture stream error (device vanished, PortAudio error) | "(couldn't hear you — try typing)" |
| Silent/flat recording despite authorization | "(couldn't hear you — mic muted?)" |
| Empty transcript (real silence, cough) | "(didn't catch that — hold and try again)" |
| Helper spawn fails (deps not installed) | "voice isn't set up — run: uv sync --extra voice" |
| Whisper/Kokoro model files missing | "voice models missing — run scripts/fetch_voice_models.sh" (helper's `error` string carries a `models_missing:` prefix the client matches on) |
| Helper crash / pipe broken mid-request | one silent respawn+retry; second failure → "(couldn't hear you — try typing)" for STT, text-only + "(voice is down…)" for TTS |
| STT/TTS op timeout (10s / 20s) | same as crash row; helper killed and left dead until next use |
| afplay fails | text is already on screen; log only, no user-facing error |

All failures leave the conversation usable by typing; none block the
board, capture, or existing chat. Helper stderr is logged via the
existing `obs` logger for postmortems.

## Part 8 — RAM gate: Phase 6 (Voice) targets

| State | Target | Reasoning |
|---|---|---|
| agentd idle, voice never used this run | **≤120MB** (unchanged) | everything voice is lazily imported; a session that never talks pays 0 |
| agentd idle, after ≥1 voice exchange | **≤135MB** | +sounddevice/PortAudio and capture scaffolding (~8–15MB); the only permanent in-daemon cost |
| voice_helper, during exchange | **≤400MB peak** | whisper tiny int8 (~200–300MB process) + kokoro int8 (+~150MB); measured on the gate, not assumed |
| voice_helper, >TTL after last exchange | **0 — process must not exist** | the whole point of Approach C; gate FAILS if the pid survives TTL+30s |
| transient system total during exchange | ≤535MB | 135 + 400; ~35% of the 1.5GB machine budget, briefly |

Latency budget accepted in exchange (M3, CPU): warm exchange
release→spoken-reply-start ≈ 3–5s (STT ~0.5–1.5s for a 5s utterance + LLM
round-trip 1–3s + TTS 1–3s); first exchange after idle adds ~2–4s,
partially hidden by the keydown warm-up. If live smoke shows kokoro int8
voice quality unacceptable, the fp16 model is a config swap
(`VOICE_TTS_MODEL`) costing +~80MB transient helper RSS — still fine
because transient.

## Part 9 — Dependencies, models, layout

- New uv extra `[voice]`: `faster-whisper`, `kokoro-onnx`, `sounddevice`.
  Base `--extra ui` install is untouched; agentd itself imports only
  `sounddevice` (lazily) — `faster-whisper`/`kokoro-onnx`/numpy are
  helper-only imports.
- Model files live in `state_dir()/models/{whisper,kokoro}/` — app-local
  mutable storage, **not ~/brain** (the memory spine stays portable and
  human-readable; 160MB of binaries are body, not mind, per the
  kai-active portability principle). Whisper auto-downloads via
  `download_root` on first helper use; Kokoro needs
  `scripts/fetch_voice_models.sh` (curl of `kokoro-v1.0.int8.onnx` +
  `voices-v1.0.bin` from the kokoro-onnx GitHub releases). Total disk
  ~160MB.
- New module dir `src/agentic_os/voice/`: `helper.py` (subprocess
  entrypoint: stdin loop, lazy model loads, idle-TTL exit), `client.py`
  (Popen lifecycle, respawn-once, request/response pairing),
  `capture.py` (RawInputStream + WAV writer + TCC pre-flight),
  `speech_text.py` (sanitize-for-speech). Ported from Interviewer:
  `stt.py`'s dtype-normalize/temp-WAV/transcribe flow and `tts.py`'s
  Kokoro invocation, both relocated into `helper.py` with the model dirs
  re-pointed at `state_dir()` (voice choice stays `af_sarah` initially;
  config `VOICE_TTS_VOICE`).
- Config (env, via existing `.env`/`load_env`): `VOICE_HOTKEY`
  (default `⌥⇧Space`), `VOICE_HELPER_TTL` (default `120`),
  `VOICE_TTS_MODEL` (`int8`|`fp16`, default `int8`), `VOICE_TTS_VOICE`.

## Testing / verification

Automated (suite stays green, current 270+):

- Protocol unit tests: request/response pairing, error-line handling,
  respawn-once-then-fail, generation-counter staleness drops (fake helper
  as a scripted subprocess double — no models needed in CI).
- Helper loop tests with stubbed engines: warm/stt/tts dispatch, unknown
  op → error not crash, idle-TTL exit, stdin-EOF exit.
- `parse_hotkey_spec` for the new combo; `HotKeyManager` release-callback
  registration (event-kind table, no live Carbon needed).
- `speech_text` sanitizer: markdown/URL stripping, sentence-boundary cap.
- State machine transitions as pure logic (min-hold rejection, cancel
  paths, barge-in ordering) — mirrors the geometry/routing test style.

Manual smoke (the parts only a live session proves — TCC first, it is
the open risk):

- [ ] First PTT press under launchd-started agentd: mic prompt appears,
      names python; grant; recording works. (If no prompt/denied-silently:
      contingency in Part 3 activates — stub .app bundle.)
- [ ] ⌥⇧Space with panel closed: hold → panel opens showing
      "listening…", release → transcript appears → reply spoken aloud and
      rendered.
- [ ] Mic button hold in open panel: same flow; drag-off cancels; tap
      <300ms shows the hint, sends nothing.
- [ ] Typed message in the same session: reply is text-only, no helper
      spawned (verify no `voice_helper` pid).
- [ ] Voice "yes" confirms a pending calendar proposal end-to-end.
- [ ] Barge-in: PTT press mid-playback stops her speaking and records.
- [ ] Kill `voice_helper` mid-conversation: next exchange respawns
      silently; `kill -9` during an stt op → "(couldn't hear you…)", app
      alive.
- [ ] Revoke mic access, retry: her-line System Settings message, no crash.
- [ ] RAM gate rows from Part 8 measured with `ps -o rss=` and recorded
      in docs/RAM_GATE.md: agentd before/after 5 exchanges; helper peak
      during; helper pid absent at TTL+30s.

## Out of scope (stays parked in future_plans.md)

- Hotword / always-listening (explicitly rejected), streaming/partial
  transcripts, voice-only mode without the panel, speaking ambient
  briefs/notifications aloud, voice cloning or persona-matched custom
  voices, non-English STT/TTS, and any cloud speech fallback.
