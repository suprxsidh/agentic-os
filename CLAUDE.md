# agentic-os — Claude working notes

## What this is

Menu-bar personal assistant (Python daemon `agentd`) that reads/writes Suprasidh's second brain. Spec (approved 2026-07-03): `docs/superpowers/specs/2026-07-03-agentic-os-design.md` — read it before changing architecture.

## Second brain — do not duplicate, link

- `~/brain/` is the single source of truth (its own git repo). Conventions live in `~/brain/README.md` — read that, don't restate it here.
- This app writes: `~/brain/tasks/{personal,work,freelance}.md` (task lines: `- [ ] text !YYYY-MM-DD @client #tag`), durable facts → `~/brain/memories/`, loose notes → `~/brain/inbox.md`.
- Brain git commits are debounced (≤1 per 15 min, `agentd:` prefix), never per-mutation.
- This repo's project state file is `~/brain/projects/agentic-os.md` — update it at end of every work block.

## Hard constraints

- ≤200MB idle RSS. No Electron/Tauri, no local LLM, no vector DB, no heavy deps. Justify every new dependency against RAM.
- **RAM gate:** before building features on the pyobjc skeleton, measure the real skeleton's RSS after 30+ min idle; >300MB → fall back to Approach B (native shell + worker). Don't trust napkin math.
- LLM layer must stay provider-agnostic (Anthropic / Gemini / OpenAI-compatible adapters behind one interface). Work Anthropic key dies 2026-07-31. User's replacement plan: free Gemini key or NVIDIA NIM (free OpenAI-compatible endpoint) — `PROVIDER_ORDER` in `.env` controls fallback order, reorder there when the swap happens.
- **Anthropic adapter uses the official `anthropic` SDK, not raw httpx** — a hard rule for Claude API code, deliberately overriding the spec's blanket "httpx for the adapter" framing. Gemini/OpenAI-compat adapters use `httpx` directly (no such SDK requirement for non-Anthropic providers). Don't "fix" the Anthropic adapter back to httpx for consistency — it's intentional.
- **Gemini/OpenAI-compat model names have no code default** (`GEMINI_MODEL_CHEAP/SMART`, `OPENAI_COMPAT_MODEL_CHEAP/SMART` — required env vars, `KeyError` if missing while that provider's key is set). Model catalogs churn too fast to bake in a guess; check `ai.google.dev/gemini-api/docs/models` / `build.nvidia.com/models` before filling in `.env`. Anthropic alone defaults to `claude-haiku-4-5`/`claude-sonnet-5`.
- Any panel code that does network I/O (chat) or slow permission waits (EventKit) must run off the main thread (`threading.Thread`, results marshaled back via `performSelectorOnMainThread_withObject_waitUntilDone_`) — otherwise the hotkey-summoned NSPanel freezes the whole menu bar.
- **`performSelectorOnMainThread_withObject_waitUntilDone_` must be called with a bound method, never a string selector name.** `self.performSelectorOnMainThread_withObject_waitUntilDone_("setOutput_", text, False)` silently never delivers in this PyObjC/macOS environment — no error, the target method just never runs. Use `self.performSelectorOnMainThread_withObject_waitUntilDone_(self.setOutput_, text, False)` instead (bound method reference). Found via a minimal `NSObject` repro during Phase 4 Task 10 — cost real debugging time because it looks exactly like a hang/deadlock, not a silent no-op. `PyObjCTools.AppHelper.callAfter(func, *args)` is a safe drop-in alternative.
- Hotkey via Carbon `RegisterEventHotKey` (no Accessibility permission). NSEvent global monitor is fallback only.
- Keys in `.env` only — never inline in code, commands, or chat.
- Capture and plate view must work offline with zero LLM calls.
- Panels over fullscreen/maximized apps require `NSStatusWindowLevel` + `CanJoinAllSpaces|FullScreenAuxiliary`, anchored from `status.button().window().frame()` — never `panel.center()`
- PyObjC: any `NSObject` subclass method taking arguments needs a trailing underscore per argument (`def setup_(self, x)`, not `def setup(self, x)`) or it raises `BadPrototypeError` at import/class-definition time, not at call time. (spike v1 bug, 2026-07-03).
- Scheduler timing: macOS system sleep stalls `sleep()`/timers — compare wall-clock dates on each tick.
- Quota: subagents default to model haiku; plan-following phases can run on cheaper session models.
- EventKit: a denied/timed-out Calendar permission must not look like "no events today." `calendar_source.fetch_todays_events` raises `CalendarAccessDenied` (not `[]`) on denied access; `cli.py`'s `plate` branch catches it separately from `ImportError` (missing `ui` extra) and prints a distinct message.
- macOS TCC (Calendar/Reminders/etc. permission) grants are per requesting-process identity, not global. Granting access in one terminal app does NOT carry over to a different shell/tool invocation (e.g. an agent's non-interactive subprocess) — each distinct process identity must independently request and be granted access.
- zsh performs `!`-history expansion on bang-prefixed strings (e.g. `!2026-07-01`, `!today`) even inside single quotes for some patterns — this silently mangled shell arguments during manual CLI testing of `agentic add`. Not an app bug (the app never sees a shell). When testing bang-date capture syntax from an interactive zsh prompt, disable history expansion first (`unsetopt BANG_HISTORY`) or escape as `\!`.

## Conventions

- Python 3.12+, pytest for parser/brain-I/O/merge logic; manual smoke checklist for UI/EventKit.
- Never claim done without running the real app end-to-end.
- Mid-build ideas go to `future_plans.md`, not code.
- Personal project → GitHub `suprxsidh`.
