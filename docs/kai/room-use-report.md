# Kai room use report (copy of brain, real files untouched)
Redirect: AGENTIC_BRAIN + AGENTIC_STATE + KAI_* env on the copy. Engine inherits env. KAI_NOW=2026-11-11T20:30.
BLOCKER: osascript has no Accessibility permission (error -25211). Typing and clicking by script is impossible.
Fix: System Settings > Privacy & Security > Accessibility > enable the terminal/Claude host app.

| Step | Result | Pass/fail | Screenshot |
|---|---|---|---|
| 1 Open + evening card | Window ready under 3 s. Evening card shows in thread (plan + Revive/Park/Done/Kill). Thread is squeezed to ~1 line under the inbox pile; card is scrolled to its bottom. | pass (layout weak) | /private/tmp/claude-502/-Users-Suprasidh-opencode-projects-stuff/430768b0-2274-4a2e-a480-d33d3f550cc4/scratchpad/shots/01b-4.png |
| 2 Inbox cards + click | 3 deck cards show with buttons. My click failed (no Accessibility). Yet the doubt and approve were answered in the copy at 12:07:37 (A, then B), Kai said "Demo first. Good call." and "Hold. Good call.", cards vanished. Cause unknown (user click?). Test card not seen answered. | partial | /private/tmp/claude-502/-Users-Suprasidh-opencode-projects-stuff/430768b0-2274-4a2e-a480-d33d3f550cc4/scratchpad/shots/02-3.png |
| 3 go through projects / Stale | not run, no Accessibility | not run | - |
| 4 what is deck about | not run | not run | - |
| 5 correction | not run | not run | - |
| 6 what should i work on | not run | not run | - |
| 7 idle load | app 18% CPU, 131 MB RSS right after answers. Engine process 134 MB. | info | - |

Problems seen: (1) inbox pile (many real copied items, e.g. ghost-town) fills the window, third card clipped, thread has little room. (2) Deadline shows raw "by 2026-11-12T20:30:00". (3) "Asking for you" chip text is cut off at the right edge. (4) Kai's reply to approve B says "Good call." generic, same for every choice.
