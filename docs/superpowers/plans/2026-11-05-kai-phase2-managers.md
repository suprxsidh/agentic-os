# Kai Phase 2: Managers, notify only — Plan

**Answer:** Build one manager file per project in `~/brain/kai/managers/`. A zero-LLM check finds due managers. Only due ones call Haiku, then `agentd` sends a macOS notification. Nothing runs work. Nothing nags.

**Spec:** `docs/superpowers/specs/2026-11-04-kai-ambient-audit-and-managers-design.md`, section 6.
**Proof of done:** one real reminder per band, seen on the Mac.

## Spec card

| Item | Value |
|---|---|
| Delivers | Manager files, band cadence, notifications, deferred "at home" reminders |
| Does not deliver | Green-light work sessions (phase 4), learning loop (phase 3), interface |
| RAM | Idle RSS stays at or under 200 MB. Target +5 MB. |
| Tokens | 200k per day across all managers (his decision, 2026-11-04). Past that, Kai asks first. |
| EEN | EEN manager plans tickets and timing only. EEN content never leaves the laptop. |
| Safety | No window titles or file contents stored. Haiku sees only the manager file and the project's `BUILD_PLAN.md` head. |

## Bands and cadence

| Band | Reminder cadence |
|---|---|
| Active | After each Claude session ends in that project, plus test results |
| Stale | Every 4 days |
| Blocked stale | Once a month |
| Completed | "Anything to add?" every 45 days |
| Hard completed | Silent |

## Tasks

| # | Task | Files | Test |
|---|---|---|---|
| 1 | Manager file format: band, last contact, pending asks, deferred reminders, notes. Tolerant parse; corrupt file resets, never crashes `agentd`. | `managers.py` | pytest |
| 2 | Due logic. Pure Python, zero LLM. Input: files plus today's date. Output: list of due managers. | `managers.py` | pytest, one case per band |
| 3 | `SessionEnd` hook writes a marker file. The heartbeat reads it and updates `last contact` for Active managers. | `~/.claude/hooks/`, `managers.py` | pytest plus one real session |
| 4 | Haiku writes a one-line reminder for each due manager. Sum usage per day in `~/brain/kai/managers/usage.md`. Stop at 200k. | `managers.py` | pytest with fake provider |
| 5 | Delivery: macOS notification. "Not now, at home" stores a deferred reminder. It fires on the next home detection from `places.py`. | `managers.py`, `ui/scheduler.py` | pytest, then live |
| 6 | Band-change suggestions ("no work for 25 days, move to stale?"). He confirms; Kai never moves a band alone. | `managers.py` | pytest |
| 7 | `ManagerScheduler` in `agentd`, same pattern as `ActivityScheduler`. Add `agentic managers status\|bands`. | `ui/scheduler.py`, `ui/app.py`, `cli.py` | import check, RSS after 30 min |
| 9 | `agentic managers seed`: one file per `~/brain/projects/*.md`, band by the 30-day rule. `agentic managers reply <project> <word>` sets band or defers (words: `active`, `stale`, `blocked`, `done`, `closed`, `home`). | `managers.py`, `cli.py` | pytest |
| 8 | Live check: one reminder per band. Update `CLAUDE.md` (150 words or less) and `BUILD_PLAN.md`. | docs | evidence in chat |

## Review focus

1. Hard completed projects must produce zero calls and zero notifications.
2. A manager must not fire twice in one cadence window, even after an `agentd` restart.
3. The 200k cap must hold when two managers are due at once.
4. The EEN manager must never include ticket text in a notification.

## Decisions (his, 2026-11-05)

1. First bands: every project untouched for more than 30 days starts Stale. The rest start Active. He tells each manager later whether to close it or update its status. "Touched" = the later of the last git commit and the brain note's modified date. Task 9 seeds them.
2. Interface: he wants to redesign Kai's interface (spec phase 5). He does not use it for scheduling or reminders. Phase 2 replies use a CLI command, `agentic managers reply <project> <word>`. The panel is not touched.
3. No wait for the 2026-11-11 observe window. Build now.

## Added by me (my calls)

- Throttle: at most 2 reminders per day, oldest first. Seeding makes most projects Stale at once; without this, the first day would send dozens.

## Suggestions (not done)

- None.
