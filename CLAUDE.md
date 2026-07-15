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
- **Accessory-policy apps need an explicit (invisible) Edit menu or Cmd+V/C/X/A silently do nothing** in every text field — macOS routes clipboard shortcuts through main-menu key equivalents, and a menu-less agent app has none. See `_install_edit_menu` in `ui/app.py`. (Found 2026-07-07 when paste didn't work in the capture panel.)
- PyObjC: any `NSObject` subclass method taking arguments needs a trailing underscore per argument (`def setup_(self, x)`, not `def setup(self, x)`) or it raises `BadPrototypeError` at import/class-definition time, not at call time. (spike v1 bug, 2026-07-03).
- **PyObjC counts INTERNAL underscores toward selector arity too, not just trailing ones.** `def _execute_pending_(self, pending)` raises `BadPrototypeError` at class-definition time: the name parses as selector `_execute:pending:` (2 args) but the method takes 1. Multi-word Python-only helper methods on `NSObject` subclasses must drop the trailing underscore (`_execute_pending`) — safe because they're never dispatched via ObjC selectors. Names like `_complete_task_(self, category, index)` only work by coincidence (internal + trailing underscores happen to equal the arg count). (B1 task 7 bug, 2026-07-06.)
- **Underscore-free helper names on `NSObject` subclasses can collide with private AppKit selectors.** `def _dispatch(self, raw)` raises `BadPrototypeError` at import: NSObject already responds to a private 0-arg `_dispatch` selector, so PyObjC treats the def as an override with wrong arity. Multi-word names (`_dispatch_input`) sidestep it. Always run `.venv/bin/python -c "import agentic_os.ui.panel"` after touching panel.py — pytest does not import the UI. (Kai panel v2 Task 6, 2026-07-15.)
- Scheduler timing: macOS system sleep stalls `sleep()`/timers — compare wall-clock dates on each tick.
- Quota: subagents default to model haiku; plan-following phases can run on cheaper session models.
- **The work Anthropic key's gateway also caches responses keyed on the literal user-turn text, ignoring the `system` prompt entirely for cache purposes** (verified 2026-07-07 with a canary test: `system="reply with exactly KIWI555"` was obeyed instantly for a reworded message, but the exact phrase "move the B1 smoke event tomorrow to 4pm" — sent once during live testing before the upcoming-events context fix existed — kept replaying that stale pre-fix answer verbatim across multiple later calls with completely different system prompts, including a canary the model ignored outright). Practical consequence: if a chat reply looks stale/wrong after a real code fix, don't assume the fix failed — reword the test message first. Only trust a repro that uses a message string not sent before. This is independent of the tool-injection quirk noted above; both are gateway behaviors, not app bugs.
  - **Confirmed 2026-07-12 this cache can poison Kai's daily evening brief for a whole day:** the brief prompt is byte-identical within a day (same findings text), so if the first cheap-tier attempt returns no-bullet garbage (format-flakiness quirk), every retried tick replays that exact garbage from the gateway cache → `brief_status.json` shows `no_bullets` all day and no brief fires. Verified live: 2× `no_bullets` on identical prompt; a nonce'd direct probe of the same tier/system returned 3/3 clean bullets. NOT an app bug (shape gate + retry semantics behaved exactly as designed); self-resolves next day when findings text changes ("untouched 4 days"→"5 days") — observed self-resolving SAME day 2026-07-12 (afternoon findings changed → 15:54 brief succeeded) and permanently with the provider swap. A cache-busting-nonce workaround is logged in future_plans.md — deliberately not implemented, ask before building.
- **The work Anthropic key is a tool-injecting gateway, not a clean Messages API** (verified 2026-07-07: `stop_reason: tool_use` + `tool_use` content block on a request that defined no tools; ~7.9k input tokens for a ~50-token prompt — it wraps calls with its own system prompt and memory tools). Consequence: memory/recall-phrased questions ("what did I ask you to remember") make the model call an injected tool instead of writing text → adapter's text-block extraction correctly yields `""` → empty chat reply. Panel shows a "(model returned an empty reply)" fallback for this. NOT an app bug; disappears with the provider swap (due before 2026-07-31). Don't burn time debugging empty replies or weird "I can search my memories" outputs while this key is active.
  - **Confirmed 2026-07-07 (evening) this hijack is NOT limited to recall-phrased questions — plain statement-of-fact chat messages trigger it too, and silently lose the fact.** Repro: `?blue ocean plan 2 is written` in the panel → live user report was an empty reply; direct-adapter repro of the identical text (with a totally different, even canary-instructed system prompt — see the caching bullet above, same call also re-confirms it) got `stop_reason=tool_use` with the gateway's own `memory_save` tool called and a `text` block reading "Hey Suprasidh, got it — noting that Blue Ocean Plan 2 is written." (the canary prefix is literally this user's *global* `~/.claude/CLAUDE.md` rule — the gateway is routing through a Claude-Code-like harness with that file and the auto-memory tools loaded, not a bare model). Either way (text present or empty), our own `_ACTIONS_RE` fenced-block convention never fires because the model never emits it, so `save_fact` never runs and the fact never reaches `~/brain/memories/` — it's silently captured (if anywhere) in the gateway's own opaque memory store instead. **Practical rule: don't trust that a chat-based `save_fact`/`add_task`/etc. actually landed in `~/brain` while this key is active, even when the chat reply looks normal and non-empty — check the brain file itself.** This raises the priority of the provider swap from "expires 2026-07-31" to "silently drops user data today"; flagged to user for a decision on accelerating it rather than continuing to patch prompts against an external, non-fixable gateway.
- EventKit: a denied/timed-out Calendar permission must not look like "no events today." `calendar_source.fetch_todays_events` raises `CalendarAccessDenied` (not `[]`) on denied access; `cli.py`'s `plate` branch catches it separately from `ImportError` (missing `ui` extra) and prints a distinct message.
- macOS TCC (Calendar/Reminders/etc. permission) grants are per requesting-process identity, not global. Granting access in one terminal app does NOT carry over to a different shell/tool invocation (e.g. an agent's non-interactive subprocess) — each distinct process identity must independently request and be granted access.
- zsh performs `!`-history expansion on bang-prefixed strings (e.g. `!2026-07-01`, `!today`) even inside single quotes for some patterns — this silently mangled shell arguments during manual CLI testing of `agentic add`. Not an app bug (the app never sees a shell). When testing bang-date capture syntax from an interactive zsh prompt, disable history expansion first (`unsetopt BANG_HISTORY`) or escape as `\!`.

- **AppleScript string embedding via `osascript`:** when building an `osascript -e "..."` source string from untrusted text (task/event titles), escape backslash before quote — `value.replace("\\", "\\\\")` THEN `.replace('"', '\\"')`. Wrong order (quote-first) double-escapes the quote-escape's own backslashes and reopens a string-literal-breakout risk. Always call `subprocess.run(["osascript", "-e", script], ...)` as an arg list, never `shell=True`. See `digest.py`'s `_applescript_string`.
- **JSON state-file parsing must catch `TypeError`, not just `JSONDecodeError`/`KeyError`/`ValueError`.** A state file can contain syntactically valid JSON that isn't a dict (bare string/number/list/`null`) — subscripting it (`data["key"]`) raises `TypeError`, uncaught unless explicitly in the except tuple. Applies to any code reading a JSON file that isn't schema-validated.
- **A narrow `except SpecificError:` around a call that's supposed to "degrade gracefully on any failure" is a common plan-writing bug, not just an implementer bug.** The digest scheduler originally caught only `CalendarAccessDenied` around `fetch_todays_events`, but the actual requirement was "any error fetching events" — any other exception (timeout, different EventKit error) hit the outer broad handler and suppressed the whole digest instead of degrading gracefully. When a constraint says "or any other error," the except clause must actually be that broad.
- **launchd LaunchAgents with `RunAtLoad`+`KeepAlive` both `true` need a `ThrottleInterval`** (e.g. 30s) to avoid a tight respawn crash-loop if the program ever exits non-zero immediately at startup.
- **`isolation: "worktree"` (Agent tool) is incompatible with this project's `.superpowers/sdd/` scratch directory** (git-ignored, used by the subagent-driven-development skill for task briefs/reports). A worktree gets its own private copy of ignored/untracked files; when the worktree is deleted after merging its commit, anything the implementer wrote there (like its report) is lost, and a stale same-named file from an earlier phase can silently masquerade as current when read from the main checkout. Run SDD implementer/reviewer subagents directly against the main checkout instead — no isolation.
- **A viable code-side workaround for the gateway hijack exists but is deliberately NOT implemented (user said "wait for now," 2026-07-07 evening):** when the gateway hijacks a reply, its `tool_use` block's `input` field still carries the extracted content (e.g. `{'content': '...', 'facts': [...]}` for its `memory_save` tool) — confirmed live via direct-adapter repro. `AnthropicAdapter.complete` currently only reads `text`-type blocks and silently discards `tool_use` blocks entirely. A fix would detect `stop_reason == "tool_use"`, recognize the gateway's own tool names, and route `input.facts`/`input.content` into our own `save_fact` action instead of dropping it — rescuing the data-loss case without waiting for the provider swap. Caveats if this gets picked up later: only reproduced for the `memory_save` hijack (calendar/task-style messages untested), and it couples to an undocumented internal tool schema of this specific gateway that could change without notice. Don't build this unprompted — ask first, the user explicitly deferred it.
- **`board.py`'s `_build_timeline` already computes today's free calendar gaps** (08:00–20:00 span, `TimelineEntry(kind="free", ...)` between events) for the Board UI's "(free)" blocks. Any future feature needing free-slot data (auto-scheduling, free-slot nudges) should extract this into a shared helper rather than recomputing gaps from scratch — it's already the source of truth the Board UI renders from.

- **Board UI has no automated visual check** — pytest asserts HTML/CSS strings only. Any `board_render.py` layout/CSS change MUST be verified by rendering the real HTML and screenshotting it (agent-browser) before claiming done. Proven necessary 2026-07-12: `#kai` strip shipped as a squeezed third flex column (`clear: both` under a `display: flex` body) through 2 review rounds + whole-branch review; only the live panel smoke caught it. Watch for the same class of bug: CSS written for one layout model pasted into another.
- Kai brief text is markdown — any new surface rendering it must escape-then-emphasize (see `board_render._brief_line`), never display raw or unescape.

## Kai (active-companion layer — design APPROVED 2026-07-12, decisions locked: never re-ask)

- Kai = companion-first persona layer on this app; approved spec at `docs/superpowers/specs/2026-07-12-kai-active-design.md`, plan at `docs/superpowers/plans/2026-07-12-kai-phase0-phase1.md`. Read them before Kai work; never re-derive the design in chat.
- **Kai's mind must stay portable**: all state in `~/brain` (persona, journal, loops, dispatch registry), human-readable, daemon holds nothing the files don't. Reason: planned future embodiment off-macOS (user's step 2). Never store Kai state in app-local files or DBs.
- **Provider decision (locked 2026-07-12): NO personal-key spend.** Keep the work Anthropic key primary for now; Phase 0 = free-provider fallback readiness (Gemini / NVIDIA NIM canary-tested, swap proven as a `PROVIDER_ORDER` .env edit) with hard deadline before the key dies 2026-07-31. Gateway quirks (save_fact hijack, literal-text caching) stay LIVE until the swap — never trust chat brain-writes without checking the file. Keys → `.env` only, user pastes them himself.
- **Model tiering rule (evidence-based, don't revisit):** anything tool-calling → Sonnet 5; pure-generation ambient (brief/distill) → Haiku 4.5. Basis: Haiku 4.5 hallucinates "memory is read-only" on `save_fact` (Task 10 finding).
- **Dispatch hard rules:** allowlist of personal project dirs only — never `~/Intern Projects/Blue Ocean` or anything EEN/work; never `--dangerously-skip-permissions`; max 2 concurrent; Kai never marks a dispatch done — only the user does (verification gate).
- **Anti-nag rule (locked 2026-07-12: ROSTER, not cap — user rejected surface-twice-then-park):** open loops live in a roster (`~/brain/kai/loops.md`); the brief rotates picks (never/least-recently-surfaced first, staleness score tiebreak); no hard surface cap; only an explicit "drop it" mute removes a loop. A nagging companion gets deleted — rotation is load-bearing.

## Conventions

- Python 3.12+, pytest for parser/brain-I/O/merge logic; manual smoke checklist for UI/EventKit.
- Never claim done without running the real app end-to-end.
- Mid-build ideas go to `future_plans.md`, not code.
- Personal project → GitHub `suprxsidh`.

## SDD process constraints (learned 2026-07-12, Kai Phase 0+1 session)

- Haiku implementers drift on brief transcription when they think they're improving it (Task 5: wall-clock leak masked by a date-coupled test helper, silent Finding-key rename, regex widening — all "improvements", all wrong). Haiku only for pure transcription tasks; anything with judgment or prior-task interfaces → Sonnet. Reviewers always ≥ Sonnet; they caught every drift.
- Plan-embedded expected-test-counts go stale the moment unrelated work lands. Derive the real baseline from a live `uv run pytest -q` before dispatching, and hand implementers the corrected number.
- Files with pre-existing uncommitted changes that a task must modify: park the old changes first in their own labeled `chore: park pre-existing ...` commit (coupled files together — panel.py's distill hunk needs distill.py), then let the task commit the whole file cleanly. Never let a subagent partial-stage.
- `_grep_brain` (context_pack.py) must exclude `kai/loops.md` or muted loops resurface via keyword grep — regression-tested now; keep the exclusion in sync with `loops._path` if either moves.

## Session additions (2026-07-13)
- Remote exists now: private GitHub `suprxsidh/agentic-os` — push main after merges (`gh auth switch --user suprxsidh` first).
- Mockup/panel HTML: any full-bleed canvas layer needs `pointer-events: none`, and the capture box must be a real `<input>` — v3's static div caused a "can't click" bug.
- NEVER extend the mockup's canned regex reply matcher (user ratified 2026-07-13: "give her a real mind"). Kai's real replies come from chat.py → persona.py; character work happens in the persona session, not in mockup JS.

- Kai journal (Phase 2): automated distill is mostly gateway-eaten on the work key (`no_bullets`/`empty` in `state_dir/distill_status.json` = gateway, not code — verified live 2026-07-15). Never debug distill code before checking that breadcrumb. Journal seeds may be hand-written; mark them as such.

## Constraints learned 2026-07-15 (panel v2 smoke + provider swap)

- NEVER use CSS hex escapes (`\25B8`) inside Python source strings — Python eats
  `\25` as an OCTAL escape → invisible control char + junk glyphs in WebKit.
  Use the literal character (▸). Regression test bans control chars in the shell.
- The aurora shell loads ONCE at agentd startup — any shell/CSS change needs an
  agentd restart to be visible.
- distill must receive the exchange as ONE transcript-shaped user message
  (`_as_transcript`), never as live turns — models continue the roleplay otherwise.
  This was most of the "gateway-eaten" mystery; treat non-"written" distill
  outcomes as real signals now.
- NIM serverless: llama-3.3-70b listed-but-hangs; nemotron-super-49b is the
  proven slot. llama-3.1-8b flunks the echo canary.
- read_next_actions returns (stem, title, actions): stem is the canonical key
  (completes, plate/LLM), title (file H1, emoji-capable) is display-only. Never
  feed titles back into complete_next_action.
- PROVIDER_ORDER (.env, gitignored) is `anthropic,gemini,openai_compat` as of
  2026-07-15 — anthropic FIRST because Gemini 503s fell back to NIM at 14-30s and
  the user closed the panel. REVISIT after the work key dies Jul 31: anthropic
  can't be primary then, so the slow-fallback problem returns.
- Provider adapters MUST map every failure to ProviderError (5xx, connect errors,
  malformed success bodies) so ProviderChain fails over. Never let raise_for_status()
  or a raw httpx exception escape — Gemini's URL-bearing messages leak the API key.
  Gemini adapter redacts the key from exception text. (regression: 4f62c47)
- Calendar: `delete_event` removes ONE occurrence (EKSpanThisEvent).
  `cancel_upcoming_events(title)` removes ALL future occurrences incl. whole
  recurring series (EKSpanFutureEvents). Use the latter for "remove all upcoming X".
- Structured action/provider log: `~/.config/agentic-os/actions.log` (obs.get_logger).
  Separate from process stdout (/private/tmp/agentd.log). Check it first when a chat
  action silently does nothing.
- gitops chat commits are file-scoped (commit_files + porcelain_files before/after
  diff, -uall). NEVER git-add whole dirs — earlier Claude Code sessions leave
  unrelated ~/brain edits dirty, and dir-scoped adds sweep them in (the 2026-07-15
  2030-line over-commit). Trade-off: an action editing an already-dirty file won't
  commit it — intended; prefer under-committing to clobbering another session's work.
