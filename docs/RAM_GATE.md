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

Caveats / follow-ups for Phase 2:
- Toggle-leak check not completed: spike v1's panel was unanchored (center-screen, normal level, no all-Spaces behavior) so user clicks showed nothing; fixed in spike v2 (anchored under status item, NSStatusWindowLevel, CanJoinAllSpaces|FullScreenAuxiliary) but not yet click-tested. Re-run: `uv run python spike/ram_skeleton.py`, click ⊙ 10×, confirm panel drops down under the icon, re-measure RSS.
- Wall-clock timers stall across system sleep — Phase 2's digest scheduler must schedule against wall-clock time on wake (compare dates on each timer tick), not rely on elapsed sleep().
