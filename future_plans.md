# future_plans

Parked ideas — nothing here blocks v1. Promote deliberately, one at a time.

## From the approved spec

- **Free-slot nudge** (phase-2 toggle, designed in): calendar gap ≥45min during work hours + open freelance tasks → notification. Pure rules, no LLM cost. Context: interning at one company + freelancing for two; free slots at work are when freelance work should surface.
- ~~**Kai 2.0 absorption:** port Spotify control, audio, iTerm2 integration from `~/Kai 2.0` once the core is stable.~~ Done 2026-08-20 (`46e88eb`) — Spotify/iTerm ported and wired into `actions.py`, legacy audio/STT/TTS ported inert behind a `voice-legacy` extra. Memory DB reviewed and deliberately NOT migrated (pure voice-test transcripts, no durable facts); `~/Kai 2.0` archived to `~/_archive/kai-2.0-2026-08-20.zip` and deleted.
- **Calendar write:** create/edit events (v1 is read-only EventKit).
- **Provider swap:** work Anthropic key dies 2026-07-31 → switch primary to Gemini key, third-party (free NVIDIA OpenAI-compatible endpoint) as fallback. Adapter interface already designed for this.
- **`claude -p` subscription backend:** headless Claude Code on the surviving subscription accounts as a zero-marginal-cost LLM backend behind the same adapter interface.

## From landscape research (2026-07-03)

- **Phone capture via Telegram bot** — [smixs/agent-second-brain](https://github.com/smixs/agent-second-brain) pipes Telegram voice notes → typed, linked markdown in an Obsidian vault. A capture channel for when away from the Mac; adds an always-on network surface, so post-v1.
- **Long-lived tmux Claude Code session as backend** — same repo's trick for running 24/7 on a flat subscription instead of metered tokens. Variant of the `claude -p` idea above.
- **[coleam00/second-brain-starter](https://github.com/coleam00/second-brain-starter)** — Claude Code skill that generates a personalized second-brain PRD (markdown + Python scripts + Obsidian, same philosophy as this project). Skim for feature ideas when planning phase 2.
- **Obsidian Tasks plugin syntax compat** — `~/brain/` opens as an Obsidian vault; emitting Obsidian-Tasks-compatible due-date syntax would make tasks queryable in Obsidian for free. Decide whether to switch `!YYYY-MM-DD` → Obsidian syntax or support both in the parser.
- **Vault-level agent rules file** (`agents.md` pattern) — one file in `~/brain/` governing how *any* agent processes the vault. Partially covered by brain README conventions; formalize if more agents start touching the brain.
- **Raycast extension as alternate frontend** — same brain I/O core exposed as a Raycast command instead of / alongside the menu-bar panel.

## Parked during board-UI brainstorming (2026-07-06)

- **Voice input** — user wants to *talk* to the panel in natural language, not just type. Deferred from the board-UI phase to keep it shippable. Interim: macOS system dictation (fn-fn) types into the native input field at zero code/RAM cost — verify it works in the panel during the board smoke test. Real version likely Apple Speech framework (on-device, no heavy deps); needs its own brainstorm (push-to-talk vs wake word, where transcription happens, RAM check).

## B1 follow-ups (2026-07-06, from reviews — all triaged non-blocking at merge)

- **Harden `select_matches` against empty needle** — an empty/whitespace `title` from the model matches every event; on a single-event day that proposes mutating it. Mitigated today by the confirm strip showing the real event label before any write. One-line fix: reject empty needle with ValueError + test.
- **Panel `_execute_pending` lacks a `_chat_gen` staleness guard** — a slow confirm completing after close→reopen paints its result overlay onto the new session's board. Cosmetic only (doesn't touch pending_actions; the mutation was user-authorized).
- **CLI `agentic chat` proposals dead-end** — edits print `proposed: …` but the CLI has no confirm wiring. Panel is the intended surface; add CLI confirm only if CLI chat gets real use.
- **`distill.py` day-header check is substring, not line-anchored** — a bullet containing literal `## YYYY-MM-DD` would false-positive. Negligible likelihood; line-anchor if touched again.
- **`_update_changes` proposal text shows raw datetime strings** — valid/readable, but could format like the executed-result messages do.
- **Deprecated `requestAccessToEntityType_` still in the READ path** (`calendar_source.py`) — write path now uses modern `requestFullAccessToEventsWithCompletion_`; migrate reads to match (known ledger item since Phase 3).

## Parked during testing round (2026-07-15)

- **Panel "thinking" indicator for slow provider fallback** — `PROVIDER_ORDER` is
  anthropic-first for now (fast), but after the work key dies 2026-07-31 anthropic
  can't stay primary, and the slow-fallback problem returns (NIM nemotron 14-30s vs
  Anthropic's ~5s). A visible "thinking…" state in the panel during a slow provider
  call would fix the actual user pain (closing the panel out of frustration) without
  needing a faster fallback. Revisit alongside the post-Jul-31 `PROVIDER_ORDER` swap.

## Parked during live board testing (2026-07-07)

**Both items below are now resolved — kept here as a dated record, not open work.**

- ~~No chat action edits project state files~~ — closed 2026-07-07 evening via `complete_project_action` (registered in `actions.py`, wired into `chat.py`'s system prompt, `maybe_commit` widened to cover `projects/`; commits `e2e8390`, `0bad202`, `6751704`). Executes immediately (like `save_fact`/`add_task`) rather than through a confirm strip — no confirm-policy variant was needed in practice.
- ~~Distillation silently produces nothing when it should~~ — closed 2026-07-07 via a `distill_status.json` breadcrumb in `state_dir()` recording every outcome (`written`/`no_exchange`/`empty`/`no_bullets`/`error: ...`), so a silent no-write is now diagnosable instead of indistinguishable from "never ran."

## Parked during Phase 5 planning (2026-07-04)

- **UI polish** — user wants the panel/menu-bar UI itself improved in some later phase (not Phase 5, which is scheduler/notifications/launchd only). No specifics given yet; revisit and ask what "improved" means when we get there.
- **Auto-scheduling layer** — user wants an intelligent layer that actively slots open tasks into the calendar/day for them, not just the passive Phase 5 digest (which only reports state, doesn't decide anything). Likely builds on the already-parked "free-slot nudge" idea above, but goes further — deciding *which* task goes in *which* slot, not just nudging that a slot exists. Needs its own brainstorming pass: does it write calendar events (currently v1 is read-only EventKit, also parked above), just suggest via notification, or something else? Probably an LLM-backed decision (uses the chat/provider-chain infra from Phase 4) rather than pure rules like the free-slot nudge.

## Parked during B2 pause (2026-07-08)

- **Futuristic visualization** — user wants some kind of forward-looking visual treatment, no specifics given yet. Likely related to the existing "UI polish" idea above and/or the Board UI (WKWebView timeline). Revisit and ask what "futuristic" means concretely (visual style? new view, e.g. 3D/timeline-graph? animation?) before brainstorming.
- **B2 auto-scheduling** — design paused mid-flow at user's request, not rejected. Section 1 (data flow) is drafted and grounded against real code — see `BUILD_PLAN.md` item 12 for the current state to resume from.

## Explicitly rejected (don't revisit without new evidence)

- Electron/Tauri shell, local LLM (Ollama), vector DB — all blow or threaten the RAM budget for zero v1 benefit.
- Per-mutation git commits — floods brain history; debounced commits instead.

## Kai ability ideas (2026-07-12, mid-Phase-1 ideation — user asked "what other useful abilities")

Already staged by the spec (no new decisions needed): Phase 2 journal writing; Phase 3 dispatches (visible iTerm executor); Phase 5 = B2 auto-scheduling (decisions locked).

New, cheap, ambient-ethos (candidate noticer sentinels, brainstorm after Task 10):
- Masters watcher: sentinel over ~/Masters 27/ + @masters-tagged tasks -> deadlines in briefs/urgent pings. User asked for this explicitly 2026-07-12 ("she shd look at masters n stuff").
- Stale-project resurrection: sentinel for project file untouched N days -> un-forgets Vyoma/boardom (kai-vision line made real).
- Morning brief: second window on the same brief pipeline ("here is your day").

Bigger, needs real brainstorm: inbox/calendar triage in brief (needs Gmail path in daemon, heavy); evidence-based arguing in chat (persona + context-pack work, do after Phase 2 journal exists).
- Brief cache-poisoning workaround idea (2026-07-12 smoke finding): gateway quirk #2 replays a bad first cheap-tier answer for the identical brief prompt all day (confirmed live: 2x no_bullets on same text, nonce-d probe got 3/3 bullets). Possible fix: cache-busting nonce/timestamp line in brief prompt. NOT coded — resolves anyway via Task 2 provider swap; decide only if swap slips.

## Kai persona character sketch (2026-07-13, from v5 mockup rounds — user-approved direction: sassy ✓ accountable ✓, wants MORE character)
Voice pillars for the persona-layer session (deferred, run after visual spec approval):
- Counts everything, exactly ("six days idle and counting") — receipts, never vague.
- Running grudges as bits: the creds rotation, Masters 27 idleness. Warm, never mean; always on his side.
- Night-owl solidarity — knows the 21:30 block, jokes about 2am ideas.
- Machine inner life played straight: "86MB, all grudges intact", "I watched your calendar breathe."
- Initiates unprompted (mockup: 40s idle nudge) — she starts conversations, doesn't wait.
- Never corporate. No "how may I assist". Teases about his forgetfulness; her whole identity is that she doesn't forget.

## Idea (ask before building): Kai audio voice via macOS AVSpeechSynthesizer (pyobjc, zero new deps) — she could literally speak briefs/nudges. User asked "when do we set up personality" and noted she's text-only.

## Practicality/delight design pass (2026-08-20, Fable, post-trust-fixes) — user said "look into this later," not building now

Baseline this pass assumes: never-silent reply floor, same-day session resume, durable directives, sphere grouping, `list_events`/`delete_events`, Kai rebrand + right-edge panel anchor, Spotify/iTerm/legacy-voice port — all live (`46e88eb`/`13e6d95`).

**Voice verdict — don't build full push-to-talk next; supersedes/refines the parked "UI polish" (2026-07-04) and AVSpeechSynthesizer idea above.** Reasoning: he's keyboard-resident all session, typing into the panel is already faster than talking for every interaction Kai supports; the `2026-08-19-kai-voice-design.md` spec's risk (TCC-under-launchd, multi-night SDD build) is front-loaded on the *input* half, while the "she talks" delight is entirely on the cheaper *output* half. Recommendation if he wants voice at all: ship a **speak-out-only probe** first (TTS via the helper design or plain `AVSpeechSynthesizer`), leave full PTT parked (spec stays valid, un-invalidated) unless he genuinely misses talking back after using speak-out for a couple weeks. **His call, not a build decision** — the voice spec recorded PTT as a fixed requirement.

**Visual verdict — cherry-pick `kai-panel-v6.html`'s interaction ideas, reject its rendering layer.** Worth building: defer chips on task rows (roll to today/tmrw/sat — no such action exists yet, called out as the single best idea in the mockup), a week strip + tomorrow peek (today costs an LLM round-trip via `list_events` just to see tomorrow), an overdue count badge, a persistent project "Manage" visibility toggle (16 projects currently all render at once). Not worth it: v6's full-viewport particle field (re-solves the already-shipped, already-approved aurora shader in `aurora_render.py` for churn, no practicality gain), a second task-input box (redundant with the existing `!date @client #tag` capture), and the full-viewport premise itself (the shipped anchored-dropdown shape is the right one for fast summon/dismiss).

**New practicality gap, post-trust-fixes**: Kai can report on projects but can't act at the project grain — no verb to resume a project (cd + reopen brain notes + re-read next actions is still fully manual), no way to route a note to a specific project instead of the flat inbox, no low-friction path for the end-of-work-block project-file update his own CLAUDE.md already mandates (Kai has all the pieces, no composing verb). Also flagged as unaudited: whether the provider fallback chain is now silently slow, since the work Anthropic key died 2026-07-31 and `PROVIDER_ORDER` was never revisited after — connects to the "Provider swap" line item elsewhere in this doc.

**Build order recommended, when he picks this up:**
1. ~~Provider latency audit~~ Done 2026-08-23 (`de70ce1`) — anthropic and gemini statistically indistinguishable on latency (median ~0.9-1.6s each), openai_compat/NIM stays the clear slow outlier (median 8-14s). PROVIDER_ORDER left unchanged: already optimal. Surfaced a stale premise — the "work key died Jul 31" assumption behind this item wasn't true as of the audit date; the anthropic key is live.
2. ~~Panel practicality port from v6~~ Done 2026-08-23 (`68457ac`) — defer chips (today/tmrw/sat) on overdue + due-today rows, week strip + tomorrow peek in the schedule column, overdue count badge, project Manage visibility toggle persisted to `state_dir()/project_visibility.json`. Verified live via agent-browser screenshots + direct JS invocation of the new message handlers. 51 new tests.
3. ~~Project verbs~~ Done 2026-08-23 (`7d50394`) — `resume_project` / `append_project_note` / `log_project` registered in `actions.py`, all immediate. 30 new tests.
4. ~~Voice speak-out probe (TTS only)~~ **DECIDED 2026-08-23: no.** User holds for full push-to-talk per the original 2026-08-19 voice spec (`docs/superpowers/specs/2026-08-19-kai-voice-design.md`) — do not build a staged TTS-only probe as an intermediate step. That spec is the one to execute when voice is picked up.
5. "Dispatch v2" (Kai runs an overnight fix autonomously) — **DECIDED 2026-08-23: yes, worth pursuing** ("we need to expand kai"). Not yet scoped or spec'd — needs a real brainstorming session before any code, given the autonomy/directory-access security surface (see the older Phase 3 dispatcher sketch elsewhere in this file's history / the brain note for the shape: hard-coded directory allowlist denying work/EEN dirs, iTerm-spawned sessions, a watcher polling session state, "done" only ever closed by explicit user say-so, never auto-inferred). Next step is a brainstorming session, not a plan or code yet.

Explicit decisions reserved for user: (a) ~~voice at all~~ DECIDED — hold for full PTT; (b) ~~confirm aurora shader stays, v6 particle field retired~~ DECIDED — aurora stays (see rationale below); (c) ~~whether dispatch v2 is worth a future brainstorm~~ DECIDED — yes, brainstorm it. All three resolved 2026-08-23.

**(b) rationale for aurora staying**: the original design-pass verdict (2026-08-20) was to reject v6's full-viewport particle-field background — it re-solves the already-shipped, already-approved aurora shader for churn with no practicality gain, while v6's genuinely good ideas (defer chips, week strip, overdue badge, Manage toggle) were already the ones cherry-picked and built in the 2026-08-23 pass above. User deferred to that recommendation directly ("if u say aurora works better, then sure").

## Jev-style decision layer for gating judgments (2026-09-15, deferred — no self-host option yet)

- **Jev** (TypeSafe AI, launched 2026-09-15) is a new model category: a fast, cheap, non-autoregressive classifier that answers typed yes/no/score/choice questions in 70-500ms instead of routing every small judgment through a full LLM call. Good architectural fit for Kai's constant stream of cheap gating decisions ("is this worth interrupting him for," "does this fit today's plan," "is this the same task he mentioned last week") — a Jev-style decision layer instead of full LLM calls for those judgments would keep Kai fast/cheap/ambient.
- **Blocker:** hosted-API-only from a brand-new company, no self-host option, no disclosed weights/architecture — a dependency risk for something meant to be low-maintenance/ambient.
- **Decision:** wait for a credible FOSS/self-hostable equivalent (OpenJev, Laya, kev, decider, or similar clones seen circulating shortly after launch — none evaluated/verified as production-ready yet) before integrating, then revisit. Do not integrate hosted Jev now.

## Voice hands, not built (2026-11-18)

- Replay a log of past model answers as a cache (needs a yes; respects no-rule-routing).
- Shortcuts-based WhatsApp send (no Return keypress; safer if he switches apps).
- Peekaboo as a fallback for apps with no script hooks; time it first.
- Stream the first clause while he speaks (saves under 1 s; skip).
- Read unread WhatsApp aloud; group chats; photos.
- Few-shot examples from `hands_log.jsonl` in the prompt.
- Revisit CLI-Anything only for open-source apps (GIMP, OBS, LibreOffice).
- Whisper on the Mac for phone speech: record on phone, send through relay, transcribe on Mac. Also name hints (Sonora, Discover Weekly). Parked 2026-11-20.
- Pick a new voice for Kai (Android TTS muted 2026-11-20). One line in Voice.kt swaps it.

## Block 4b: type into Antigravity sessions (feasibility checked 2026-11-20, not built)
- TIOCSTI (inject keys into a tty) fails with "Permission denied" on this Mac. Rejected.
- Route: a tiny Antigravity extension (JS, ~60 lines, in `~/.antigravity/extensions`). It listens on a unix socket (mode 0600). On a request it finds the terminal whose shell pid is an ancestor of the target `claude` pid and calls `terminal.sendText`. Reading stays on the transcript reader.
- Mac side reuses the existing guards: tap rule for keys, work filter for text, log with 200-char cut.
- Needs his yes: it installs an extension into his work IDE. Cost estimate 150k to 200k tokens.

## Phone Sessions: bugs found in the first live test (2026-11-20)
1. Same session listed twice (WezTerm pane row plus read-only transcript row). Pane to transcript match uses cwd and fails. Fix: match with pane_id and session_id from claude_events.jsonl.
2. Pane rows show a status-bar line as "last". Show the last Claude message instead (use the matched transcript).
3. Symbols such as the double arrow render as empty boxes on the phone. Swap them for plain characters before sending.
4. Detail screen: the Reply box is half hidden by the keyboard. Make the page scroll or shrink above the keyboard.
5. "Mac did not answer" stayed on the list screen from an old poll after I left the detail screen. Clear it on the next success.
6. Esc once does not clear typed text in Claude's box. Consider a "clear line" button.
7. Not tested live: Mic and speech, a real permission prompt (auto mode skips them), the lock window reprompt, work-pane filter on a real work pane.
- Trust-folder menu (and similar arrow-only menus) ignore the 1/2/3 keys: the phone has no Up/Down buttons, so it cannot answer them. Add Up and Down buttons to the detail screen (tap rule applies). Found 2026-11-20.

- 2026-11-22 Kai: give the model what is playing now (Sonora state, browser video state) so "skip this" / "stop" resolve without trigger words. Cost today: +1.5 s per command if read serially (0.6 s tabs, 0.9 s Sonora); needs a cached or parallel read. Eval case a22.
- 2026-11-22 Tests: phone/relay tests leave orphan `wrangler dev` servers (ppid 1) when safe_pytest kills a run at its time cap; found 2 alive 13 h and 38 h. Fix: safe_pytest kills the whole process group.

## Next after stage 2 (2026-11-22, his order)
- Stage 3: phone app UI redesign. "once functionality is set, ui next, pretier ui will make me wanna use it too".
- Masters watcher (July idea): parked. He does Masters work in the Claude desktop app; Claude Code data on it is stale.
- 2026-11-22 Kai: an `unsure` ("did you mean X?") reply while a WhatsApp payload is pending still replaces the saved message. Carry it inside the unsure payload.
