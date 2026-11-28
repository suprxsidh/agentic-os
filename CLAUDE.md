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
- LLM layer must stay provider-agnostic (Anthropic / Gemini / OpenAI-compatible adapters behind one interface). **CORRECTION 2026-10-14 (Suprasidh): the work Anthropic key is ALIVE; the 2026-07-31 death date is stale. Kai must not nag about it.** Old plan (kept as fallback only): free Gemini key or NVIDIA NIM (free OpenAI-compatible endpoint) — `PROVIDER_ORDER` in `.env` controls fallback order, reorder there when the swap happens.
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
- **The work Anthropic key's gateway is unreliable in two confirmed, independent ways — both disappear with the provider swap (due 2026-07-31):**
  1. *Caches by literal user-turn text, ignoring `system` entirely* (canary-confirmed 2026-07-07: an exact previously-sent phrase replays its stale old answer verbatim across unrelated system prompts). Can poison Kai's daily brief for a whole day if the first cheap-tier attempt returns malformed output — self-resolves next day when findings text changes, or permanently once the key swaps. If a reply looks stale after a real fix, don't assume the fix failed — reword the test message first; only a never-sent message string is a valid repro.
  2. *It's a tool-injecting gateway, not a clean Messages API* (confirmed 2026-07-07: `stop_reason=tool_use` on a request that defined no tools). Recall-phrased AND plain statement-of-fact chat messages can get silently hijacked into the gateway's own opaque `memory_save` tool instead of our `_ACTIONS_RE` convention — the fact never reaches `~/brain/memories/`, even when the chat reply reads normal. **Never trust that a chat-based `save_fact`/`add_task` landed in `~/brain` while this key is active — check the file.** This escalated the provider-swap deadline from "expires Jul 31" to "silently drops user data today."
  - A code-side fix exists (the `tool_use` block's `input` still carries the content, could route into `save_fact`) but is deliberately NOT implemented — user said wait (2026-07-07). Don't build it unprompted.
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
- Personal project → GitHub `suprxsidh`. Remote: private `suprxsidh/agentic-os` — push main after merges (`gh auth switch --user suprxsidh` first).
- Mockup/panel HTML: any full-bleed canvas layer needs `pointer-events: none`, and the capture box must be a real `<input>` — a static div caused a "can't click" bug (v3).

## SDD process constraints

- Haiku implementers drift on brief transcription when they think they're improving it (Task 5: wall-clock leak masked by a date-coupled test helper, silent Finding-key rename, regex widening — all "improvements", all wrong). Haiku only for pure transcription tasks; anything with judgment or prior-task interfaces → Sonnet. Reviewers always ≥ Sonnet; they caught every drift.
- Plan-embedded expected-test-counts go stale the moment unrelated work lands. Derive the real baseline from a live `uv run pytest -q` before dispatching, and hand implementers the corrected number.
- Files with pre-existing uncommitted changes that a task must modify: park the old changes first in their own labeled `chore: park pre-existing ...` commit (coupled files together — panel.py's distill hunk needs distill.py), then let the task commit the whole file cleanly. Never let a subagent partial-stage.
- `_grep_brain` (context_pack.py) must exclude `kai/loops.md` or muted loops resurface via keyword grep — regression-tested now; keep the exclusion in sync with `loops._path` if either moves.

- **NEVER extend the mockup's canned regex reply matcher** (user ratified 2026-07-13: "give her a real mind"). Kai's real replies come from chat.py → persona.py; character work happens in the persona session, not in mockup JS.
- Kai journal (Phase 2): automated distill can be gateway-eaten on the work key (`empty` in `state_dir/distill_status.json` = gateway, not code). Always check that breadcrumb before debugging distill code. Journal seeds may be hand-written; mark them as such. **Update 2026-07-15 (evening): `no_bullets` can ALSO be a real code-side bug** — see below; don't assume it's the gateway without checking whether the retry/skip path actually ran.

## Panel v2 & provider swap notes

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
- **Provider latency audit (2026-08-23, live, cache-busted nonces to dodge the
  literal-text-caching quirk above):** the "work key died Jul 31" premise this
  revisit note assumed turned out NOT true as of today — the ANTHROPIC_API_KEY
  currently in `.env` is live and answering normally. 22 anthropic calls across
  three runs: median 0.90-1.58s, p90 ~1.7s, 2 outliers (9.6s/11.4s, ~9%) — all
  in the very first call of a fresh interpreter, consistent with cold TLS/connection
  setup rather than a systematic issue. 22 gemini calls: median 0.87-1.33s, same
  ~9% cold-start outlier pattern, otherwise indistinguishable from anthropic on
  latency alone. openai_compat (NIM nemotron-super-49b, both tiers) stayed the
  clear outlier: median 8.6-13.6s, one run hit 26s, 2/3 smart-tier calls in one
  batch timed out at the 30s cap — matches the existing "NIM 14-30s" note above.
  **Verdict: PROVIDER_ORDER left unchanged.** anthropic-first is already optimal
  by this data — the two fast/comparable providers are ahead of the slow one,
  which is exactly where the order already puts them. Re-audit if/when the
  anthropic key actually does die (this note's "died Jul 31" premise was stale —
  don't assume it without checking `agentic canary` or a repeat of this audit
  first). This audit did NOT touch the separate, deliberately-deferred gateway
  reliability bugs above (cache poisoning, tool-injection hijack) — those are
  correctness issues, not latency, and the user already said wait on those.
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
- **distill `no_bullets` on thin exchanges is a real prompt-compliance bug on Haiku
  4.5, not just the gateway** (found + fixed 2026-07-15, commit `8c4d5c8`). On a
  trivial exchange (bare greeting, "thanks"), haiku ignores the bullet-only contract
  and asks for "the real transcript" instead — a prompt-only fix (sentinel +
  few-shot examples) did NOT hold up live even though it passed unit tests; only a
  **bounded single retry** with a corrective follow-up turn worked (3/3 live). New
  `skipped` outcome = intentional no-op (trivial exchange, no journal write),
  distinct from a `no_bullets` that survives the retry (still worth investigating).
  Lesson: for any prompt-compliance fix on this project, verify live against the
  real provider before trusting a fake-chain unit test — the fake chain can't
  reveal a model's actual noncompliance behavior.

## Kai recorder and office volume rule (Phase 1, 2026-11-04)

- `ActivityScheduler` (`ui/scheduler.py`) logs app names and categories, never window titles or URLs, to `~/brain/kai/activity/YYYY-MM-DD.jsonl`. Logs are git-ignored and pruned after 90 days.
- The office volume rule (`volume_rule.py`) mutes at the office unless headphones, and unmutes at home. State: `~/brain/kai/rules/office-volume.json`.
- It starts in observe mode: 7 days of logging `rule_would` events, no real muting. Check `agentic activity status`, then it turns live by itself on `observe_until`.
- Eq/virtual outputs (eqMac, BlackHole) count as speakers. Extra headphone names go in `~/brain/kai/headphones.txt`.
- Place needs 2 matching reads (60 s apart) before the rule acts.
- Learn home once: `agentic routines learn-home --confirm`.

## Kai managers (phase 2, built 2026-11-05)

- One file per project in `~/brain/kai/managers/`. Bands: active, stale, blocked, completed, hard completed.
- `agentd` checks every 5 min with zero LLM. Only due managers call Haiku. Cap: 200k tokens a day, 2 reminders a day, oldest first.
- EEN projects never reach a provider. The notification names the project only.
- CLI: `agentic managers seed|status|reply <project> <word>`. Words: active, stale, blocked, done, closed, home.
- Seed rule: untouched over 30 days = stale.
- The `SessionEnd` hook (`~/.claude/hooks/kai-session-end.sh`) needs a `settings.json` entry. Not added yet.
- Not built: "test results" trigger for active managers.

## Kai meeting room (phase 5, built 2026-11-05)

- Window: SwiftUI app in `meeting-room/`. `meeting-room/build-app.sh` installs `~/Applications/KaiMeetingRoom.app`. Menu-bar click and ⌥Space open it; nothing else does.
- It only calls `agentic managers list|say|broadcast|kai|green|deadline|ack` (one JSON object each) and writes no state.
- Engine `meeting.py`: 6 seats. EEN projects never reach a model. Live cap 100k tokens a day, apart from the 200k reminder cap. Cost is about 1.5k estimated tokens a question: `managers.digest`, batched `say_many`, `candidates` prefilter.
- Banners only when present (`presence.py`: display awake, screen unlocked). Un-acked asks repeat hourly, one combined banner, 0 tokens. Opening the window or replying acks.
- Green light only records yes or stop. Phase 4 starts sessions.

## Banner click and build jobs (built 2026-11-09)

- Banners use `terminal-notifier -open kairoom://<project>` (`digest.py`). The room handles `kairoom://` (`RoomLink.swift`). Needs System Settings > Notifications > terminal-notifier ON. If it is off, `agentd` falls back to `osascript` (click does nothing).
- Typed "done"/"closed" are refused while a job is open. Only the typed word "ready" or a signed phone tap on the Ready card (rule change, approved 2026-11-26) closes a `finished` job. A signed tap on a plan card may also Start a build (`builds.answer_card`). All other build rules stay. A `failed` job is dismissed with Stop or Dismiss.
- A build that needs a command ends with `NEEDS_COMMAND:` + `WHY:` (or `DOUBT:`). The phone shows one card per stop. Approve runs that exact stored command, no shell, allowlist (node, python, pytest, ruff, npm test/run, safe git), paths inside the worktree, I11 sandbox, no network, 120 s. Then the build resumes; the $5 cap is cumulative.
- A manager reply starting `BUILD:` starts `claude -p` in a worktree on branch `kai/<slug>-<id>` (`builds.py`). Sonnet $5; `BUILD opus:` $10. Max 2 running. Job files: `~/brain/kai/builds/`.
- The job env is an allowlist. `agentic` loads provider keys from `.env`; passing them made `claude` fail with "Invalid API key".
- `agentic` runs the `~/agentic-os` checkout. Restart `agentd` after a merge.

## Kai actions (built 2026-11-09)

- Only Kai changes projects. `kai_actions.kai_act` (Kai mode) asks the model for actions, then `managers.reply` runs them. Outcome text comes from code, never from model words.
- `closed`/`done` run only if the project is named in the owner text (whole word) or the text has `all`/`every`/`each`/`stale`/`blocked`. Else: "Not run: X (not named)" plus a "Which ones?" list.
- Managers cannot act. In code, a manager reply that claims a result to an action request becomes "I cannot change projects. Ask Kai."
- `digest` starts with `What: <note title>`. A missing batched reply is retried once. Reply cap is 600 chars. The room shows replies in full and selectable.
- Known gap: a project note with no `Path:` line is not treated as work (EEN), e.g. `blue-ocean`.

## Room look, layout C (built 2026-11-09)

- Top to bottom: ask chips, a glass strip of seats (Kai + managers), a chat thread (`RoomViewModel.thread`, cap 200), a glass input bar. Aurora and grain sit behind (`AuroraBackground`, `GrainOverlay`, `.glass()` in `Theme.swift`). Default mode is Kai.
- The aurora and the build line animate only while the room window is key, visible and Reduce Motion is off (`WindowActivity`). Measured on a release build: 0% CPU inactive, about 12% active, RSS about 130 MB.
- Demo mode for checks: `KAI_ROOM_DEMO=1` (canned data, never touches the brain), `KAI_ROOM_DEMO_SCRIPT=1` (scripted chat), `KAI_ROOM_DEMO_ACTIVATE=1` (take focus). Launch `.build/debug/KaiMeetingRoom` and capture only its window by CGWindowID.
- Running `meeting-room/build-app.sh` replaces the installed app. Quit and reopen the room after it.

## Model providers (changed 2026-11-10)

- `PROVIDER_ORDER` in `.env` is now `claude_cli,gemini`. `claude_cli` runs `claude -p` with Suprasidh's Claude login (no API key): no tools, no hooks (`--settings {"disableAllHooks":true}`), no saved session, allowlist env, prompt on stdin, 60 s timeout, $0.10 cap. The Anthropic key in `.env` is invalid and the NVIDIA model is retired; both are skipped.
- `ProviderChain`: one retry after 1.5 s on `HTTP 429/5xx`, 90 s total deadline, `failures` list of `(provider, safe reason)`. `safe_reason` strips keys, URLs, Bearer tokens. Never log raw provider errors.
- The CLI `say`/`broadcast`/`kai` JSON carries `error`. The room reads it only on exit 0 (non-zero exit means a CLI error). It shows "Models unavailable. <reason>" with Retry.
- Known gap: `meeting.candidates` matches whole words, so "world" does not match `worlds-game`.

## Ledger: record everywhere (built 2026-11-11)

- `src/agentic_os/record.py`: `record()` applies validated updates (state, deadline, alias, idea, decision, preference, fact) to every affected file, field by field. Log: `~/brain/kai/ledger.jsonl` (env `KAI_LEDGER_DIR`). Backups: `~/brain/_ledger-backup/<date>/`.
- Hook: `cli._ledger_turn` runs before `say` and `kai`. One cheap-model extraction per statement; questions skip it. Unclear project or status gives one question, no write. Receipt ends "Updated: ... Undo?"; "undo" reverses the last record.
- EEN is refused. Deletes and outward actions become an ask. Done projects use `hard_completed`.
- CLI: `agentic ledger list|undo <id>|check` (check = drift report, read-only).
- Not built: weekly drift call from the heartbeat.

## Room actions and scenario tester (built 2026-11-12)

- **Run `scripts/room_scenarios.py` before declaring any room change done.** It runs 50+ scenarios against the real CLI path on a copy brain with stub `gh`, `wezterm`, `brew` and a stub model, and exits non-zero on any FAIL. `--live --cap 40` uses the real model on the scenarios marked `live`. Files: `tests/scenarios/*.json`, `seed.json`, `README.txt`.
- Action requests (push, commit, update, open, mark, remind, restart) go through `kai_actions.action_layer` before any manager sees them. Push: `release.push_preflight` (origin is a personal `suprxsidh` repo, not on the never-push list, no tracked secrets, ahead count from local refs), ONE yes/no, then `gh auth switch --user suprxsidh`, `git push origin <branch>`, verify `ahead 0`, ledger row `push`, answer the release inbox item A. Never force, never tags.
- "Asking for you" chips: `meeting.chip_text` builds them in code (`chip` field of `managers list --json`). No tracker, freelance, work or done chips; never the word owner.
- Background runs: env `KAI_ROOM_NO_ACTIVATE=1` stops the room taking focus. `KAI_ROOM_HIDDEN=1` keeps the window ordered out (launch, URL links, reopen). Automated tests must set both.
- Test-only env: `KAI_STUB_BIN` (dir with stub gh/wezterm/brew), `KAI_STUB_MODEL=1` + `KAI_STUB_REPLIES`, `KAI_CALL_LOG` + `KAI_CALL_CAP` (count and cap model calls).

## Standing constraints (set 2026-11-12, Suprasidh)

- **Kai is his hands.** An explicit order ("push X", "update X", "open X") gets done after at most one confirmation. Never answer an order with "I can't". Safety lives in preflight checks, not refusals.
- **Work = EEN only** (`videosearch`, `eagle-eye-networks`). blue-ocean, emergein-ainvcf-app, yt-automator-2-0 are freelance and done; Vyoma is the only active freelance. Kai never volunteers freelance topics. yt-automator-2-0 is now an active hobby "AI channel tool".
- **Parallel agents must not share a git worktree.** On 2026-11-12 two agents switched branches under each other. Use `isolation: "worktree"` or run one at a time.
- **Testers must not take focus.** Set `KAI_ROOM_NO_ACTIVATE=1` and `KAI_ROOM_HIDDEN=1`, run on a brain copy with `KAI_*` overrides, and check real file mtimes after.
- **Terminal:** he uses WezTerm, not iTerm. Where terminals are used: `~/brain/kai/terminal-usage.md`. Port spec (not built): `docs/kai/terminal-port-spec.md`; needs his yes before editing `~/.claude/settings.json` hooks (`cc-status`).
- Autonomy now: small reversible doubts take their default at the deadline (undoable); big items always wait. At most 3 unasked pings a night, none while the room is open.

## Kai voice hands (built 2026-11-18)

- `agentic hands -- "<text>"`: one model call (`HANDS_FAST` cheap, escalates once to `HANDS_SMART`) returns up to 5 steps. `--dry-run` runs nothing. Specs: `docs/superpowers/specs/2026-11-17-kai-voice-hands-design.md`, `2026-11-18-kai-whatsapp-design.md`.
- Code: `hands.py` (prompt, validation, banner), `hands_tools.py` (tools, allowlists), `hands_store.py` (pending 120 s, aliases), `hands_whatsapp.py`.
- Tests never touch real apps: autouse guards block `open`, `osascript`, subprocess. Keep it so.
- WhatsApp: two steps. `whatsapp_send` only prepares; the Send button (or a spoken yes) sends. The model never supplies the number. Logs hold name and length only.
- Names come from WhatsApp's own `ContactsV2.sqlite` (read-only, 4 ms), else Mac Contacts (18 s).
- Rule: probe an app for a CLI, local DB or URL scheme before UI scripting.
- Model call fails after 20 s (`CLAUDE_CLI_TIMEOUT_S`). Offline gives "No internet".
- Tools added 2026-11-18: plate, add_task, next_event, add_event, mac_control, run_shortcut, timer, reminder, find_file, note_to_kai (saves feedback to `~/brain/kai/notes_to_kai.md`). Specs: `2026-11-18-kai-hands-v3-design.md`, `-kai-jarvis-roadmap.md`, `-kai-human-test-report.md`; re-run cases: `scripts/hands_human_cases.json`.
- Log: `hands_log.jsonl` rows with `kind:"result"` (schema 2): tools, args, results, ms, outcome. WhatsApp text is redacted.
- WhatsApp: presses the Send button first, Return as fallback; checks `ChatStorage.sqlite` for the message. Needs Full Disk Access for DictationAgent. Mac Contacts fallback is off (`HANDS_CONTACTS_FALLBACK=1` turns it on).
- A Claude request that pushes, deletes, sends, deploys or pays is held until a spoken yes.
- Run the tests with `scripts/safe_pytest.sh` (caps: 2 GB memory, 300 s). On 2026-11-18 a runaway test grew to 26 GB; Activity Monitor showed it under WezTerm, because everything started from a terminal window is counted under that app.

## Kai phone link (block 1a + wake hook, 2026-11-19)

- Relay: Cloudflare Worker `agentic-phone-relay` at `https://agentic-phone-relay.suprasidh-das.workers.dev` (personal account, free plan). Code: `phone/relay/`; deploy with `npx wrangler deploy` there. `PHONE_RELAY_URL` is in `.env`.
- Mac side: `phone_link.py`, CLI `agentic phone pair|status|drain|revoke`. Spec: `docs/superpowers/specs/2026-11-19-kai-phone-app.md`.
- `agentd` (`PhoneScheduler`) drains every 10 s and 15 s and 45 s after wake. Zero LLM. Log lines only on messages or error changes.
- One drain at a time: a file lock (`drain.lock`) stops duplicate pongs. Relay calls use the pair file's relay, not env.
- Stand-in phone: `scripts/fake_phone.py`, state in `~/.config/agentic-os/fake_phone`. Log: `~/brain/kai/phone_log.jsonl`.
- Phone tests (`tests/phone/`) start `wrangler dev`; about 4 min.
- Block 2/3: phone `command` runs `agentic hands` with `HANDS_SOURCE=phone`. Code refuses `whatsapp_send`, `confirm`, `claude_in_wezterm` from the phone (needs block 4 signed taps). Reply carries `say` (hands' `PHONE_SAY:` last line).
- Relay `GET /listen` is a hibernating WebSocket: one Mac listener per pair, single-use 60 s signature. A phone send nudges `{"t":"new"}`; `agentd` drains at once.
- Android: speech engines only via `Voice.kt` (swap point). Gradle daemon is off (memory). R8 needs ML Kit keep rules.
- Remote Control (official Claude sessions on the phone) is off while `ANTHROPIC_BASE_URL` points at the rolling-context proxy.
- After any Mac-side phone code change, restart the daemon before a phone test: `launchctl kickstart -k gui/$(id -u)/com.suprasidh.agentd`. A stale daemon ignores new message types (found 2026-11-20).
- `agentd` runs under launchd with a short PATH; call tools by full path or search the usual install folders (wezterm lives in /opt/homebrew/bin).
- Under launchd, reading WhatsApp's Group Container needs macOS access granted to the real Python (`~/.local/share/uv/python/cpython-3.12.13-*/bin/python3.12`). Symptom: `contacts_error: unable to open database file`. A terminal works anyway, so test with a `launchctl submit` job. A uv Python upgrade changes the path and drops the grant (2026-11-22).
- Phone live tests (adb): check `mCurrentFocus` is `kai.phone` before every tap (a WhatsApp banner once took a tap). Use throwaway WezTerm panes, never this chat's pane unless he asks. He may press Enter in a new tab; `/model` + Enter changes his global default model in `~/.claude/settings.json` (restore `opus`). The phone locks in minutes; ask him to unlock.

## Arc scripting facts (learned 2026-11-20)
- Never address "front window" or "active tab": an incognito window may be in front. Find a new window by the id it did not have before.
- Arc cannot keep a window in an AppleScript variable; look windows up by index each time.
- Closed incognito windows stay listed with 0 tabs and cannot be closed by script.
- Closing a pinned or Top App tab by script can unpin it. Never close tabs Kai did not open.
- A new tab shows no address for about 4 s. Effect checks run in a detached child (`DETACH_VERIFY`).
- Incognito tabs are readable via `URL of every tab of every window`.

## Kai working rules (set 2026-11-22)
- Post at most 5 decisions in chat with price and default. He does not read specs.
- Check speed: run tests for changed files while building, the full suite once before commit, the eval only when prompt or tool choice changes. Full suite: `SAFE_PYTEST_SECONDS=1500 scripts/safe_pytest.sh -q`.
- Eval noise is 2 to 3 of 108 cases. A regression means a case fails in 2 of 2 runs after passing before.
- A confirm question uses waiting_tool `confirm`, never the tool that prepared it.
- A saved payload survives any follow-up question.
- Phone WhatsApp sends only on a signed tap with a matching card id.
- Restart agentd after Mac phone-code changes. The phone app needs USB (`adb devices`). Build it with `JAVA_HOME=/opt/homebrew/opt/openjdk@17`.
- Known failure: test_dispatch `normal_dev_tools` (sandbox blocks the venv).
- Contact nicknames live in `~/brain/kai/hands_aliases.json`.

## Stage 2 and audit constraints (2026-11-23)
- `agentic hands` runs no `git` or subprocess in `finish()`. The version comes from env `AGENTD_CODE_VERSION` or `agentd_version.json`. `tests/test_hands_phone.py` guards this.
- RULES in `hands.py` quote no eval phrase. Never edit old eval cases; add new ones as new ids. One eval run varies by about 3 cases.
- A warm `claude` process answers one command, then a fresh one starts in the background. The pool is keyed by system prompt, at most 2.
- Phone alerts: 3 fixed texts, secret topic in `.env` (never print it), 6 an hour. Loud on media even with headphones: his choice.
- Only `Voice.kt` names Android speech engines.
- A bare did-you-mean "yes" is not private; WhatsApp tools and `remember_name` are.
- The full suite takes about 8.5 min: run it once before a commit. Build the phone with `JAVA_HOME=/opt/homebrew/opt/openjdk@17`.

## Live-trial lessons (2026-11-26)

- Tests are isolated from the real brain (`tests/conftest.py` sets AGENTIC_BRAIN and AGENTIC_STATE to tmp; a guard raises on writes under real `~/brain`). A test once drained real phone state and swallowed a live card.
- `git rev-list --exclude=<branch> --branches`: the pattern is relative to refs/heads. A `refs/heads/` prefix matches nothing, so commit counts read 0.
- The build sandbox must allow Claude Code's `/private/tmp/claude-<hex>-cwd` file. Without it every Bash call exits 1 and the build says "Bash is denied".
- NEEDS_COMMAND is a list of simple steps joined by `&&` only. Each step is validated, nothing runs through a shell, one signed Approve runs the stored list.
- A card marked issued but never sent is invisible. Check `phone_log.jsonl` for a `sent` row with `confirm`. To reissue, remove the card id from `~/brain/kai/builds/cards.json`.
- `wrangler`/`workerd` processes that are days old are his dev relay, not ours.

## Kai build route (2026-11-26)
- Phone and Mac builds use one runner and one sandbox (no network; writes inside the worktree only). Mac typed route: `agentic hands "..."`, then "yes, start it" (build_start) and "yes, approve that command" (build_approve). Phone needs a card tap for both.
- Build request text is 200 characters at most. Put details in a spec file and name its path.
- Python test steps use `python -m pytest <file>` with the project's own .venv, read-only (`project_python_read_rules`). Never ask for `uv`, scripts or venv paths. Use `node <file>`, never `node --test`.
- A failed job blocks new builds for its project. Close it (status stopped) by hand until a close tool exists.
- Never run adb with the phone unplugged. Tap coordinates: screenshot is 900x2000, real screen 1260x2800 (multiply by 1.4).

## Live-run constraints (2026-11-28)
- agentd runs under launchd with PATH `/usr/bin:/bin:/usr/sbin:/sbin`. Homebrew tools (adb, terminal-notifier) fail unless the code adds `/opt/homebrew/bin` (`hands_tools.ensure_tool_path`, `mac_gradle._adb`). Restart agentd after Mac phone code changes: `launchctl kickstart -k gui/$(id -u)/com.suprasidh.agentd`.
- Every `claude` run goes through two local proxies: rolling-context `:5588`, then headroom `:8787`. If either is down, builds fail at $0 with ECONNREFUSED or 502. Start: `bash ~/.rolling-context/hooks/start-proxy.sh`, then `headroom proxy --intercept-tool-results --memory`.
- A build worktree lacks `phone/android/app/libs/*.aar`, `app/src/main/assets/vits-piper*` and `local.properties`. Copy them from main before any Gradle run, or Gradle times out downloading.
- Kai's Mac route cannot answer a build question. Call `builds.answer_question(brain, project, job_id, text)` from `.venv` Python instead. Builds that ask to run Gradle or install an APK get "No, I do that" and one final answer.
- Run phone Python tests from the main checkout. The same tests run from a worktree path fail on shared state.
- A new APK needs `app/libs`, then `./gradlew assembleDebug`, then `adb install -r` (pairing survives). Phone must be unlocked to see it.
