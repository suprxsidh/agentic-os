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
