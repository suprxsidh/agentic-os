# BUILD_PLAN

## CURRENT (2026-11-22): Kai stage 2 "feel" (spec docs/superpowers/specs/2026-11-22-kai-stage2-feel.md)
Make Kai feel fast and aware. Stage 1 reliability is done (8 parts, pushed). Order agreed with Suprasidh:
1. ✅ Part 1 instant ack (tone, buzz, "On it", tone-only for simple actions) 498c8cd
2. ✅ Live fixes: pending answers continue the asking tool (be17e86), empty WhatsApp text (1773b43), phone WhatsApp Send/Cancel card (f7abfd7)
3. ✅ Card APK installed, mukku send passed live (2026-11-22). Fix on the way: launchd-run agentd lacked macOS access to WhatsApp's Group Container; he granted Python 3.12 access in Privacy settings.
3b. ✅ Reported-speech WhatsApp rule 97c738d: "ask pinky how she is" drafts "() How are you?"; "()" marks Kai speaking (never her name); user's I becomes he; dictation stays exact. Live-tested.
4. ✅ Part 2 warm `claude` 96f66b1: broker + one stream-json process, cheap tier only, CLAUDE_CLI_WARM=0 turns off. 2.21 s to 1.65 s median; he felt it faster. Plus "never ask who a contact is" rule (warm broke h52). Eval 99/108 x2.
4b. ✅ Plate drops events that already ended 55f308b.
HANDOFF 2026-12-01: relay latency fixed (typed command 3.3-4.2 s total; Kai thinking is 2.6-2.9 s of it). Merged: phone file log (`adb shell run-as kai.phone cat files/kai-phone.log`), phone-local time/date/battery answers, Sonora 3 s re-check, app updater codesign check, routine tool + spoken yes. Open: voice capture (needs library-free test), idle phone, sleeping Mac holds commands. Friction engine: spec docs/superpowers/specs/2026-11-30-friction-engine-ideation.md, round 2 (cases, primitives, privacy safeguards first) pending at the gate. Gradle needs JAVA_HOME=/opt/homebrew/opt/openjdk@17/libexec/openjdk.jdk/Contents/Home. adb tap: input field (630,1211) with keyboard up, (630,2233) without.
HANDOFF 2026-11-30 noon: Gemini leftovers merged (reset reasons logged, split retry counters, long-poll retry, pairing via shared client, Android get retry); agentd restarted 12:5x; new APK on phone. Phone timing now good (phone to Mac 0.9-1.05 s, 3 sends). OPEN: Mac showed fresh_clients 100 of 146 calls overnight (read reset reasons in ~/Library/Logs/agentd.log `phone relay reset:` lines after a few hours); Mac to phone leg never timed; Mac sleeping holds commands (his 11:47 command waited 40 min). Websocket connect timeout block 4: verify it landed. Good-morning routine ran live via `agentic routines run --live --assume-office` (OpenVPN + Antigravity opened; /good-morning start unverified).
HANDOFF 2026-11-29 night (supersedes the 11-28 late block): reminder wiring merged + live, reminder APK on phone (cards work). LATENCY: phone commands lagged 15-75 s. Cause found: Mac's new connections to Cloudflare IP 104.21.42.88 time out ~3 of 10 (other IP 172.67.204.38 fine); Mac opened a new connection per call. Merged via Kai (all local, ~163 commits unpushed, never push without his yes): phone send timing + 4 s first timeout (Relay.kt), Mac shared client + 3 s connect + retries, keep-alive 90 s, review fixes (prefer last good IP, send lock, safe client reset, Android 409 on retry). Opus and Gemini (gemini-4-hydrogen, key from stuff/.env) reviewed: both flagged these; NOT yet fixed: retry-counter bug in _relay_request (Gemini #5), long polls have no retry, websocket listener has no short connect timeout, pair calls still one-shot. TO DO: plug phone in, install APK (built 11-29 21:06 in phone/android/app/build/outputs/apk/debug), send 3 commands, read `phone relay slow` lines in ~/Library/Logs/agentd.log. Phone app writes NOTHING to adb logcat (unknown cause; voice capture failed for this reason), so add a phone-side file log. Voice V2 waits on that. Kai quirk: builder loops on approvals it cannot finish in its sandbox; read each pending command before approving; stop_job keeps the branch.
HANDOFF 2026-11-28 late (supersedes the night block): audit fixes A (R40 test, R7 redaction), B (Gradle card), C (Keychains read-only, claude login proven live), proxy health check, and reminder blocks N1-N9 ALL built through Kai and merged to local main (144 commits unpushed, never push without his yes; 341 changed-file tests pass). NOT DONE: wiring build 34ab3b01 is READY on branch kai/wire-reminders-end-to-end-in-a-34ab3b01 but NOT merged (3 lines in `ui/scheduler.py`, file has his uncommitted edit; waits his pick: A he commits his edit then merge, B apply to working file uncommitted, C leave; without it no reminder fires); install the new APK (N7-N9 phone code, unit tests pass, not on phone); move workout task in ~/brain/tasks/personal.md to 2026-12-31 once phone cards work; apps.py updater has no signature check and IS used (needs his call); Sonora false 'not playing' alert after `play` (hands_verify.transport reads state once, needs a ~3 s retry; waits his yes). Kai quirks: wording 'build block X' sometimes skips the plan step, use 'propose a build: ...'; Kai merge tool refuses when main has his uncommitted files, I merged by hand (new files only).
HANDOFF 2026-11-28 night (supersedes the evening block): DONE: U1-U6, F1 merged and F1 APK installed on phone (18:10); reminder PATH fix; Gemini audit doc docs/GEMINI_AUDIT_2026-11-28.md (committed 3ad2d1e; model gemini-4-hydrogen; 9 verified findings, ~$4.4); smart reminders spec docs/superpowers/specs/2026-11-28-smart-reminders-design.md. ~95 commits unpushed, never push without his yes. HIS ANSWERS 2026-11-28: reminders = yes to all three (deadline 'by new year' = 31 Dec; 10-day gap cap for medium jobs; move workout task in ~/brain/tasks/personal.md from 2026-12-01 to 2026-12-31 once phone cards work); quiet window read as no minor nudges Mon-Fri 11:00-17:00 (confirm); audit fixes = 'sure' (queue as 3 Kai builds). Swipe haptic/animation done in F1. NEXT, in order, ALL built through Kai (Mac route; one build per project at a time): 1) audit fix block A: tests/test_dispatch.py:429 `== [] or True` test + secret redaction in claude_sessions.tail_phone_lines; 2) fix block B: Gradle (mac_gradle.py:106) runs on model-writable files outside sandbox - add a card listing changed build files before Gradle runs; 3) fix block C: build sandbox Keychains read-write (builds.py:321) - test that claude login still works before closing; 4) check whether apps.py updater is used (no signature check) before touching; 5) smart reminders blocks N1-N9 from its spec (phone-side N-blocks after F1, which is done); 6) Kai gap: before every build health-check proxies :5588 and :8787, start them, name the real cause in the failure text. STILL OPEN: voice sensitivity (hears him only when he shouts): install of U1 build is live, read levels with `adb logcat -s KaiVoice` while he talks, then design V2; B6 call acceptance test; full suite + hands eval skipped by his choice; Gemini extension ideas in the audit doc to review with him. Phone: keep awake via `adb shell svc power stayon usb`; never send adb input to a locked phone; do not touch rotation. Not ours: ui/scheduler.py, future_plans.md, records/decisions.md.
HANDOFF 2026-11-28 evening (adds to the early block): F1 merged (fa3eb5c + test fix c0cd30d): stale running line (live-jobs-only), Send above keyboard, swipe animation+haptic+undo. NEW APK NOT INSTALLED YET (phone disconnected; install F1 build when plugged in, he pre-approved installs). reminder tool fixed (e5069c6, launchd PATH). Specs ready: smart reminders (docs/superpowers/specs/2026-11-28-smart-reminders-design.md, 9 blocks, waits on his 3 answers: 31 Dec vs 1 Jan, 10-day cap, workout task date; quiet window read as Mon-Fri 11-17); phone home fixes. Gemini audit agent running (doc will be docs/GEMINI_AUDIT_2026-11-28.md). BUILD FAILS at $0 when local proxies are down: rolling-context :5588 -> headroom :8787 (start: ~/.rolling-context/hooks/start-proxy.sh; headroom proxy --intercept-tool-results --memory). Kai gap logged in ~/brain/inbox.md.
HANDOFF 2026-11-28 early (supersedes the 11-27 night block): phone home UI blocks U1-U6 MERGED to local main via Kai (spec docs/superpowers/specs/2026-11-27-kai-phone-home-design.md; tip 32e5b30; ~85 commits unpushed, never push without his yes). U1 voice level bar + KaiVoice log, U2 home layout, U3 cards above keyboard/+N more/swipe/Mac re-send, U4 running line, U5 coloured logs, U6 haptics + notification Approve/Deny. All Kotlin unit tests + 166 changed-file Python tests pass; NOT on the phone yet. TOMORROW (phone plugged in): 1) ask his yes, then build+install APK (Kai apk_build card; worktree builds need app/libs + assets copied from main first); 2) read voice levels with adb logcat -s KaiVoice, then design V2 voice fix (he says it only hears him when he shouts); 3) B6 call acceptance test. Kai gaps found: Mac route cannot answer a build question (I call builds.answer_question); builds ask me to run Gradle (worktree lacks libs/assets); cards sent once; stale cards. Mockup: docs/superpowers/specs/2026-11-27-kai-phone-home-mockup.html. Hands eval skipped by his choice. Not ours: ui/scheduler.py, future_plans.md.
HANDOFF 2026-11-27 night (supersedes evening): call feature B2-B5b merged. Kai build-route gaps B1-B5 and shared progress tracker (3 blocks) merged to local main (tip 776de4d, B1 merge a4cd45f; ~70 commits unpushed, never push without his yes). B1 went through Kai (8 rounds, found my _truncate prefix bug, fixed 86117c9); B2-B5 + tracker by an Opus orchestrator in parallel. agentd restarted after merges. eta stage commands live in ~/brain/bin/eta (brain commit d7f6c6c1). PROVEN LIVE 2026-11-27 20:38: Kai Gradle build card -> Gradle OK -> install card -> APK installed on phone (new app on phone; fix 3fb1dca adb PATH under launchd). UNPROVEN: a live Kai build writing stage files; hands eval SKIPPED by his choice (Kai-only coding from now); full suite (~60 min, hits 2 GB cap). WAITING ON HIM: B6 call acceptance test tonight (Mac idle, phone locked, DND on). Parked: phone loses pairing (item 6). NEXT: phone UI ideation/design (item 7); at UI build start remind him once of docs/KAI_AUTOMATION_DECISIONS_2026-11-27.md; his extra improvement ideas come after UI is final. Not ours, never commit: ui/scheduler.py, future_plans.md.
HANDOFF 2026-11-27 evening (supersedes the early block's B2/B3 lines): B2 and B3 MERGED to local main (f01b690, 6d3b182); `approve_and_resume` fix 4b534e1 (failing approved test resumes the build, max 4 rounds). Local main about 55 commits ahead, NOT pushed. Next: B4 via phone (Android; Gradle blocked in sandbox, needs his call on what to loosen). Phone was re-paired (app lost its pairing, cause unproven: Keystore invalidation guess, MainActivity.kt 155-162; see brain inbox). Shared progress tracker spec written: docs/superpowers/specs/2026-11-27-shared-progress-tracker-design.md, waits for his 4 answers. Kai gap: no Mac-route tool to mark a build ready or merge (phone card Ready only). Phone UI: keyboard hides the plan card Start button. Pairing tip: `agentic phone pair` QR lasts 2 min; run it in a Terminal window.
HANDOFF 2026-11-27 early (supersedes the night block): Kai-route stress testing while building the in-app call feature (spec docs/superpowers/specs/2026-11-26-kai-call-design.md, blocks B1-B6). Alternate: phone route, then Mac route. Local `main` about 52 commits ahead, NOT pushed.
- Done and live: skip N songs, prev goes N songs back (seek 0 then prev), volume steps, seconds timer, WhatsApp draft queue, chain steps kept across a question, honest not-understood line, Antigravity write option (built, NOT installed: run scripts/build_antigravity_vsix.py then antigravity-ide --install-extension, reload window, never tested in the real editor), build_start and build_approve hands tools (Mac route), Python builds run `python -m pytest` in the sandbox with the project's venv.
- Call blocks: B1 merged (b587898). B2 FAILED: branch kai/block-b2-of-docs-superpowers-s-2c31afae, job 2c31afae, 1 commit, 19 of 20 tests pass, test_acceptance_flow fails. Cause of the lost job: a failing approved test command marks the job failed instead of handing the output back to the build. Fix that first (approve_and_resume in builds.py), then rerun B2. Then close job 2c31afae (status stopped) because a failed job blocks new builds for the project.
- Next: B3 and B4 through the phone (plug it in; adb must list the device). B4 is Android: expect the sandbox to block Gradle (no network); decide what to loosen.
- Open: automation offers (docs/KAI_AUTOMATION_FINDINGS_2026-11-26.md, waiting his yes), Kai miss classes 1-3, audit item 4 (quantities check) and card summary cuts mid-word, kai skipped a create from stale chat memory (one sample), lag fix unproven, Block B real-model eval not run, full suite not run since the day's changes.
- Kai route limits found: "what to build" max 200 chars; a failed job blocks new builds; stale cards stay on the phone after a job is deleted.
HANDOFF 2026-11-26 night (supersedes the late block): anilist-continue branch merged into its local main. Skip N songs, bad-command refusal, relay retry, newer APK all live (commits 9715846 and the one after; about 38 local, NOT pushed). Phone tests: Test 1 passed (footer version, before the last fixes, not rerun). Test 2 took 5 tries and found 5 bugs, all fixed: retry dropped earlier brief, refusal gave no allowed node form, new-project rule clash, dismissed build question swallowed next command, plus Kai skipped create from stale chat memory (not fixed, one sample). Attempt 5 passed clean. Open: lag fix unproven, Antigravity write option (needs design), audit docs/KAI_DROPPED_INTENT_AUDIT_2026-11-26.md (volume step count, skip read-back, chain drop). Card summary cuts mid-word.
HANDOFF 2026-11-26 late (supersedes the 2026-11-26 evening UPDATE below):
- State: project-files system A1-A6 built. First real phone-driven build done: anilist-continue service worker, branch `kai/build-the-manifest-and-service-19e712db`, commit 14a1c18, job 19e712db status ready, NOT merged. About 40 local commits, NOT pushed. Full suite 2715 pass (one guard test fixed after; rerun before any push).
- Phone has the APK installed at 14:00 (build cards, signed alerts, Piper preload). NOT installed yet: the newer APK (key bar, TapGuard, sandbox cwd fix, multi-step Approve), 96.4 MB, `phone/android/app/build/outputs/apk/debug/app-debug.apk`. agentd restarted 14:08 with the new Mac code. His phone is plugged in.
- Waiting on his answers: (1) merge the branch into local main, A merge or B leave. (2) fix batch yes/no: an invalid NEEDS_COMMAND must never become an Approve card (Kai refuses it and tells the build); lag fix (OkHttp pingInterval 10 s, evict pool on resume, 12 s send limit plus one retry, take send seq only after a successful post, KaiLatency logs); install APK. (3) keep key-bar rules yes/no (work panes refused, Enter blocked while an approval menu is open).
- FINAL TEST (his design, run when the batch is in): Test 1 = feature in a recent project; Test 2 = new throwaway project (Cook Timer style) via project_create, delete after; both only through the phone app; I type in the text box over adb as him and may tap Start/Approve only inside these tests; zero mid-run fixes counts as pass, any bug means fix and restart that test.
- Not done: brain backup script ready (`scripts/brain_backup.sh`, 128 files, no GitHub repo, no push); Piper listen test; his `tests/test_dispatch.py` run; Sessions tab 20-40 s after idle (cause likely a dead pooled OkHttp connection, unproven).
UPDATE 2026-11-26 evening: project-files system A1-A6 built (kai.md/next.md per project, daily bands, voice tools project_status/build_propose/build_status/project_create, phone build cards Start/Drop/Ready/Not yet/Approve/Deny, refresher with lock+undo). Pilot anilist-continue files written. B0 doc fixes applied. Brain backup script ready (scripts/brain_backup.sh, NOT pushed, no GitHub repo yet). Full suite 2605 pass. About 25 commits local, NOT pushed. Trial build job 19e712db (anilist-continue service worker) waits for his Approve tap on node tools/gen-icons.js webapp/icons (card c6cfac38, expires ~14:03). Bug under test: cards marked issued but unsent while the suite ran (isolation agent running). Open: Sessions tab takes 20-40 s to load after the app was idle, instant once active; Mac answers in 0-1 s, so the delay is phone to relay (stale connection or radio sleep, unproven): add phone-side timing to sessions/tail requests and read with adb logcat. Open: kai.md visibility private for new projects (kept, build rule refuses local-only). FINAL TEST (his design): Test 1 = feature in a recent project, Test 2 = new throwaway project (Cook Timer style, delete after), both only through the phone app, zero mid-run fixes; run when he is back with the phone plugged in. Not ours: ui/scheduler.py and future_plans.md uncommitted.
UPDATE 2026-11-24: I1 I2 I4 I5 I6 I7 built, full suite green (2286 pass, dispatch test deselected), PUSHED to origin (c26d0c1). APK 85.8 MB and agentd restart installed 11:45; he has not live-tested. Open: Mac mic-open must call `agentic hands-warm` (I1 not wired on the Mac side); listen-test Piper after the espeak cut; he runs the dispatch test. Kai `play` = `sonora play --search` (same as GUI search+Enter), kept on purpose. I11 (sandbox build jobs) BUILT f7a6cd9 5dfc9ad, unpushed, full build with pytest/npm unproven in the sandbox; hooks needing ~/brain print noise during builds. Uncommitted, not ours: ui/scheduler.py (startup check hunk) and future_plans.md.
HANDOFF 2026-11-23 evening (supersedes NEXT lines and the status marks of items 5-9 below):
- Items 5-9, 8b, 8c are ALL built and installed (APK 105.4 MB on his phone at 15:52, agentd restarted). NONE live-tested by him. Local `main` is about 58 commits ahead of origin, not pushed.
- Opus audit `docs/KAI_AUDIT_2026-11-23.md`: 25 findings, 24 fixed (H1-H4, M1-M9, L2-L11 minus L1 and L8). L1 (APK size cap 110 MB) is a note. L8 (`test_dispatch.py::test_run_confined_command_still_allows_normal_dev_tools`) fails inside the agent sandbox, unproven: he runs `scripts/safe_pytest.sh -q tests/test_dispatch.py` himself. M10 (always-on alert service) he accepted.
- Full suite last run: 2267 pass, 4 fail; 3 of those fixed after (711bbce); only the dispatch test stays red.
- Improvement pass `docs/KAI_IMPROVE_2026-11-23.md` (12 ideas). Proposed, WAITING for his yes: build I1 (start model process on mic-open ping), I2 (lazy `anthropic` import), I7 (per-stage timestamps), I4 (0600 on hands log, pending, aliases), I5 (English-only espeak data, -16 MB), I6 (drain 60 s while relay socket is up). Then I11 (sandbox build jobs). Held: I3 signed alerts, I8 Piper preload (needs I7), I9, I10 (needs eval), I12.
- Eval (131 cases, after RULES rewrite): old 119 cases 107 pass (90%), new n01-n12 10 pass. n03 and n07 fail; n07 "quiet please" -> volume down is arguably right. Eval noise is about +-3 cases per run.
- His live check list (5 min): Ping shows "Pong received"; hold-to-talk with haptics; "ask pinky how she is" card; `agentic ntfy test` chime + speech on silent, a second one within 30 s is refused; Sessions tab terminal look and colours; "Mac: awake" line; "skip this" with a video playing.
- Open for him: quiet hours 00:30-07:30 for "Your job finished" (chosen by default, `QUIET_START_MIN`/`QUIET_END_MIN` in `AlertLogic.kt`); battery of the alert service unmeasured (check per-app stats tomorrow evening); voice samples in `~/Downloads/kai-voice-samples/` (default `en_US-amy-medium`, one-line change in `Voice.kt`).
- After his live check: push on his yes, then stage 3 mockups if he wants more UI.
5. ✅ Part 4 now playing (built c58be4d; live phone check pending): phone "listening" ping, one Mac read, now_playing.json, older than 10 s = unknown
6. ✅ Part 5 follow-ups (last_target.py: last step in state dir, 300 s freshness, in hands Data + 1 RULES line; evals f01-f03; live check pending)
7. 🟨 Part 6 spoken replies, built 2026-11-23, not live-tested. Block 1 Python `spoken` 8f75fd9, block 2 phone speaks it a75f816, block 3 Piper via sherpa-onnx fa0ffc6. Waits on: agentd restart, adb install, 5-command listen. Design: docs/superpowers/specs/2026-11-23-kai-stage2-parts-6-7-design.md. Tests for join, 12-word cap, tone-only, unconfirmed wording: separate agent.
8. ✅ Part 7 ntfy alerts 52cffbd: fixed texts, idle 3 min only, no-op without NTFY_TOPIC. Not live yet: run `agentic ntfy setup`, subscribe in the ntfy app, then `agentic ntfy test`.
8b. ✅ Mac status on phone (07f7296): pong carries idle_s, phone pings each 60 s while open, shows awake / idle N min / no answer. Design: docs/superpowers/specs/2026-11-23-mac-status-design.md. Needs agentd restart and APK install to go live.
8c. ✅ Phone media-stream alerts (41d2789 Mac config reply, 7a7d589 phone service, 0143fcf Alerts switch): app holds one HTTPS stream to ntfy.sh/<topic>/json, plays chime + speech on the media stream, volume to 50% then restored, topic arrives by sealed `config` request, stored encrypted on the phone. Needs agentd restart and APK install. Not live-tested; see report for the checks.
9. 🟡 Stage 3 phone UI: night mode, hold-to-talk + haptics (7e32907), terminal-style Sessions (949357b) built, not yet tried on the phone. Mac sends plain text, no ANSI yet.


Always-on macOS menu-bar assistant (single Python daemon `agentd`) backed by `~/brain/` — tasks, "what's on my plate", chat with memory, morning digest. Spec: `docs/superpowers/specs/2026-07-03-agentic-os-design.md` (approved). Phase 1 plan: `docs/superpowers/plans/2026-07-03-phase1-brain-io-cli.md` (executed).

## Build order

1. ✅ Repo + spec + phase-1 plan (committed)
2. ✅ Phase 1: config / task_model / parser / brain / gitops / CLI — 36/36 tests, live against real `~/brain` (smoke commits `agentd:` in brain log)
3. ✅ RAM gate: pyobjc skeleton idles ~42MB → **GO** for Approach A (`docs/RAM_GATE.md`)
4. ✅ Spike v2/v3 click-test: v2's clicks fired but panel never appeared (`NSPanel.hidesOnDeactivate` defaults YES for Accessory-policy apps with no bundle); fixed with `setHidesOnDeactivate_(False)` in v3, confirmed working, RSS ~55-71MB (`docs/RAM_GATE.md`)
5. ✅ Phase 2: menu-bar daemon — NSStatusItem, Carbon RegisterEventHotKey (⌥Space), capture panel wired to BrainStore/parser via shared `capture.submit_capture`; RSS 108.3MB (docs/RAM_GATE.md)
6. ✅ Phase 3: plate view (`agentic plate`) — overdue/due-today tasks + EventKit calendar (all 3 Google accounts, read-only) + project next-actions merged via `plate.build_plate`; no LLM calls (docs/RAM_GATE.md)
7. ✅ Phase 4: chat + provider chain (Anthropic → Gemini → OpenAI-compat; work key dies 2026-07-31) — **all 10 tasks done, code-reviewed, merged, 111/111 tests passing.** Plan: `docs/superpowers/plans/2026-07-03-phase4-chat-provider-chain.md`. CLI smoke checklist (chat context pack, add_task, save_fact, cleanup) verified against the real brain with real Anthropic API calls. Panel smoke checklist (plain capture, `/plate`, `?`-chat, `?`-add_task) passed after a mid-Task-10 bug fix (see Bug state below). RSS: idle 103,632 KB (~101.2 MB), post-chat/API-call 174,688 KB (~170.6 MB) — both well under the 200MB budget. Provider-fallback smoke test still skipped (no second provider key available yet; automated fallback tests already cover this in Task 5).
8. ✅ Phase 5: digest scheduler + notifications + launchd LaunchAgent — **Tasks 1-7 done, code-reviewed, merged, 128/128 tests passing.** Plan: `docs/superpowers/plans/2026-07-04-phase5-digest-scheduler-notifications.md`. Covers: `config.digest_time()`, `digest.py` (state persistence, wall-clock `should_fire`, `build_digest_text`, `send_notification` via osascript, AppleScript-injection-safe), `DigestScheduler` NSTimer wiring in `app.py` (calendar-fetch errors of any kind degrade to an empty-events digest rather than suppressing it), launchd plist + `scripts/install_launchagent.sh` (with `ThrottleInterval` to avoid a crash-loop). Task 8 (manual smoke test): digest-fire and no-double-fire verified live on real hardware (2026-07-06); calendar-access-denied and launchd auto-start deferred by user as open follow-ups (see `docs/RAM_GATE.md` Phase 5 section) — phase closed per user direction, not blocking. This closes the spec's full build order (phases 1-5); remaining work lives in `future_plans.md`.
9. 🟡 Board UI (sub-project A of post-v1 pair): WKWebView timeline+tasks panel — spec `docs/superpowers/specs/2026-07-06-board-ui-design.md`, plan `docs/superpowers/plans/2026-07-06-board-ui.md`. RAM gate PASSED (spike 33.6MB main / ~17MB helpers after 30 min idle; see RAM_GATE.md board section). Code complete, 145/145 tests, merged to main. **Manual smoke checklist still never run** — separate from B1 below, still open.
10. ✅ B1 (sub-project B, smart LLM layer + NL calendar write) — spec `docs/superpowers/specs/2026-07-06-smart-llm-layer-design.md`, plan `docs/superpowers/plans/2026-07-06-smart-llm-layer.md`. 7 tasks via subagent-driven development, final whole-branch review, merged `53d33b6`. **Full manual smoke checklist passed live** (2026-07-07): create/move/cancel round-trip against real EventKit, confirm-strip click, typed `yes` path, calendar verified clean afterward. 192/192 tests. Three post-merge bugs found during live testing and fixed same session (see Bug state below): clipboard shortcuts dead in the panel, chat couldn't see/edit events beyond today, distill polluting future context with gateway chatter.
11. ✅ Housekeeping (2026-07-07 evening) — `complete_project_action` (built in commits `e2e8390`/`0bad202`/`6751704`, before this sub-session) confirmed working and `future_plans.md`'s stale "no chat action edits project files" entry struck through; `distill.py` now writes a `distill_status.json` breadcrumb to `state_dir()` on every outcome (`written`/`no_exchange`/`empty`/`no_bullets`/`error: ...`) so silent no-writes are diagnosable — TDD'd, 5 new tests, 210/210 total passing. **All of this is uncommitted** — see "Uncommitted at handoff" below.
12. 🟡 B2 (auto-scheduling) — brainstorming in progress, **paused mid-design-presentation for a session handoff, not yet at the spec-writing step.** Decisions locked via AskUserQuestion so far (do not re-ask):
    - Autonomy: propose via confirm-strip (reuse `update_event`/`delete_event`'s existing "confirm" ActionSpec policy) — never auto-write.
    - Trigger: on-demand via chat only for v1 (e.g. `?plan my afternoon`) — no proactive/digest-time run, no new scheduler.
    - Eligibility: all open tasks (personal+work+freelance), prioritized overdue > due-today > no-date — same pool/order the plate already uses.
    - Duration: fixed default block length, capped to gap size if the gap is smaller (exact default minutes not yet chosen — was about to propose 30min in the design write-up).
    - Mechanism (Approach A, chosen over deterministic rule-based packing): add a new `schedule_task` action to `actions.py`'s registry (confirm policy), extract `board.py`'s `_build_timeline` gap logic into a shared `free_slots(events, today)` helper used by both `board.py` and a new "Free slots today" section in `context_pack.py`, model emits `schedule_task` in the existing ` ```actions ` JSON block referencing tasks by `category`/`index` like `complete_task` already does. On confirm, calls `calendar_write.py`'s existing create-event path — **creates a calendar event referencing the task; does not mutate the task's brain file**, task stays open until separately marked done.
    - Section 1 (data flow) re-presented and grounded against real code (2026-07-08): `free_slots()` extracted from `board.py:_build_timeline`'s existing gap-sweep, new "Free slots today" section in `context_pack.py` (mirrors the existing "Upcoming events" section), new `schedule_task` confirm-policy action referencing tasks by `category`/`index` (re-resolved at confirm time, same pattern as `update_event`), confirm calls `calendar_write.create_event`. **User has NOT yet approved — paused here on purpose (user said "turn it off for now, come back later"), not a handoff.** Remaining before resuming: get approval on Section 1, then error-handling/testing sections, then write the spec to `docs/superpowers/specs/`.
    - Voice input (the other feature the user picked, item #3 from the post-B1 options) is queued to be brainstormed after B2 — not started.
13. 🟢 **KAI — Active Companion: design APPROVED 2026-07-12** (all 3 decisions ruled: anti-nag = roster rotation, no hard surface cap, "drop it" mutes — NOT surface-twice-then-park; dispatch v1 = visible iTerm terminals as specced; provider = keep existing work key for now, NO personal-key spend — Phase 0 is now free-provider fallback readiness (Gemini/NVIDIA NIM canary-tested, swap = PROVIDER_ORDER .env edit) with hard deadline before the key dies 2026-07-31). This is the umbrella vision that reframes everything post-v1: agentic-os becomes Kai's body (`kai-integration-vision` made concrete). Spec (approved, decisions folded in): `docs/superpowers/specs/2026-07-12-kai-active-design.md` — read it before doing ANY Kai work; do not re-derive or re-present the design. Spec self-review done 2026-07-12. **Implementation plan WRITTEN: `docs/superpowers/plans/2026-07-12-kai-phase0-phase1.md`** (10 tasks, TDD, Phase 0 = Tasks 1-2 canary + live swap proof, Phase 1 = Tasks 3-10 persona/loops/noticer/mute/brief/heartbeat/panel-strip/live-smoke). **Execution mode chosen: subagent-driven-development** (fresh subagent per task, review between tasks, ONE at a time per portfolio rule). Next concrete step: dispatch Task 1 (canary module + CLI). Task 10 bundles the never-run Board UI smoke checklist (item 9). Kai's Phase 5 = resuming B2 (item 12 above) unchanged; B2's locked decisions stand. Vision context (companion-first, "she argues and remembers", dreamer/executor split, secret glasses step-2 → mind must stay portable in ~/brain) is in the spec's Vision section and in Claude's auto-memory `kai-vision`.

### Testing round 2026-07-15 late: 3 live bugs found + fixed (all LOCAL-ONLY, unpushed)

During the continuous testing round three real bugs surfaced and were fixed. Suite now 293 green.

**1. Provider chain never failed over (commit 4f62c47).** A live Gemini 503 crashed
through to the panel instead of falling back to NIM — all three adapters let non-
ProviderError exceptions escape (`raise_for_status()` on 5xx, uncaught connection
errors, unguarded response parsing), and the raw httpx error leaked the Gemini API key
(embedded in its URL). Fix: every adapter maps all failures to ProviderError; Gemini
redacts the key from exception text. There was a test asserting the buggy contract
(`test_other_status_error_propagates_unmapped`) — rewritten. 7 new regression tests.

**2. Provider order was slow-first (fixed in .env, no commit — .env is gitignored).**
PROVIDER_ORDER is now `anthropic,gemini,openai_compat` (was gemini,openai_compat,anthropic).
Reason: when Gemini 503s, fallback was NIM nemotron at 14-30s/reply — user closed the panel
in frustration. Anthropic-primary answers in ~5s. CONSTRAINT: revisit this order after the
work key dies **Jul 31** — then anthropic can't be primary and the slow-fallback problem
returns (candidate: queue a panel "thinking" indicator; noted for future_plans).

**3. Kai couldn't remove a recurring course + gitops over-committed (commit 0292047).**
User asked to "remove all upcoming GN5008/CH5002" (graduated). Kai silently did nothing.
Three stacked causes, all fixed:
  - `delete_event` used `EKSpanThisEvent` — could only kill ONE occurrence, so a recurring
    course was structurally uncancellable. NEW action `cancel_upcoming_events` (confirm-policy)
    matches by title, removes every future occurrence via `EKSpanFutureEvents` (one call per
    series). Model prompt teaches it to prefer this over a pile of delete_event and that it
    needs only the title (not each occurrence in the 8-day context window).
  - Zero logging — the failure left no trace. NEW `obs.py` → `~/.config/agentic-os/actions.log`
    logs provider ok/failover + every action proposed/executed/failed.
  - gitops blind-swept 2030 lines of unrelated `~/brain` edits (from earlier Claude Code
    sessions updating brain — NOT an intruder, confirmed with user) into one "agentd: chat
    actions" commit. NEW `gitops.commit_files()`/`porcelain_files()` diff before/after each
    action (`-uall` so untracked files list individually) and commit ONLY touched files.
    TRADE-OFF (intended): an action that edits an already-dirty file won't commit it — prefer
    under-committing to sweeping someone else's work.
GN5008/CH5002 already deleted from the real calendar directly (0 remaining, 400-day scan).
Verified cancel_upcoming_events end-to-end on a throwaway weekly event via the live Anthropic
chain: model chose the bulk action, confirm removed the whole series.

**Rolling-context proxy trigger raised 200k → 550k** (`~/.claude/settings.json`
ROLLING_CONTEXT_TRIGGER=550000, TARGET=150000; proxy restarted, health confirms). User asked
for ~1M eventually but settled on 550k for now. New sessions pick it up; this session's
statusline still shows 200k math (env loaded at startup).

**OPEN / NEXT:**
- ✅ Pushed 4f62c47 + 0292047 to origin (2026-07-15, user approved). `main` in sync with `origin/main`.
- Gemini key rotation: user deferred, not done yet. Still leaked-key risk until rotated.
- ✅ Task #5 REPRODUCED AND FIXED (2026-07-15), **not yet committed** — TDD'd, 4 new
  tests (20/20 `test_distill.py`, 290/290 full suite), verified live against real
  `claude-haiku-4-5` (not just fake-chain tests). Root cause: thin/low-content exchanges
  (bare greeting, "thanks") make haiku ignore "output only the bullet lines" and reply
  with meta-commentary asking for "the real transcript" instead — zero lines start with
  `- `, `no_bullets` fires. The parser was never the bug. First fix attempt (add a
  `SKIP: nothing substantive` sentinel to `_SYSTEM`, even with few-shot examples and
  explicit "this IS the complete transcript") **did not work live** — haiku kept asking
  for the real transcript regardless of prompt wording (tested 3x). What actually works:
  a **bounded single retry** — on a noncompliant first reply, send one corrective
  follow-up turn ("that transcript IS complete, no questions") appended to the same
  conversation; haiku complies 3/3 live runs on retry. Implemented in `distill.py`:
  `_is_compliant()` gate + `_RETRY_NUDGE` messages, capped at one retry (never loops).
  New `skipped` outcome (intentional, no journal write) is now distinct from `no_bullets`
  (genuine contract violation surviving the retry — still worth investigating if seen).
  End-to-end live check: "thanks"/"hey" → `skipped`, no journal write; GN5008-style
  substantive exchange → `written` with correct bullets. Diff: `src/agentic_os/distill.py`,
  `tests/test_distill.py` — needs commit + (per standing rule) explicit ask before push.
- Monitor still watching OLD /private/tmp/agentd.log (process stdout); the useful structured
  log is now ~/.config/agentic-os/actions.log — repoint if continuing testing.
- agentd running PID 59048 on current (fixed) main-local code, now matching pushed origin/main.

### Provider swap DONE + distill root-cause fixed (2026-07-15 evening)

Task 2 (parked since Phase 4) CLOSED. Free keys live in .env (gitignored, verified):
Gemini `AQ.`-format auth key (works via ?key= param, no adapter change) + NVIDIA
nvapi (expires 2027-07). Canary 6/6 PASS. PROVIDER_ORDER=gemini,openai_compat,anthropic
— work key demoted to last resort until it dies Jul 31.
- CONSTRAINT: meta/llama-3.3-70b-instruct LISTED but TIMES OUT on NIM serverless
  (verified 3x, 45-90s). Both NIM slots run nvidia/llama-3.3-nemotron-super-49b-v1.5
  (0.6s). llama-3.1-8b fails the echo canary (instruction-following) — don't use.
- DISTILL ROOT CAUSE (dd0e6d8, local-only NOT pushed): "gateway-eaten"
  no_bullets/empty outcomes were largely OUR bug — history passed as live
  user/assistant turns made models CONTINUE the roleplay instead of distilling;
  reproduced live on Gemini. Fix: _as_transcript() serializes to one TRANSCRIPT
  user message. Live e2e via Gemini: outcome "written", clean bullets. 271/271.
- agentd PID 94458 on current main. Live-e2e distill runs must use scratch dirs
  (permission classifier blocks synthetic writes to the real journal — rightly).
- NEXT: push dd0e6d8 (ask first), watch distill_status.json for "written" from
  real chats, next-phase continuous testing round + persona voice session.

### Kai panel v2 — chat-default + aurora UI: ALL 7 TASKS DONE (2026-07-15, branch `kai-panel-v2` @ 4238c99), smoke round 1 PASSED — merge decision next

Task 7 smoke run 2026-07-15 with Suprasidh: verdict "fine", continuous testing
deliberately deferred to next phase's round (his call). RAM gate 117.9/117.8 MB
PASS. 4 smoke findings fixed in-branch same session (col scroll ff7ed7d,
Upcoming section + collapsible Projects 4d4e872, H1 display titles 0e346d7,
octal-escape arrow glyph 4238c99); emojis added to all 22 brain project H1s.
Suite 270/270. Full record: docs/RAM_GATE.md "Kai panel v2". distill still
gateway-eaten (work-key quirk). NEXT: finishing-a-development-branch (merge/PR),
then next-phase testing round.

#### (superseded 2026-07-15 by the section above — original Task 1-6 record follows)
Executed inline (executing-plans, user-chosen over SDD). Commits c623f8c, dce089d, 4e0332d, e0823bf, 9d4b1d0, 72762a0. Suite 262/262 green (board_render + its 20 tests deleted by design). PyObjC import check ok. Deviation from plan: `_dispatch` renamed `_dispatch_input` (NSObject has a private 0-arg `_dispatch` selector — BadPrototypeError at import); plan's shell test wanted double-quoted "ready"/"say" so the JS post() calls use double quotes. Browser-verified: shader renders, applyState populates all regions, Enter posts {action:say}. NEXT: Task 7 with Suprasidh — restart agentd on branch code, live checklist, RAM gate, then finishing-a-development-branch (merge decision).

First live persona session ran (Phase 2 smoke, partial). Suprasidh's verbatim feedback: replies render raw markdown; persona "slightly overbearing n annoying"; never addressed by name; `?`-before-chat annoying — wants to text her directly. Then: **"can we have the fancy glowing interface triggered with opt+space" = v5-r3 verdict CLOSED, aurora ships as the real panel** (mockup: `.superpowers/brainstorm/25377-1783851094/content/aurora-panel-v5-full.html`).

- Spec (approved + committed `3072676`): `docs/superpowers/specs/2026-07-15-kai-chat-default-aurora-panel-design.md`
- Plan (committed `39f7b5b`, 7 tasks, full code): `docs/superpowers/plans/2026-07-15-kai-chat-default-aurora-panel.md` — (1) `looks_like_capture` (2) `route_input` chat-default (3) shared md renderer (4) DEFAULT_PERSONA tone (5) `aurora_render.py` shell+state (6) panel rewire: shell loads ONCE, data via `applyState()` JSON so shader never restarts (7) live smoke + RAM gate (needs Suprasidh).
- **`~/brain/kai/persona.md` tone-down ALREADY LANDED** (warm-first, wit rationed, opinions only deadlines/money/sleep, name-address every other reply). Loaded fresh per chat message — live now. DEFAULT_PERSONA (code fallback) is plan Task 4, NOT yet done.
- NOTHING from the plan implemented yet. Awaiting: SDD (~1.8M tokens at measured 300k/task) vs inline executing-plans (~200-400k, recommended). Ask, don't assume.
- Root cause of raw markdown: chat replies go through overlay path (`board_render.py:170`, `_esc` only); `#kai` brief strip already had escape-then-emphasize. Fixed properly in plan Tasks 3/5/6.
- Key design locks: capture needs explicit grammar (`!date`/`@client`/`#tag` — bare "tomorrow" must NOT capture); `?`-prefix kept as backcompat; greeting-on-open = today's brief text, deliberately NOT an LLM call; nudge lines replaced with calm generic ones; board_render.py gets DELETED in Task 6.

### Kai Phase 2 — She Remembers: BUILT (2026-07-15), awaiting live smoke

Distill now writes `~/brain/kai/journal/YYYY-MM-DD.md` (episodic, weekday
headers, bullet-filtered, agentd-committed via gitops); context pack carries
the newest 3 journal days (2.5k char cap, newest always survives); grep skips
journal to avoid dupes; persona.md rewritten to the chosen JARVIS-grade voice
(sharp/witty/argues-with-citations, mixed sir/boss/nickname address — chosen
2026-07-15); `memories/chat_log.md` retired as a write target. Kai 2.0 DB
migration RAN AND WAS REVERSED on review: all 67 rows are Jun 5-6 voice-test
transcripts ("open Spotify", STT garble), zero durable facts — deliberately
NOT imported so grep retrieval stays clean; DB stays in ~/Kai 2.0 for the
Phase 4 archive. Plan: `docs/superpowers/plans/2026-07-15-kai-phase2-memory.md`.
Tests: 264/264. Branch `kai-phase2` merged to main locally (not pushed).

**Live e2e check already run (2026-07-15):** distill driven against the real
provider twice (reworded between runs) — gateway ate both (`no_bullets`, then
`empty`, the two documented quirks); filter + breadcrumbs behaved exactly as
designed, journal stayed clean. CONSEQUENCE: until the provider swap, most
automated journal entries will be gateway-eaten — check
`state_dir/distill_status.json` before suspecting code. Today's journal entry
was hand-seeded (`~/brain/kai/journal/2026-07-15.md`) so the citation smoke
works tomorrow. This upgrades the free-key paste from deadline-driven to
functionally urgent: Kai's episodic memory barely works on the work key.

**Live smoke (needs Suprasidh, ~20 min + a week of ambient):**
- [ ] Persona voice session: chat with her, iterate persona.md wording until
      the JARVIS energy lands (address mixing, roast level).
- [ ] Have 1-2 real panel chats, close panel → check a journal file appeared
      under ~/brain/kai/journal/ with sane bullets + an `agentd: kai journal`
      commit in ~/brain (15-min debounce shared with brief — may lag).
- [ ] Next day: ask "what did I tell you yesterday?" — she must cite the
      journal. (Gateway quirk: if the reply is empty/weird, REWORD, don't
      resend.)
- [ ] Check one evening brief now cites journal lines when arguing.
- [ ] Week-long: react to ~3 briefs; tune persona/thresholds as needed.
- [ ] agentd restart onto merged main (it's running pre-Phase-2 code).

### Kai Phase 0+1 — MERGED to main (2026-07-12 night)

Branch `kai-phase0-phase1` fast-forward merged to main at 4e7d361 (257/257 on merged main), branch deleted. Repo published: **private GitHub `suprxsidh/agentic-os`**, main tracking origin/main. Next: v3 mockup verdict (visual redesign below).

### Kai Phase 0+1 — Task 10 COMPLETE (2026-07-12 evening) — merged, see above

All smoke checks PASS, evidence in docs/RAM_GATE.md "Kai Phase 1" section: heartbeat/self-repair/canary/roster, urgent-path (notification + per-day dedup verified live, smoke event deleted), RAM gate 86MB, panel render, banner delivery user-confirmed. Panel smoke found 2 real rendering bugs, fixed in `260515f` (#kai strip was a third flex column crushing the board → now grid row full-width; brief markdown displayed literally → escaped-then-emphasized, `- `→`•`; 257/257 tests + rendered-screenshot verified). Docs commits: 0bd4e5a, + RAM_GATE updates. **agentd relaunched CLEAN** (no forced KAI_BRIEF_WINDOW, PID 45185, log /tmp/agentd.log) — brief window back to real 19:00-21:00. Gateway cache poisoning self-resolved same day (15:54 brief call succeeded; latest_brief.json is real). Persona voice session still deferred by user. **NEXT STEP: merge `kai-phase0-phase1` via superpowers:finishing-a-development-branch** (user decision: merge/PR/keep), then resume visual redesign below. Task 2 (provider swap) still PARKED, hard deadline Jul 31.

### Kai visual redesign — brainstorm state (2026-07-12, decisions LOCKED, do not re-ask)

**v3 REJECTED by user 2026-07-12 night** ("nah dont like" — fbm fog read as murky smoke; capture box was a static div, not clickable). GL spec amendment = **decide after a RAM check** (measure panel RSS with shader running before amending). **v4 = current candidate: `aurora-panel-v4-arc.html`** — defined aurora-curtain arc crowning Kai (centre-weighted, Kai is the light source), her words in New York serif (system, zero deps), real `<input>` with focus glow + Enter reply-swap, canvas `pointer-events:none`, shader pauses on hidden + reduced-motion honored, columns dim-until-hover. Screenshot-iterated 4× via agent-browser; input verified live. **v4 feedback (2026-07-13): "0 personality", panel too small — two NEW locked requirements: (1) panel occupies the FULL SCREEN, (2) Kai must have personality/voice.** **v5 = current candidate: `aurora-panel-v5-full.html`** — full-viewport, Kai's brief line + replies rewritten in-voice (warm, slightly sassy, holds him accountable), pattern-matched canned reply engine for the demo (identity rule ordered above greeting — "hi who are u" must get the identity answer), thinking-dots beat before replies. Real voice = persona-layer session (still deferred — user now asking when; propose right after visual spec approval). **v5 round 2 (2026-07-13): user confirmed sassy + accountable land; wants MORE character** — replies punched up (machine inner life, running grudges as bits, night-owl solidarity, exact counts) + 40s idle self-nudge (she initiates). Character sketch for the persona session captured in future_plans.md, alongside an ask-first TTS idea (AVSpeechSynthesizer, zero deps). r3: capabilities rule ("what can u do") + question-shaped guard (interrogative start OR trailing "?" never gets the capture-fallback). Awaiting v5-r3 verdict — steer to verdict, stop whack-a-mole on canned matcher holes (real build = LLM handles all input).

User wants Kai's panel "futuristic, super pretty"; user PAUSED visual work 2026-07-12 ~16:00 ("lets do the visual later") mid-mockup-iteration — resume at mockup review, NOT at questions. Locked: **direction = Aurora with OLED discipline** (near-black base, violet→teal aurora behind content, frosted-glass cards, single accent family, hairline dividers, restrained micro-motion). Rejected: exact-JARVIS (user), cyberpunk neon/HUD (presented, not chosen), plain footer-strip layout (v1 "too plain"). **Locked additions from mockup rounds: Kai is the CENTRE of attention — v3 "nucleus" layout chosen (Kai's words dead-centre, aurora core breathing behind her, schedule/tasks columns at the edges, capture field under her words)**; user asked for "some 3js" → implemented as **raw WebGL fragment shader** (fbm flowing aurora, violet→magenta→teal), NO three.js dep — pending user sign-off on look + on the spec amendment replacing "one CSS-animated layer" with "one half-res shader canvas, render loop paused when panel hidden; runs in WebKit's WebContent process so agentd RAM gate untouched". Scope still whole panel, orb/avatar NOT in v1, zero new deps. Mockups persisted: `.superpowers/brainstorm/25377-1783851094/content/` (v1 strip, v2 A-marquee/B-nucleus, **v3 nucleus+GL = current candidate**); companion server port 49831 (4h idle timeout — restart with same --project-dir reuses port). Remaining flow: v3 verdict → design sections approval → spec to `docs/superpowers/specs/2026-07-12-kai-visual-identity-design.md` → writing-plans → SDD. No code before spec approval (brainstorming HARD-GATE).

### Kai Phase 0+1 execution state (2026-07-12, SDD session — CODE COMPLETE, awaiting Task 10 live smoke)

Branch `kai-phase0-phase1` (base 6751704, HEAD 432a256). **Authoritative per-task record: `.superpowers/sdd/progress.md` ledger** (gitignored scratch — never `git clean -fdx`). Summary: Tasks 1, 3-9 complete & review-approved; Task 2 PARKED user-in-the-loop (free keys → live canary → PROVIDER_ORDER swap proof, hard deadline Jul 31). Task 8's two Important findings fixed in 9fdd025 (heartbeat resilient to malformed KAI_BRIEF_WINDOW + corrupt last_tick, 251 tests); Task 9 "Kai says" strip in 45b0957 (253 tests). **Final whole-branch review DONE (Opus-tier, 6751704..45b0957): Ready to merge**; its 1 Important finding (KaiScheduler never called load_env → ambient brief silently no-ops on fresh agentd launch until panel opened) fixed in 432a256, 253/253 passing. Review minors deferred as follow-ups (also in future_plans.md territory): creds sentinel dormant unless AGENTIC_CREDS_DIR set (plan's home-dir default dropped in Task 5, ratified), muting work-key-death loop doesn't silence its urgent notification (transient, ends Jul 31), theoretical 60s double-tick race (mirrors DigestScheduler). **Remaining: Task 10 only** — live manual smoke (persona starter session, heartbeat/forced-brief/urgent-path checks, bundled never-run Board UI checklist from item 9, RAM gate, docs commit) — needs Suprasidh present, cannot be subagent-dispatched. Then merge + superpowers:finishing-a-development-branch. Two labeled "chore: park pre-existing ..." commits (1711b9a icon padding, b5ac609 distill WIP) hold the old 2026-07-07 working-tree changes so task commits stay sweep-free — revert if unwanted. Still uncommitted: BUILD_PLAN.md, CLAUDE.md, future_plans.md + untracked spec/plan docs; Task 10's docs commit covers BUILD_PLAN/future_plans — same sweep-care applies. Kai ability ideas from mid-session ideation (Masters watcher, stale-project resurrection, morning brief, inbox triage, evidence-based arguing) captured in future_plans.md — brainstorm after Task 10, not before.

## Hard constraints (discovered/confirmed this session)

- `uv run` everything; Python 3.14.6; zero runtime deps in core, pyobjc only under `--extra ui`.
- Brain git ops: NEVER `git add -A` in ~/brain — path-scoped to `tasks/` (`gitops.maybe_commit`), debounced 900s, `agentd:` prefix.
- Tests never touch real brain: `AGENTIC_BRAIN`/`AGENTIC_STATE` env vars → tmp dirs.
- Panels from an Accessory-policy app are INVISIBLE over maximized/fullscreen apps unless `setLevel_(NSStatusWindowLevel)` + `CanJoinAllSpaces|FullScreenAuxiliary`; anchor from `status.button().window().frame()`, never `panel.center()` (caused the "clicked, nothing happened" bug).
- `sleep()`-based timing stalls across macOS system sleep (lost our 30-min sampler at lunch). Digest scheduler must compare wall-clock dates per tick.
- User quota-constrained: subagents default to haiku; Phase 2+ execution is plan-following — cheaper session models are fine.
- Menu-bar icon is ⊙; spike pid printout goes to stdout.
- **PyObjC selector naming:** any `NSObject` subclass method that takes one or more arguments MUST end in a trailing underscore per argument (Objective-C selector-colon convention), e.g. `def setup_(self, x)` not `def setup(self, x)` — PyObjC raises `BadPrototypeError` at class-definition time (import time) otherwise, not at call time. Caught in Task 4 (`CapturePanel.setup`); fixed in code (commit `4a5cfd1`) and in the plan doc itself (`docs/superpowers/plans/2026-07-03-phase2-menubar-hotkey-panel.md`), but **the plan-doc fix is still uncommitted** — commit it alongside Task 5's docs commit, don't lose it.
- **Phase 4 provider split (deliberate, not an inconsistency to "fix"):** the spec says the LLM adapter uses `httpx` uniformly, but Anthropic calls specifically must go through the official `anthropic` SDK (hard rule for Claude API code). Resolution: `AnthropicAdapter` wraps the `anthropic` SDK; `GeminiAdapter`/`OpenAICompatAdapter` use raw `httpx` directly (no such SDK requirement for non-Anthropic providers). All three share one `ProviderAdapter`/`ProviderChain` interface regardless.
- **Gemini/OpenAI-compat model env vars have NO default** (`GEMINI_MODEL_CHEAP/SMART`, `OPENAI_COMPAT_MODEL_CHEAP/SMART`) — `provider_chain_config()` raises `KeyError` if that provider's API key is set but its model vars aren't, on purpose. Model names for both churn too fast (Gemini: `gemini-3.5-flash`/`gemini-3.1-pro-preview` as of this session; NVIDIA NIM catalog changes often) to bake in a default that might already be stale. Anthropic alone defaults to `claude-haiku-4-5`/`claude-sonnet-5`.
- User's actual plan for the dying Anthropic key (2026-07-31): replace with a free Gemini key, or an NVIDIA NIM key (free OpenAI-compatible endpoint, `OPENAI_COMPAT_BASE_URL` defaults to `https://integrate.api.nvidia.com/v1`). `PROVIDER_ORDER` in `.env` controls fallback order — reorder it when the swap happens, no code change needed.
- **Panel network calls must run off the main thread:** a hotkey-summoned `NSPanel` blocking on chat's LLM round-trip (or EventKit's permission wait, which can already take up to 30s) freezes the whole menu bar. Phase 4's panel wiring uses `threading.Thread` + `performSelectorOnMainThread_withObject_waitUntilDone_` to marshal results back — this pattern should be followed for any future panel feature that touches network/slow I/O.
- **`performSelectorOnMainThread_withObject_waitUntilDone_` needs a bound method, not a string selector name.** In this PyObjC/macOS environment, calling it as `self.performSelectorOnMainThread_withObject_waitUntilDone_("setOutput_", text, False)` (string selector) silently never delivers — no error, no crash, the call just returns immediately and the target method never runs. Confirmed via a minimal repro completely unrelated to CapturePanel/EventKit/threading logic (a bare `NSObject` with one method reproduces it). Fix: pass the bound method itself — `self.performSelectorOnMainThread_withObject_waitUntilDone_(self.setOutput_, text, False)`. `PyObjCTools.AppHelper.callAfter(func, *args)` is a safer alternative that does this correctly internally and is available in this venv. Apply this to any future `performSelectorOnMainThread_withObject_waitUntilDone_` call (Phase 5 digest/notifications will likely need one).
- **PyObjC counts INTERNAL underscores toward selector arity too, not just trailing ones.** `def _execute_pending_(self, pending)` raises `BadPrototypeError` at class-definition time — parses as selector `_execute:pending:` (2 args) for a 1-arg method. Multi-word Python-only helper methods on `NSObject` subclasses must drop the trailing underscore entirely (`_execute_pending`), safe since they're never dispatched via ObjC selectors.
- **Accessory-policy apps need an explicit (invisible) Edit menu or Cmd+V/C/X/A do nothing in every text field.** macOS routes clipboard shortcuts through main-menu key equivalents; a menu-less app has none to catch them. See `_install_edit_menu` in `ui/app.py`.
- **The work Anthropic key routes through a gateway with three distinct reliability quirks** (all resolve with the already-planned provider swap, none are app bugs — verified 2026-07-07):
  1. Tool-injecting: wraps calls with its own system prompt + memory tools (~7.9k extra input tokens on a bare request). Recall-phrased questions ("what did I ask you to remember") make the model call an injected tool instead of writing text → `stop_reason: tool_use`, zero text blocks → empty reply. **Confirmed 2026-07-07 evening this also hijacks plain statement-of-fact messages** (repro: `?blue ocean plan 2 is written` → live empty reply; direct-adapter repro of the identical text got `tool_use` calling the gateway's own `memory_save`, sometimes WITH a normal-looking text reply, sometimes without) — either way our `_ACTIONS_RE` never fires so `save_fact` never runs and the fact never reaches `~/brain`. **Don't trust that a chat `save_fact`/`add_task` landed in `~/brain` while this key is active, even when the reply looks normal — check the brain file.** A viable rescue exists (the hijacked `tool_use.input` still carries the extracted content) but is deliberately not implemented — user said wait. Full detail + exact repro in this repo's `CLAUDE.md`.
  2. Caches completions keyed on the literal user-turn text, ignoring the `system` parameter for cache purposes. Confirmed via canary (`system="reply with exactly KIWI555"` obeyed instantly for a reworded message; the exact previously-sent phrase replayed a stale answer across totally different system prompts, ignoring a canary instruction outright). **If a chat reply looks stale after a real fix, reword the test message before concluding the fix failed.**
  3. Cheap-tier calls sometimes ignore their system prompt too and return generic chatter instead of the requested format — caught because `distill.py`'s summarizer got "Let me know what you'd like to do!" instead of bullet lines. Any future cheap-tier structured-output consumer should validate the output shape before trusting/persisting it (see `distill.py`'s bullet-line filter for the pattern).

## Bug state

No open code bugs — Phase 2 (Tasks 1-5) complete, 51/51 tests passing. One bug found and fixed during Task 5's manual smoke test: `parse_capture` (`src/agentic_os/parser.py`) left a stray `!` in saved task text for bang-prefixed relative dates (`!today`, `!tomorrow`, `!<weekday>`) — only the ISO-date branch (`!YYYY-MM-DD`) was stripping the `!`. Fixed with a regression test (`tests/test_parser.py::test_bang_prefixed_relative_dates_strip_the_bang`); see `docs/RAM_GATE.md` for the full writeup.

Phase 3 (Tasks 1-5 + final whole-branch review) complete, merged to main, 65/65 tests passing. One Important finding from the final review fixed before merge: `calendar_source.fetch_todays_events` returned `[]` for both "access denied" and "genuinely no events" — indistinguishable. Fixed by raising `CalendarAccessDenied` instead (commit `f9f5639`), caught separately in `cli.py`'s `plate` branch from the `ImportError` (missing `ui` extra) case. No other code bugs found. One follow-up (not a bug, not a blocker): the manual smoke test couldn't exercise the multi-account calendar display (events from all 3 Google accounts, labeled, sorted) against a real event, since the user had zero real Calendar.app events scheduled on smoke-test day — the one candidate turned out to be a Reminder (`EKEntityTypeReminder`), correctly excluded since `calendar_source.py` only queries `EKEntityTypeEvent`. Re-verify next time a real event exists on each account. See `docs/RAM_GATE.md` Phase 3 section for full writeup.

Phase 4 (Tasks 1-9 code + review) complete, 111/111 tests passing. One real bug found during Task 10's manual panel smoke test, not caught by the automated suite (PyObjC/AppKit behavior can't be meaningfully unit-tested): `/plate` and `?`-chat both appeared to hang forever with no output. Root cause: `performSelectorOnMainThread_withObject_waitUntilDone_("setOutput_", text, False)` in `panel.py`'s `_run_plate`/`_chat_` silently never delivered the call because the selector was passed as a string instead of a bound method (see Hard constraints above for the full explanation and fix). Diagnosed by reproducing the exact panel dispatch pattern outside the GUI (scripted `NSApplication` + background thread), narrowing step-by-step until an isolated minimal-`NSObject` repro confirmed the string-selector call itself was the failure point — not Calendar permissions, not the hotkey manager, not any business logic. Fixed in both call sites (commit pending); retested and confirmed the plate view now renders instantly and chat replies arrive normally. Full panel checklist (plain capture, `/plate`, `?`-chat, `?`-add_task) passed after the fix. RSS idle 103,632 KB / post-chat 174,688 KB, both under the 200MB budget.

Phase 5 (Tasks 1-7 code + review) complete, merged, 128/128 tests passing. Two Important findings caught during task review and fixed before merge (see CLAUDE.md's "Phase 5 additions" for the durable lesson from each): (1) `digest.load_last_fired` didn't catch `TypeError`, so a state file containing valid-but-non-dict JSON crashed instead of returning `None` — fixed with a widened except tuple + regression test (commit `0a24c41`). (2) the scheduler's calendar-fetch handling only caught `CalendarAccessDenied`, not "any other error fetching events" as the design required — any other exception would have suppressed the whole digest instead of degrading to an empty-events one; fixed by widening to bare `except Exception` (commit `d97dc0a`). Also: Task 1's implementer ran in an isolated git worktree, which turned out to be incompatible with this project's git-ignored `.superpowers/sdd/` scratch dir — the implementer's real report was lost when the worktree was deleted, and the reviewer instead read a stale same-named report file left over from Phase 4; the controller reconstructed an accurate report from the diff + re-run tests, and dropped worktree isolation for all subsequent Phase 5 tasks. No further isolation-related issues in Tasks 2-7. Manual smoke test (Task 8) partial: on 2026-07-06, set `DIGEST_TIME` ~2 min out, ran real `agentd`, notification fired with correct content (matching `agentic plate`), confirmed no second fire that day. Deferred by user: calendar-access-denied test, and the full launchd auto-start test (install/kill-respawn/re-login) — planned for right before actually relying on the LaunchAgent day-to-day.

B1 (Tasks 1-7 + final review) complete, merged `53d33b6`, 192/192 tests passing. **No open bugs — full manual smoke checklist passed live on 2026-07-07** (create/move/cancel round-trip against real EventKit; calendar verified empty of test events afterward). Three real bugs found and fixed during live testing, none caught by the automated suite (all are either PyObjC/AppKit or live-provider behavior, same category as Phase 4's smoke-test bug):
1. **Paste/copy dead in the panel** — root-caused by reproducing the panel headless (real threads, real WKWebView, DOM read via `evaluateJavaScript_completionHandler_`) which showed the app-internal pipeline was fine, then testing Cmd+V directly and finding it silently no-op'd. Cause: accessory-policy apps have no main menu, and macOS resolves Cmd+V/C/X/A through main-menu key equivalents. Fixed with an invisible Edit menu (`57dc5cd`).
2. **Chat couldn't see/edit events beyond today** — reported as "no answer at all" (empty overlay), first mistaken for the same-session's known gateway tool-injection quirk, but that hypothesis was falsified via headless repro (a clean CLI call with the same question returned a real reply in ~1s). Root cause found by replaying the user's exact panel conversation headlessly with calendar_write stubbed: `chat_history` was only ever populated with the model's *prose* reply, never the action-result lines ("created: …") — so a create-only turn (no prose) left an empty assistant turn in history, and the model, unaware its own create had run, re-created the event instead of proposing an update on "actually make it 4pm" (verified: two `create_event` calls, zero `update_event` calls, before the fix). Separately, chat context only ever fetched *today's* events (`fetch_todays_events`), so any edit/cancel referencing tomorrow-or-later was structurally invisible regardless of history — added a `fetch_events_range`-backed 7-day "Upcoming events" section to the context pack (`3331c6b`). Both fixed and confirmed via a two-turn headless repro (`create` → `actually make it 4pm` → proposal, not a second create) before asking the user to retest live.
3. **`distill.py` polluting future chat context** — while verifying the successful live test's logs, found `chat_log.md` had accumulated 3 duplicate "what calendar system are you using, could you clarify" entries from the cheap-tier distill call, none of which were real summaries (none started with the `- ` bullet format the distill system prompt demands). This garbage was being grepped back into later chat context by `context_pack.py`'s brain-notes search and was a contributing cause of an earlier "is this a project task or a calendar event" misidentification. Fixed by filtering distill output to only lines starting with `- ` before writing (`c52ddc4`); wiped the already-polluted file (nothing in it was recoverable).

Also documented (not fixed, not fixable in this repo — see Hard constraints): the work Anthropic key's gateway (1) injects its own tools/system prompt causing empty replies on recall-phrased questions, and (2) caches completions keyed on literal user-turn text, ignoring updated system prompts — confirmed by canary test. **This caused real debugging confusion mid-session**: after fix #2 above (upcoming-events window) landed and was verified correct via CLI + a reworded message, retrying the user's *exact original phrase* ("move the B1 smoke event tomorrow to 4pm") kept returning the identical pre-fix answer, momentarily looking like the fix hadn't worked. Root-caused via a canary system prompt (`"reply with exactly KIWI555"`) that was obeyed for a reworded message but silently ignored for the repeated exact phrase. Lesson generalized into a hard constraint above.

**2026-07-07 evening sub-session (housekeeping + B2 brainstorm start).** User reported the live empty-reply symptom again (`?blue ocean plan 2 is written`); root-caused via direct-adapter repro (see Hard constraints, gateway point 1) rather than guessing a prompt fix — confirmed the hijack extends past recall questions, confirmed the fact never reached `~/brain`, and manually saved it (`~/brain/memories/chat_facts.md`, brain commit `774c354`). User declined the code-side rescue fix for now. No other code bugs this sub-session — the rest was the planned `distill.py` breadcrumb feature (TDD, all green) and doc corrections, both described in Build order item 11.

**Uncommitted at handoff (2026-07-07 evening):** `git status` shows `CLAUDE.md`, `future_plans.md`, `src/agentic_os/distill.py`, `src/agentic_os/ui/app.py`, `src/agentic_os/ui/panel.py`, `tests/test_distill.py` all modified, nothing staged/committed. `ui/app.py`'s diff (menu-bar title spacing, 10→3 spaces) predates this sub-session and is unrelated to it — untouched, just still sitting there uncommitted. 210/210 tests passing as of this handoff. User has not asked for a commit yet.

## 2026-08-23 — Dispatch v2: Tasks 1-6 complete, final whole-branch review in flight, Task 7 deferred

**What/why:** Kai can propose (user always approves) an autonomous coding session via
Anthropic's Managed Agents API (self-hosted sandbox), supervised by a new `dispatch.py`.
Design: `docs/superpowers/specs/2026-08-23-kai-dispatch-v2-design.md` (includes a "Known
limitations" section — read it, two residual risks were explicitly presented to and accepted
by the user, don't re-litigate them). Plan: `docs/superpowers/plans/2026-08-23-kai-dispatch-v2.md`.

**Where this actually stands (superseding every earlier note in this section — those described
a since-resolved earlier handoff mid-Task-1 and are stale):** All 6 code tasks are implemented,
individually reviewed, and committed on branch `kai-dispatch-v2` (worktree:
`~/agentic-os/.claude/worktrees/kai-dispatch-v2`, based on `main` at `f3d9fba`, HEAD at
`ee41258` as of this note). Full history — every task, every fix round, every ruling — is in
`.superpowers/sdd/2026-08-23-kai-dispatch-v2/progress.md` inside that worktree (git-ignored
scratch; may be deleted once the branch is finished per the SDD skill's own cleanup step, so
this note plus `git log` are the durable record if that's gone).

**Task 4 (`run_confined_command`, the security boundary replacing the disabled `bash` tool)
was the hard part and deserves its own note if you're auditing this later:** its first regex-based
approach had 5 real bypasses, found before any live use. The user ruled to rebuild it on macOS
`sandbox-exec` (Seatbelt) instead. An adversarial review of THAT then found 2 more live-demonstrated
Critical bugs (a rule-ordering bug that broke real `git commit` inside linked worktrees, and a
profile-poisoning bug letting a dispatch hijack read/write access to *any* git repo on disk,
demonstrated end-to-end against a denylisted path). Both fixed and independently re-verified live
across two full review rounds — not just re-read, actually re-attacked with real `sandbox-exec`
experiments. Don't trust a future "looks done" on this function without equivalent scrutiny.

**The final whole-branch review (Opus, over `f3d9fba..d403f5b`) came back: NOT READY TO MERGE.**
Full findings in the ledger. Two things you need to know before doing anything else with this
branch:

1. **C1 — a whole spec-mandated component was never built, by any of the 7 tasks.** The design
   spec's Architecture section says `dispatch.py` "spawns a local `EnvironmentWorker` subprocess,
   workdir=<worktree path>" — this is what's supposed to actually execute the built-in file
   tools (`read`/`write`/`edit`/`glob`/`grep`) with confinement, per
   `shared/managed-agents-self-hosted-sandboxes.md`'s own worker model. The controller confirmed
   this directly (grepped both the spec and the plan's own task text) — it's real, not a
   reviewer misunderstanding. Practical effect: those 5 tools are enabled with `always_allow`
   and have neither an executor nor a confinement boundary. `run_confined_command`'s Seatbelt
   work (genuinely excellent, twice adversarially reviewed) covers exactly the 6th tool,
   `run_command`. This needs real new implementation before Task 7 can mean anything — Task 7's
   own Step 2 claims a guarantee ("via the read/write/edit tools' own allowed_roots confinement")
   that doesn't exist yet.
2. **C2 — `start_dispatch` has zero exception handling**, and the registry marks a dispatch
   `"running"` before any of the risky work happens. Any failure (a stale worktree dir, a
   subprocess timeout, a missing `sandbox-exec`, any API error) wedges the one-dispatch-at-a-time
   lock permanently — no cancel verb, no startup reconciliation, recovery is hand-editing
   `~/brain/kai/dispatches.json`.

Plus 9 Important findings (registry corruption/atomicity, no teardown of dispatch worktrees, a
read-allowlist gap that breaks `python3` under a uv-managed venv — THIS, not the previously-
suspected Seatbelt profile nondeterminism, is what actually caused the intermittent test flake;
that misattribution is corrected in the ledger — npm still broken, unbounded tool-output size,
persisted agent config never invalidated, no re-check of the allowlist on the resume path, and
more). Read the ledger's final-review entry for the complete list and the reviewer's suggested
commit grouping (one fix for C1, one robustness pass for C2 + friends, one profile-audit pass for
the PATH/npm gaps).

**Do not merge this branch to `main` as-is.** The `run_confined_command` security work is genuinely
strong and has earned real trust through two adversarial rounds — but the feature as a whole
cannot complete a real dispatch yet, and shipping it would put an unenforced security claim (the
SYSTEM_PROMPT tells the agent it's confined, which is only true for 1 of 6 tools) on `main`. This
was flagged to the user before any merge happened, since it came in after they'd already said
"merge everything" — new information should override a stale instruction, not get papered over.

**Task 7 (live verification against the real API) is deliberately deferred, not forgotten.** It
needs real spend, a real target project, and a human present for one step (answering a paused
dispatch). Full plan + the one still-open decision (which project to target) is written up at
`docs/superpowers/plans/2026-08-23-kai-dispatch-v2-task7-live-verification.md` (committed on the
branch, so it merges with everything else) — read that file directly rather than re-deriving the
steps here.

**Two known, believed-non-blocking issues to watch for, especially once Task 7 actually runs
live commands:** (1) `npm install` may be broken under the Seatbelt sandbox (a credential-protecting
read-allowlist narrowing may have made `~/.npm/_cacache` read-only) — pre-existing since Task 4's
first Seatbelt commit; two implementer reports falsely claimed it worked, so don't trust an
unverified claim here again. (2) The Seatbelt profile-generation code iterates a Python `set`
where the resulting rule order is security-relevant (confirmed causing at least one intermittent
test flake) — cheap fix (dedupe via a list instead), not yet applied as of this note.

**Separately, still open from earlier the same day (not part of Dispatch v2):** Ghost Town has
Task 11 built and reviewed but needs the user's own live checkpoint (hold Tab, 2 loop
boundaries) alongside Task 10's still-pending checkpoint — see `~/opencode-projects/Ghost
Town`'s own `future_plans.md`. The Ollama→Anthropic backend swap for Ghost Town's case
generator is a **still-open decision** the user hadn't re-confirmed as of this session.

## 2026-10-14 Kai round 1
- Distill dedupes repeats (9fbfec5). Loops expire via `until=` (e1fe0a5). 9 dormant loops muted. Work-key-death loop removed (key is alive).
- Pushed to private suprxsidh/agentic-os (HEAD e1fe0a5). Open: `test_run_confined_command_still_allows_normal_dev_tools` fails (was failing before this work).

## 2026-10-14 Kai round 5: office morning routine (branch `kai-routines-morning`, not merged, not pushed)
- Code: `office.py` (fingerprint), `routines.py` (gating, run, switches), `ui/countdown.py` (panel), `RoutineScheduler` in `ui/scheduler.py` (60 s tick + wake). Tests: `tests/test_routines.py`.
- Dry-run is the default. Live needs `KAI_ROUTINES_DRYRUN=0` or `--live`. Off switch: `agentic routines off` (file `~/.kai/routines-off`); `on` reverses it.
- Office list: `~/brain/kai/office-macs.txt`. Empty until Suprasidh runs `agentic routines learn-office --confirm`.
- Journal: one line per run, cancel, failure, and one per day for "already ran" skip. Not-office and weekend skips are silent.
- Cancel (live) blocks the rest of the day. Dry-run never sets ran or cancelled.
- Known quirk: on this Mac, `arp` spawned from Python returns nothing, even from a shell script child. So `office.py` also reads the router's DHCP option 224 serial (`ipconfig getsummary`). Whether agentd sees `arp` is not yet checked.
- Live piece: `~/Eagle Eye Networks/videosearch/.vscode/tasks.json` (new, no prior file). Acts only if `~/.kai/morning-go` holds today's date. Needs one "allow automatic tasks" click in Antigravity.
- Not verified: Cancel button click, a real agentd run, the Antigravity launch, `/good-morning` as first prompt via the work key (only `/cost` was tried, no key).
- Next: restart agentd after merge; run two clean dry-runs; then set live.

## 2026-10-15 Kai round 6: routine merged, live mode
- `kai-routines-morning` merged into `main` (fast-forward). Commit a000645 adds the persistent mode file `~/brain/kai/routines-mode`, `agentic routines live|dry`, richer `status` (mode, enabled, office list, last run), last-run record, journal lines for countdown start and cancelled-skip, agentd log line for any non-routine outcome, startup log line.
- `KAI_ROUTINES_DRYRUN` env still overrides the file. Unknown file content means dry.
- Global `/opt/homebrew/bin/agentic` was a stale pip stub (system python 3.14 had no `agentic_os`). Now a shell shim to `~/agentic-os/.venv/bin/agentic`; old stub saved at `~/.kai/agentic.old-stub`.
- Tests: 594 passed, 3 skipped (the known failing dev-tools test passed this run).
- agentd restarted 2026-10-15 11:25 (pid 70077); marker already today, so it skips until tomorrow. Unverified: Cancel click, Antigravity launch, `/good-morning`.

## 2026-10-15 Kai round 8: panel crash and countdown title
- ac332fa: `panel.toggle` falls back (`pick_screen`: window, main, first screen) when the button window has no screen; countdown seconds now in their own label. 598 passed, 3 skipped. agentd restarted (pid 82192, 11:45). Screenshot: `~/brain/kai/shots/countdown-2026-10-15.png`.
- Dry-runs need `KAI_MORNING_FOLDER`, `KAI_HOME`, `AGENTIC_BRAIN`, `AGENTIC_STATE` all set to scratch.

## 2026-11-04 Kai Phase 1: recorder + office volume rule
- Plan: `docs/superpowers/plans/2026-11-04-kai-recorder-volume-rule.md`. Tasks 1-5 built and tested (627 passed, 3 skipped). agentd restarted with `ActivityScheduler`.
- Rule is in observe mode until 2026-11-11 (`observe_until`). Not live. No real muting yet.
- Deferred to Phase 2: browser domain and project folder (need Automation/Accessibility permission).
- Manual step for Suprasidh at home: `agentic routines learn-home --confirm`.
- RAM numbers: `docs/RAM_GATE.md` (Kai Phase 1 section).

## Kai phase 2: managers, notify only (2026-11-05)

Built, commits `bd65595` to `a272425`. 695 tests pass. Seeded 43 managers (13 active, 30 stale). `agentd` restarted, pid 35488, RSS 118 to 148 MB. First live reminder not yet seen. Open: SessionEnd hook entry in settings.json; first real reminder; interface redesign is phase 5.

## Kai phase 5: meeting room (2026-11-05)

Built, commits `69e4368` to `e001e0b`. 748 Python tests and 13 Swift tests pass. Review found 4 bugs, all fixed. agentd RSS about 120 MB. Open: live test of say/broadcast/kai against a real model; SessionEnd hook entry; phase 4 (green-light sessions) not built; real character art later.

Token cut 2026-11-05 (`f95532a` to `c107825`): digest, batched answers, routing prefilter. 765 tests pass.

Reminder delivery 2026-11-06 (`5667bce` to `ddcf02d`): presence gating, hourly repeats until acked, wake/unlock tick. 787 Python and 15 Swift tests pass.

## Kai room rebuild (2026-11-11 to 2026-11-12), head `5d2c3ec`, local `main`, 105 commits ahead of origin, not pushed

Why: Suprasidh quit the room (no memory, no "what it is" text, "go through all" showed 6 of 48). Roadmap: `~/brain/kai/roadmap.md`.

| # | Module | State |
|---|---|---|
| 1 | Memory, about files (`~/brain/kai/about/`), about/status split | ✅ |
| 2 | Ledger `record.py` | ✅ |
| 3 | App updater `apps.py` (Sonora brew, Vorssaint manual) | ✅ (github replace path stub-tested only) |
| 4-5 | Inbox `inbox.py`, CLI, cards, ping tick | ✅ |
| 6 | Push reminder `release.py` + push action | ✅ (real `gh`/push never run) |
| 7 | Evening card `evening.py` | ✅ |
| W | Room layout (one card, "+N more", friendly deadlines) | ✅ (idle CPU not isolated, about 8-12% active) |
| X | Scenario tester `scripts/room_scenarios.py` (53 stub, 14 live) | ✅ |
| Dictation | Mic release fix, repo `~/coding-projects/dictation-agent` | ✅ unverified on his headphones |
| VPN | OpenVPN Connect launches with office morning | ✅ test Mon 2026-11-16 11:00 |
| 8 | Loop runner `iterate.py` (spec: `docs/kai/kai-inbox-spec.md`) | ⬜ after his test |
| 9 | Automation spotter | ⬜ |
| 10 | Weekly drift check in heartbeat | ⬜ |
| T | Terminal port iTerm to WezTerm (spec: `docs/kai/terminal-port-spec.md`, ~420k tokens) | ⬜ waits for his yes |

Constraints learned: see "Standing constraints (set 2026-11-12)" in CLAUDE.md. Known gaps: never clicked through the real window (macOS Accessibility not granted; he said test on Fri 2026-11-13 himself); `claude -p` once logged "Not logged in"; chat memory for managers is thin.

## Phone block 4: Claude sessions on the phone (2026-11-20)
Spec: `docs/superpowers/specs/2026-11-20-phone-claude-sessions.md`. Brain note: `~/brain/projects/agentic-os.md`.
- ✅ 1 Pane CLI and guards. ✅ 2 Relay messages `sessions`/`tail`/`say`, tap rule. ✅ 3 Android Sessions tab. ✅ Transcript reader (Antigravity sessions, read-only). ✅ Bug fixes, titles, Up/Down keys (commit c7928b7). ✅ Work filter and tap keys tested live on his phone.
- ⏳ 4 Alerts: Mac watcher done (`claude_alerts.py`). Phone background check is blocked by the 60 s biometric lock. Needs his pick: A count-only relay peek (needs a Cloudflare deploy), or B Firebase.
- ⬜ 4b Antigravity extension to type into its terminal (see `future_plans.md`; needs his yes).
- ⬜ His own test: Mic and voice. ⬜ Security review before daily use.

Audit 2026-11-23 fixes: H2 4ca64c3, H3 dd1e270, H4 3252027 (brain repo 2fa77820, untrack only, history kept), L2 f2efbf9, L3 9189466, M5 b173c10, M4 534916e, M8 8042d90, L10 22cbae7, H1+L6 0fe4568, M6+M7 afd3028 (new eval ids n01-n12; main session still runs the eval), M3+M1 Mac 7d21433, M1+M2+M3 phone bc0291f, L4+L11 d5d8754, L9 2f25eab, M9 b860d7a (voice sha256 9a5d1fc4...), L5 af4cd41. Batch D not done: M10, L1 (note only).
