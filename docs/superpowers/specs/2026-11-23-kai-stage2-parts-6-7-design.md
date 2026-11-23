# Kai stage 2, Parts 6 and 7: design (2026-11-23)

Status: design only. No code written. Builds on `2026-11-22-kai-stage2-feel.md`.

**Answer:** Part 6 makes Kai speak short phrases built from tool results, with tone only for simple actions. It uses an on-phone Piper voice that Suprasidh picks by ear. Part 7 sends generic alerts to his phone through public ntfy.sh, only when the Mac is idle.

## Terms

- **Tool**: one action Kai runs, for example `transport` (pause, next) or `whatsapp_send`.
- **Spoken phrase**: the short sentence the phone says aloud. Today the model's `say` text is spoken, and the phone is silent (`SilentSpeechOutput`, since 2026-11-20).
- **Piper**: a small open-source voice engine that runs on the phone. A voice model is about 60 MB.
- **ntfy**: a free push service. The Mac posts to a topic name. The ntfy phone app shows the post.

## Part 6: spoken replies

| Piece | Design |
|---|---|
| Phrase source | Each tool returns `spoken` from its own result. Example: "paused YouTube". |
| Joining | Code joins phrases into one sentence. No extra model call. |
| Length | At most 12 words per reply. Longer replies stay on screen only. |
| Tone only | Simple actions he can hear or see (pause, next, volume, open app) get a tone and no words. |
| Words | Outward actions (WhatsApp, email), questions, failures and "not confirmed" get words. |
| Honesty | A send that is not confirmed says: "I pressed send, but could not check it went". |
| Wire | The Mac reply gets a `spoken` field. Empty means tone only. The phone speaks `spoken`, not `say`. |
| Barge-in | The phone stops speech the moment the mic opens. |
| Screen | Replies still show on screen. Nothing changes there. |

### Voice engine

| Option | Size and speed | Verdict |
|---|---|---|
| A. Android system voice | 0 MB, instant | He muted it on 2026-11-20. Fallback only. |
| B. Piper through sherpa-onnx, on the phone | About 60 MB model, faster than real time | **Recommended.** |
| C. Kokoro, on the phone | Better sound, but slower than real time on mid phones | Too slow for short commands. |
| D. Mac makes audio, phone plays it | 0 MB on phone | Needs the Mac reachable and adds a hop. Parked. |

Web check (2026-11-23): sources rank Piper as the fast, small default on Android. Kokoro sounds more natural but runs below real time on budget hardware. One source's memory numbers look inconsistent, so measure on his phone.

The engine sits behind `Voice.kt`, the existing swap point. Changing voice later is a two-line change.

### Build blocks

1. Python: `spoken` on each tool result, join, tone-or-words rule, `spoken` in the reply. Tests: join, 12-word cap, unconfirmed-send wording.
2. Phone: speak `spoken`, stop on mic open, play the tone.
3. Phone: Piper engine behind `Voice.kt`. Falls back to Android voice if the model fails to load.
4. Eval: no model change, so no eval run. A separate agent writes the tests from this design.

Live check: he hears 5 commands (pause, volume, "ask pinky how she is", a failed send, a question).

## Part 7: ntfy alerts

| Piece | Design |
|---|---|
| Server | Public ntfy.sh. Self-hosting needs an always-on server and a tunnel. Not worth it. |
| Topic | Random 32-character name in `.env` as `NTFY_TOPIC`. It is the only secret. Never printed or logged. |
| Text | Only two fixed texts: "A session needs your answer" and "Your job finished". No project, file or contact names. |
| Triggers | The same two places that already raise Mac notifications: a manager or Dispatch session asking a question (`builds.py`, `heartbeat.py`) and a build job ending. |
| When | Only when the Mac has been idle 3 minutes or more. At the desk, the Mac banner is enough. |
| Failure | A failed post is logged once. Alerts never block a build. |
| Setup | He installs the ntfy app and subscribes to the topic once. I generate the topic and show it once. |

Risk: anyone who learns the topic can read or post these two generic lines. They carry no private data. Rotating the topic takes one edit.

### Build blocks

1. `ntfy.py`: post with the fixed texts, idle check, no-op when `NTFY_TOPIC` is unset. Tests for each.
2. Hook it into the two trigger points. Tests with the post stubbed.
3. Live check: one real alert reaches the phone while the Mac is idle.

## Cost and order

Part 6: about 100k to 200k tokens, 1 to 2 hours. Part 7: about 60k to 100k tokens, under 1 hour. Past actuals: Part 4 used 78k tokens, Part 5 used 63k. Part 6 is larger because it touches the phone app.

Order: Part 7 first (no ears needed), then Part 6 after he picks a voice.

## Open decisions

See the chat message. Defaults are marked there.

Suggestions (not done): voice samples on the Mac for him to hear before the phone build.
