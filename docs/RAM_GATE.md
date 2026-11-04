# RAM Gate — pyobjc skeleton measurement

Date: 2026-07-03
Hardware: M3 MacBook Pro, macOS (Darwin 25.5.0), single built-in display
Skeleton: spike/ram_skeleton.py (NSStatusItem + NSPanel, pyobjc-framework-cocoa 12.2.1, Python 3.14.6)

| Sample | Uptime | RSS |
|---|---|---|
| baseline | ~1 min (13:58) | 110.5 MB |
| idle 1 | ~5 min (14:03) | 41.6 MB |
| idle 2 | ~13 min (14:10) | 42.2 MB |
| idle 3 (30/35/40-min planned) | — | not captured — sampler's `sleep` stalled when the Mac slept over lunch; process ran ~2h total without incident |

RSS *drops* after launch: macOS compresses the idle process's dirty pages. Steady-state idle ≈ **42 MB**, ~7× under the 300 MB threshold and ~35× under the 1.5 GB machine budget.

**Verdict: GO** — proceed with pyobjc single-daemon architecture (Approach A) for Phase 2.

## Click-test (spike v2 → v3)

v2 (anchored under status item, `NSStatusWindowLevel`, `CanJoinAllSpaces|FullScreenAuxiliary`) still failed: clicks registered (confirmed via debug logging — `togglePanel_` fired, computed on-screen origin correctly) but the panel never visibly appeared.

**Root cause:** `NSPanel.hidesOnDeactivate` defaults to `YES` (unlike `NSWindow`, which defaults to `NO`). This app runs with `NSApplicationActivationPolicyAccessory` and no real `.app` bundle, so `activateIgnoringOtherApps_` doesn't durably hold app activation — the panel opened and then immediately hid itself as if the app had deactivated, indistinguishable from "nothing happens."

**Fix (spike v3):** explicit `self.panel.setHidesOnDeactivate_(False)` after creating the panel. Re-tested: panel now drops down correctly anchored under ⊙, stays open, toggles closed on second click.

| Sample | State | RSS |
|---|---|---|
| v3 launch | ~10s | 70.8 MB |
| v3 post-toggle (panel open) | ~2 min, after repeated clicks | 55.7 MB |

Confirms the fix adds no meaningful memory cost — still ~13× under the 300 MB threshold.

**Verdict: GO, click-test passed.** Phase 2 must carry the `setHidesOnDeactivate_(False)` line — this is not optional boilerplate, it's the fix for a real bug.

## Other follow-ups for Phase 2
- Wall-clock timers stall across system sleep — Phase 2's digest scheduler must schedule against wall-clock time on wake (compare dates on each timer tick), not rely on elapsed sleep().

## Phase 2 full-app measurement

Full `agentd` (status item + Carbon hotkey + capture panel) measured post-launch: **108.3 MB** (110912 KB RSS, pid running for a few minutes with one capture cycle).

Manual smoke checklist (docs/superpowers/plans/2026-07-03-phase2-menubar-hotkey-panel.md, Task 5): all 9 steps **pass**, including panel-over-fullscreen (step 9) and Tab-does-not-submit (step 8).

One bug found and fixed during the checklist: `parse_capture` (`src/agentic_os/parser.py`) stripped the leading `!` for the ISO-date branch (`!YYYY-MM-DD`) but not for the relative-date branches (`!today`, `!tomorrow`, `!<weekday>`), leaving a stray `!` in the saved task text. Fixed with a regression test (`tests/test_parser.py::test_bang_prefixed_relative_dates_strip_the_bang`); re-ran the checklist from step 5 after the fix and confirmed a clean save (`- [ ] agentd smoke test !2026-07-03`, no stray `!`). 51/51 tests pass.

**Verdict:** GO — Phase 2 complete, well under the 200 MB gate.

## Phase 3 EventKit smoke test

`agentic plate` manual smoke checklist (docs/superpowers/plans/2026-07-03-phase3-plate-eventkit.md, Task 5):

- Step 1 (first run, permission dialog) — **pass**: dialog appeared, user clicked Allow.
- Step 2 (second run, no dialog) — **pass**.
- Step 3 (events from all 3 Google accounts) — **not verified**: the user had zero real Calendar.app events scheduled today. The one item expected to be a calendar event turned out to be a macOS **Reminder** ("Epic Games Store Check", list "Reminders"), which `calendar_source.py` correctly excludes — it queries only `EKEntityTypeEvent`, not `EKEntityTypeReminder`. `Calendar: (none)` is therefore correct output, not a bug. The multi-account query logic itself (`predicateForEventsWithStartDate_endDate_calendars_` with `calendars=None`, per-event `calendar_name` from `e.calendar().title()`) was verified by code review in Task 3, but has not been exercised end-to-end against a real event from all three accounts. Follow-up: re-run this specific check next time a real event exists on each account, or add one temporarily.
- Step 4 (overdue/due-today tasks appear in correct sections) — **pass**: added a real overdue task and a real due-today task, both appeared correctly classified, then cleaned up (marked done).
- Step 5 (project next-actions match `~/brain/projects/*.md`) — **pass**: real project data (agentic-os, eagle-eye-networks, pokemon-tcg, yt-automator) appeared correctly under "Project next actions".
- Step 6 (cleanup) — **pass**, with a caveat: the CLI's automation permission (TCC) is bound to the specific process/terminal that requested it. Commands run through a non-interactive helper shell (a separate TCC identity from the user's own terminal) saw `Calendar: (none)` even after the user granted access in their terminal — not a bug, just a reminder that manual EventKit smoke tests must be run from the same terminal app each time.

**Testing note (not a code bug):** zsh performs `!`-history expansion on unquoted-looking patterns even inside single quotes for certain strings (e.g. `!2026-07-01`), which can silently mangle a shell argument before it ever reaches `agentic add`. One test-add during this checklist was corrupted this way (`test overdue task echo7-01`) and was cleaned up via `agentic done`. Real usage isn't affected — this only bit ad-hoc one-off shell testing, not the app's hotkey capture panel (which doesn't go through a shell).

No RSS re-check this phase — `agentic plate` is a one-shot CLI call, not part of the long-lived `agentd` daemon (that wiring is Phase 4).

**Verdict:** GO — Phase 3 core logic (Tasks 1-4) fully tested and code-reviewed; manual smoke test confirms correct behavior for tasks, project actions, and the Reminders/Events distinction. Multi-account calendar display verified by code review only, not against a live multi-account event — tracked as a follow-up, not a blocker.

## Phase 4 chat + provider chain smoke test

Manual smoke checklist (docs/superpowers/plans/2026-07-03-phase4-chat-provider-chain.md, Task 10). Environment: `~/agentic-os/.env` with `PROVIDER_ORDER=anthropic` (Anthropic-only — no second provider key available this session), `ANTHROPIC_MODEL_CHEAP=claude-haiku-4-5`, `ANTHROPIC_MODEL_SMART=claude-sonnet-5` (see model-choice note below).

**CLI smoke checklist:**
- `agentic chat "what's on my plate today?"` — **pass**: real reply correctly referenced the actual overdue task, due-today section, calendar, and all 4 real project next-actions (agentic-os, eagle-eye-networks, pokemon-tcg, yt-automator) — context pack confirmed working end-to-end against the real brain.
- `agentic chat "add a task: call the dentist tomorrow #personal"` — **pass**: reply plus `-> added to personal: call the dentist (due 2026-07-05)` action line; confirmed via `agentic list personal` (`personal:8 call the dentist`).
- `agentic chat "remember that ..."` (save_fact) — **pass, with a caveat** (see below): confirmed `~/brain/memories/chat_facts.md` created with the correct fact line, then cleaned up.
- `agentic done personal 8` — **pass**: test task cleaned up.
- Provider fallback (primary key removed/invalid, second provider answers) — **not independently verified**: no Gemini/NVIDIA key was available this session. Already covered end-to-end by Task 5's automated `ProviderChain` tests (config-ordered fallback, last-error-wins, fake adapters). Follow-up tracked in `~/brain/projects/agentic-os.md` to re-test with a real second-provider key once available.

**Model-choice finding (not a code bug):** `claude-haiku-4-5` does not reliably execute the `save_fact` chat action — repeated attempts (including a retry with a deliberately benign, non-sensitive fact) produced a hallucinated reply claiming "the memory system is currently read-only" instead of emitting the `` ```actions `` block `chat.py`'s system prompt instructs it to. `add_task` worked correctly on Haiku in the same session. Swapping `ANTHROPIC_MODEL_SMART` to `claude-sonnet-5` (the tier `chat.py:57` actually calls for chat replies) fixed `save_fact` immediately and reliably, confirmed by re-running the exact same prompt that failed on Haiku. `.env` is left with `ANTHROPIC_MODEL_SMART=claude-sonnet-5` for this reason — higher cost per chat message than Haiku, but Haiku's instruction-following gap makes it unsuitable for the smart tier as currently prompted. Follow-up tracked to retest once a next-generation Haiku model is available.

**Panel smoke checklist:** not yet run — requires manual hotkey (⌥Space) and typed interaction with the live `agentd` panel on a real macOS session, which cannot be driven by an automated agent. Pending user verification of: panel resize/scrollable output view, `/plate` and `?`-chat dispatch, "thinking…" indicator appearing immediately for chat, panel staying responsive (non-blocking) during the network round-trip, and plain capture behavior remaining unchanged.

**Idle/peak RSS:** not yet re-measured — depends on the panel checklist session above (peak RSS must be sampled while `agentd`'s background chat thread is live). Pending user verification against the Phase 2 baseline (108.3 MB idle) and the spec's ~200 MB peak budget.

**Verdict:** PARTIAL GO — all CLI-drivable behavior (chat context pack, add_task, save_fact, cleanup) verified against the real brain with real network calls; provider fallback deferred (no second key, already unit-tested); panel checklist and RSS re-measurement still require manual user verification and are not yet complete.

## Phase 5 digest + launchd smoke test

Manual smoke checklist (docs/superpowers/plans/2026-07-04-phase5-digest-scheduler-notifications.md, Task 8). Tasks 1-7 (digest state persistence, wall-clock `should_fire`, `build_digest_text`, `send_notification`, `DigestScheduler` NSTimer wiring, launchd plist + install script) code-reviewed and merged, 128/128 tests passing.

- Digest fire with correct content (2026-07-06) — **pass**: `DIGEST_TIME` set ~2 min out, real `agentd` run, macOS notification banner appeared with text matching `agentic plate`'s real output.
- No double-fire same day (2026-07-06) — **pass**: `~/.config/agentic-os/digest_state.json` `last_fired` held today's date after the first fire; a second timer tick did not re-notify.
- Calendar-access-denied path (2026-07-06) — **attempted, inconclusive, deferred by user**: Calendar access was revoked in System Settings → Privacy & Security → Calendars and `agentd` restarted; a notification did fire, but `agentd`'s stdout was redirected to a log file for the test and Python block-buffers stdout when it isn't a TTY, so the `"calendar fetch failed, continuing without events"` print (`ui/scheduler.py:38`) never flushed before the process was killed — there's no log evidence either way on whether the notification actually omitted events (denied path working) or the revoke didn't apply to this process's TCC identity (open question, not resolved). Re-run with `PYTHONUNBUFFERED=1` (or check notification content directly) before relying on this path. Not a blocker for closing the phase — user explicitly deferred it.
- launchd auto-start (install/kill-respawn/re-login) — **not run, deferred by user**: per the phase 5 plan, this was always intended to run "right before actually relying on the LaunchAgent day-to-day," not as a phase-close gate.
- Idle RSS (2026-07-06, post-restart with scheduler + launchd code active) — **91.7 MB**, well under the 200 MB budget.

**Verdict:** GO (phase closed per user direction) — digest-fire and no-double-fire fully verified live; calendar-access-denied and launchd auto-start remain open manual follow-ups, tracked in `~/brain/projects/agentic-os.md`, not blocking phase closure.

## Board UI RAM gate + smoke test

RAM gate (2026-07-06, `scripts/spike_webview_ram.py` — standalone NSPanel + WKWebView with a representative board document, sampled once a minute for 30+ minutes idle):

- Spike main process: started ~68MB, settled to a flat **33.6MB** by minute 30 (macOS compacted idle memory).
- WebKit XPC helpers (separate launchd-spawned processes, not in the main RSS): initially ~77MB combined, reclaimed to **~17MB combined** at the 30-min mark (GPU 8.7MB, Networking 6.6MB, WebContent 1.8MB).
- Projection: agentd baseline 91.7MB idle + webview delta ≈ **~130MB total**, helpers under 20MB besides.

**Gate verdict: PASS** — proceeded with the WKWebView board (Tasks 4+). Pure-AppKit fallback not needed.

Build verification (all tasks, subagent-driven, 2026-07-06): 145/145 tests passing (128 baseline + 8 board-model + 9 renderer), `CapturePanel` import-time sanity check ok, every reviewer round documented in `.superpowers/sdd/progress.md`. One Important finding caught and fixed in review: a display race where a slow stale board rebuild (e.g. the chat "thinking…" overlay) could overwrite a newer render — fixed with a locked monotonic generation counter; stale payloads are dropped in `setBoardHTML_`.

Manual smoke checklist (user, on return):
- [ ] ⌥Space opens the panel; board renders with today's real events + tasks
- [ ] Free gaps visible between events; span covers 08:00–20:00 (stretched if needed)
- [ ] Clicking a task checkbox completes it in ~/brain and the board refreshes with a "completed: …" strip
- [ ] Plain capture adds a task and the board shows it immediately with a confirmation strip
- [ ] `?question` shows "thinking…" strip, then the reply strip; panel stays responsive throughout
- [ ] `/plate` refreshes the board
- [ ] Dark and light mode both look right (toggle system appearance)
- [ ] Panel still shows over a fullscreen app
- [ ] macOS dictation (fn-fn) types into the input field
- [ ] agentd idle RSS after 30 min with panel opened at least once: ≤200MB

## B1 smart-chat smoke test (run before calling B1 done)

Setup: `DEFAULT_CALENDAR=<name>` set in `.env`. Run the real app (`agentd` or
`.venv/bin/python -m agentic_os.ui.app`). First calendar write triggers the
full-access TCC prompt — grant it.

- [ ] ⌥Space → `?create a test event tomorrow 3pm called B1 smoke` → overlay says
      created, board (tomorrow) would show it, event visible in Calendar.app.
- [ ] Follow-up in same panel session: `?actually make it 4pm` → proposal strip
      appears (NOT executed), description names the event and 16:00.
- [ ] Click Confirm → overlay shows updated; Calendar.app shows 16:00.
      (History check: "it" resolved via conversation memory.)
- [ ] `?cancel the B1 smoke event` → proposal; type `yes` → deleted from Calendar.app.
- [ ] `yes` with nothing pending → captured as a plain note (inbox), not an error.
- [ ] Close panel (⌥Space), reopen → chat has no memory of the conversation
      (fresh session), and within ~a minute `~/brain/memories/chat_log.md` gains
      1-3 bullets under today's header.
- [ ] Revoke Full Calendar Access in System Settings → `?create another test event
      tomorrow` → overlay shows the System Settings message; board still renders.
- [ ] RSS after this session: `ps -o rss= -p <pid>` still well under 200MB.

## Kai Phase 1 heartbeat smoke test

Setup (2026-07-12): `uv run --extra ui agentd` (PID 9579), `KAI_BRIEF_WINDOW=00:00-23:59`
forced, log `/tmp/agentd-smoke.log`, branch kai-phase0-phase1 @ 432a256.

- [x] Heartbeat tick live — fresh `last_tick` advancing on 30-min cadence.
- [x] Corrupt `last_tick` self-repair proven live (garbage written, re-tick + rewrite <60s).
- [x] `uv run agentic canary` 2/2 PASS.
- [x] Noticer/loops roster real — 15 findings in `~/brain/kai/loops.md` incl. work-key sentinel.
- [x] Ambient brief ran inside forced window (15:54 tick): real `latest_brief.json` written
      (`last_brief: 2026-07-12`), bullet gate passed. (Earlier same-day no_bullets runs were
      gateway cache poisoning, not app behavior — see project CLAUDE.md.)
- [x] Urgent path: Calendar.app event created ~1h out ("Kai urgent-path smoke" 16:45) →
      next tick (15:54) sent notification, dedup key `event-kai-urgent-path-smoke: 2026-07-12`
      written to kai_state.json. No-repeat verified on following tick via per-day dedup state.
- [x] **RAM gate: RSS 88624KB (~86MB) at 15:52, ~31 min after launch — PASS (<100MB).**
- [x] Panel render check (⌥Space): PASS with 2 findings, both fixed in 260515f —
      (1) `#kai` strip rendered as a third flex column crushing the board
      (clear:both under flex body; now grid row spanning full width);
      (2) brief markdown displayed literally (now escaped-then-emphasized, `- `→`•`).
      Fix verified 257/257 tests + rendered-HTML screenshot with today's real brief.
- [x] Urgent banner delivery CONFIRMED — direct send_notification test banner seen by
      user 2026-07-12 evening. Task 10 smoke complete.

## Kai panel v2 smoke (chat-default + aurora)

Setup (2026-07-15): branch kai-panel-v2 @ 4238c99, agentd restarted per fix
round (final PID 67535), log /tmp/agentd.log. Suite 270/270 at time of smoke.

- [x] Live checklist (10 items: panel/shader, chat + markdown, `!date` instant
      capture, un-markered add via Kai, calendar confirm button + `yes`, task
      checkbox, 40s idle nudge, close/reopen fresh, name-address/tone):
      run by Suprasidh, verdict "fine" — items not individually recorded;
      continuous testing deliberately deferred to next phase's round.
- [x] Smoke found 4 issues, all fixed + committed in-branch same session:
      (1) columns clipped at viewport, not scrollable → ff7ed7d;
      (2) future tasks invisible → Upcoming next-7-days section, 4d4e872;
      (3) Projects ate the column → collapsed header+count rows, 4d4e872;
      (4) collapse arrow rendered as control char + "B8" (Python octal escape
      ate CSS \25B8) → literal ▸ + control-char regression test, 4238c99.
      Also: panel shows project H1 titles (emoji-capable), stems stay
      canonical for Kai completes, 0e346d7; emojis added to all 22
      ~/brain/projects H1s (data change, rides gitops).
- [x] **RAM gate: 117.9 MB post-chat, 117.8 MB panel toggled — PASS (<200MB).**
- [x] distill_status.json 2026-07-15: `empty` (gateway-eaten, documented
      work-key quirk — not code; unchanged expectation until key swap).

## Kai Phase 1: recorder + volume rule (2026-11-04)

| Sample | Process age | RSS |
|---|---|---|
| Before (old code, 2 days idle, pages compressed) | 2 d 11 h | 56.2 MB |
| After restart with recorder | 8 s | 118.8 MB |
| 1 to 9 min | 1-9 min | 149.2-149.3 MB |
| 19 min | 19 min | 130.6 MB |
| 50 min (process age incl. a Mac sleep gap) | 50 min | 130.6 MB (133.7 MB at last read) |

- Verdict: under the 200 MB hard cap. The "+10 MB over before" target is NOT shown as met.
- The before value is not a fair baseline: a 2-day-old process has its idle pages compressed. A fresh old-code start was not measured.
- RSS is flat, no growth trend. Re-check after a day of uptime.
- The 30-min idle window was not clean: the sampler stalled when the Mac slept.
- Live check: 3 app switches and 1 volume change gave `app` and `volume` lines in `~/brain/kai/activity/2026-11-04.jsonl`. The log has no window titles or URLs (grep for "title" and "http" finds 0).
