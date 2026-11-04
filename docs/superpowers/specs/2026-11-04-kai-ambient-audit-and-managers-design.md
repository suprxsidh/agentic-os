# Kai ambient audit, learning loop and project managers — design

**Decision:** Kai records how Suprasidh works, finds repeated manual chores, and proposes fixes. Kai keeps a fix only if measured manual effort drops. A manager per project reminds him by project state and runs approved work.
**Status:** draft for approval, 2026-11-04. The interface (manager chat, relay of Claude's questions) is out of scope here and comes last.

## 1. Why

- Target: friction he does not notice, such as muting at the office by hand daily.
- Source: Meissner et al., npj Comput. Mater. 2026. Take propose, strict measured check, and "adaptive mode" (solved cases leave the pool).
- From CopilotKit/OpenDots take only "Automatic Learning". Do not install it.

## 2. Goals, non-goals, anti-goals

| Goals | Non-goals (v1) | Anti-goals (failure even if it works) |
|---|---|---|
| Passive recording, zero user action | Phone notifications | Nagging (he deletes a nagging companion) |
| Proposals backed by counted evidence | Screenshots, screen OCR, keylogging | RAM bloat past the 200 MB idle limit |
| Per-project managers with state-based cadence | Idea capture (he parked it) | EEN content leaving the laptop |
| He approves every rule and every work run | The interface layer | Anything running without his green light |

## 3. Constraints (from agentic-os CLAUDE.md, still binding)

- Idle RSS 200 MB or less for all of Kai. The recorder adds 10 MB or less (target).
- All Kai state in `~/brain`, human-readable. Nothing app-local.
- Anti-nag roster rule: rotation, no hard caps, only "drop it" mutes.
- Never `--dangerously-skip-permissions`. Kai never marks work done; only he does.
- All LLM runs use `claude-work-no-mods` headless (`-p`) for now (his decision, 2026-11-04). Haiku for manager thinking; Sonnet or Opus for approved work sessions.

## 4. Part A: recorder

A new module in `agentd`. It logs events, not content.

| Event | Fields kept |
|---|---|
| Frontmost app change | app name, category (editor, terminal, browser, chat, other), project folder for editors and terminals |
| Browser focus | domain only |
| Network change | office / home / other (reuse `office.py` gateway-MAC check; add a "learn-home" step) |
| Audio | output device change, volume change, mute change |
| Sleep and wake | time |

- Full window titles are never saved (my call, to keep EEN detail out).
- Storage: `~/brain/kai/activity/YYYY-MM-DD.jsonl`, kept 90 days, never git-synced. My call.
- Also read in place: `~/.zsh_history`, `~/.claude/history.jsonl`, `pmset -g log`, Arc domains, `knowledgeC.db` after Full Disk Access.

## 5. Part B: learning loop

Runs nightly beside `autojournal`. No daemon work in the day.

| Step | What happens |
|---|---|
| 1. Mine | Pure Python, zero LLM. Find action sequences repeated in the same context on 5+ of the last 14 days. |
| 2. Propose | Haiku writes a one-line proposal with the evidence count. Kai relays it. |
| 3. Approve | He says yes or no. A no is remembered, so Kai does not re-propose it. |
| 4. Run | `agentd` executes the rule. |
| 5. Check | Count his manual overrides for 14 days, compared with the 14 days before. |
| 6. Keep or revise | Overrides down 70% or more: keep, and the pattern leaves the mining pool. Otherwise Kai revises once, then drops it. |

- Rules are declarative files in `~/brain/kai/rules/`: trigger, condition, action, version history, and scores.
- v1 actions are a fixed list: set volume, open app or folder, run a named routine, run a named shell command he approved, notify. A new action type needs a normal build session. My call, for safety.
- First candidates from the 2026-11-04 log mining (evidence in the scratchpad report):
  1. Watchdog for EEN port-forwards and Triton (174 prompts over 44 days).
  2. Notify when a long job ends (149 "eta?" prompts over 55 days).
  3. Office mute unless headphones; unmute at home (his request).

## 6. Part C: project managers

One manager per project. Each manager is a file, not a process: `~/brain/kai/managers/<project>.md`. It holds the state band, last contact, pending asks, deferred reminders and notes. It reads the project's `BUILD_PLAN.md` and `~/brain/projects/<project>.md`.

| Band | Cadence |
|---|---|
| Active | Update after each Claude session in that project ends, plus test results |
| Stale | Reminder every 4 days (my call) |
| Blocked stale | One reminder a month |
| Completed | "Anything to add?" every 45 days (he said 1-2 months) |
| Hard completed | Silent. He can message the manager to wake the project. |

- The zero-LLM heartbeat picks due managers. Only those call Haiku.
- Delivery: macOS notification. Kai can relay any manager message.
- "Not now, do it at home": the manager stores a deferred reminder. It fires on the next home detection.
- Managers suggest band changes, for example "no work for 25 days, move to stale?". He confirms.
- Green-light work: the manager proposes a task. After his yes, it starts `claude-work-no-mods -p` in the project folder. Claude's questions wait for the interface layer; until then, a blocked session notifies him and stops.
- Initial bands: Kai proposes from the log-mining report (7 stalled, about 15 dead), and he confirms in one pass.
- EEN manager: plans tickets and timing only. He stays hands-on.

## 7. Build order

| Phase | Delivers | Proof of done |
|---|---|---|
| 1 | Recorder + office volume rule | RSS measured after 30 min idle; volume changes at office and at home |
| 2 | Managers, notify only | One real reminder per band, seen on the Mac |
| 3 | Learning loop | One mined proposal approved and scored after 14 days |
| 4 | Green-light work sessions | One approved session runs and reports |
| 5 | Interface (separate design) | — |

## 8. Left to the builder

Event APIs (NSWorkspace, CoreAudio or polling), the mining algorithm and file formats.

**Settled after builder check (my calls):**
- Override: he reverses or adjusts the rule's effect by hand within 30 min. Example: rule mutes at 09:42, he unmutes at 09:50 without headphones, so 1 override.
- Baseline: the recorder observes 7 days before the volume rule turns on. Later rules use the 14 days of recorder data before approval.
- Runner: `agentd` (launchd agent, about 50 MB now) hosts the recorder and the rule executor.
- Answer path before the interface: macOS notification, then he replies yes or no in Kai's existing hotkey panel.
- Session end: a Claude Code `SessionEnd` hook writes a marker the manager reads.
- Token usage: read from `-p --output-format json` usage fields, summed per day in `~/brain/kai/managers/usage.md`.

## 9. Decisions (his, 2026-11-04)

1. EEN: the "no dispatch in EEN folders" rule stays. The EEN manager plans only. Exception: the port-forward/Triton watchdog runs restart commands locally; Haiku sees only up/down status.
2. Token cap: 200k tokens per day across all managers. Past that, Kai asks first.
3. Green-light sessions use `claude-work-no-mods -p` (he said "ur call"; I chose it). Dispatch v2 code stays untouched.
