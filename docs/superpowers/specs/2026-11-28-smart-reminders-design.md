# Kai smart reminders: design

Decision: a dated reminder gets nudges that grow closer as the deadline nears; an undated one gets a nudge every 3 to 4 days.
Plain code computes the dates. A model only reads his words at capture and writes each nudge line.

## Why

Today the reminder tool (`hands_mac.reminder`) needs an exact time. Past 24 h it saves one dated task and goes silent. He wants nudges "more frequent as new years actually approaches".

## Goals, non-goals, anti-goals

- Goals: fuzzy deadlines, rising frequency, one-tap answers, a quiet window, no new process.
- Non-goals: macOS Reminders, calendar blocks, the loops roster.
- Anti-goals: a nag. At most 2 nudges a day; undated nudges never escalate.

## Approaches considered

| Approach | Verdict |
|---|---|
| A. Halving schedule from a pure function | Chosen. Same input, same dates; easy to test. |
| B. A model decides each tick | Rejected. Costly, untestable. |
| C. Fixed ladder (weekly, then 3-daily, then daily) | Runner-up. Steps jump; more nudges. |

## The schedule function

`plan(start, deadline, effort, settings) -> list[date]` in `nudge_plan.py`. No model, no clock reads.

- Deadline = the last day he can act. "By new yrs" = 2026-12-31.
- `d0` = days from start to deadline. A nudge falls where days left = `d0 // 2**k`, for k = 1, 2, ... down to 0 (deadline day).
- Max gap G: if two nudges are more than G days apart, add one at G. Effort (job size) sets G: S = 14, M = 10, L = 7.
- No deadline: gaps alternate 3 and 4 days, with no end.

| Example | Start | Deadline | Nudge dates | Count |
|---|---|---|---|---|
| Workout plan, effort M | Nov 28 | Dec 31 | Dec 8 (gap fill), 15, 23, 27, 29, 30, 31 | 7 in 33 days |
| No date | Nov 28 | none | Dec 1, 5, 8, 12, 15, ... | 1 per 3.5 days |
| Short | Nov 28 | Dec 1 | Nov 30, Dec 1 | 2 |

Workout: 33 // 2 = 16 days left (Dec 15), then 8, 4, 2, 1, 0. The 17-day gap before Dec 15 exceeds G, so Dec 8 is added.

## Data stored

| Where | Fields |
|---|---|
| Task line, `~/brain/tasks/<file>.md` | `!date` = deadline; `#nudge-<4 hex>` = id tag. Example: `- [ ] Plan a full-scale workout gameplan ... !2026-12-31 #fitness #nudge-a3f9` |
| `~/brain/kai/nudges.json`, key = id | `file`, `start`, `deadline`, `fuzzy` (his words), `effort`, `first_step`, `sent` (list of `{date, card, answer}`), `ignored_run`, `snooze_until`, `state` (active, done, dropped) |
| `~/brain/kai/nudge_settings.json` | `day_start`, `day_end`, `quiet` (list of `{days, from, to}`), `max_per_day`, `undated_gaps`, `max_gap` |

The id is a normal `#tag`, so the menu-bar app reads the line unchanged. Each tick recomputes the plan, so edits apply at once.

## Capture

The `reminder` tool gains optional `deadline` (ISO date), `effort` (S, M or L) and `first_step`, filled by the model. An exact time within 24 h keeps today's path. Else Kai adds the tagged task and the `nudges.json` row. Code writes the reply: "Saved. Deadline 31 Dec; first nudge 8 Dec."

## Delivery

The existing 5-minute `managers.tick` in `agentd` runs it. On a nudge day, the first tick in allowed hours sends it.

1. Code picks due nudges, nearest deadline first, 2 a day at most. The rest wait a day.
2. A cheap model writes one next-step line (120 characters at most). Code adds "N days left". If the model fails, code uses `first_step`.
3. The phone gets card kind `nudge` (or `nudge_overdue`), buttons Done, Snooze, Not needed.
4. The Mac shows a banner when he is present.

| Tap | Effect |
|---|---|
| Done | Marks the task `[x]`; `state` = done. |
| Snooze | 3+ days left: next nudge 1 day later at least. Else 3 hours later. Never past the deadline. |
| Not needed | Rewrites the line as `[x] DROPPED (date, not needed)`; `state` = dropped. |

Ignored = the next nudge is due and the card has no answer. After 2 ignored in a row, the next nudge also buzzes the phone through ntfy (the phone alert service), fixed text "Kai has a reminder", once a day at most. Any tap resets the count.

## Quiet window

- Allowed hours: 09:00 to 23:30.
- Quiet window: Monday to Friday, 11:00 to 17:00. No nudge, banner or buzz inside it.
- A nudge landing in quiet time waits for the next allowed minute.

## Failure cases

| Case | Behaviour |
|---|---|
| Mac asleep | The wake tick sends it. Missed nudges for one task merge into one. |
| Deadline passes | One `nudge_overdue` card, then the undated cadence. |
| Phone offline | The relay holds cards 24 h; app start re-sends them. Undelivered is not "ignored". |
| Task edited | Found by tag. New `!date` re-plans. `[x]`, deleted or untagged: nudges stop. |

## Build blocks

Build in order. N8 and N9 wait for phone blocks U1 to U6.

| Block | Files | Test |
|---|---|---|
| N1 Schedule, allowed hours, snooze | new `nudge_plan.py` | `tests/test_nudge_plan.py` |
| N2 Store, task-file sync | new `nudges.py` | `tests/test_nudges.py` |
| N3 Capture | `hands_mac.py`, `hands.py` | `tests/test_hands_smart_reminder.py`, new eval ids |
| N4 Pick, write, banner, buzz | new `nudge_send.py` | `tests/test_nudge_send.py` |
| N5 Tick call | `managers.py` | `tests/test_managers_nudge_tick.py` |
| N6 Cards: send, re-send, tap route, "drop" answer | `phone_link.py` | `tests/test_phone_nudge_cards.py` |
| N7 Card kinds, labels, third answer | `protocol/.../Phone.kt` | `NudgeCardTest.kt` |
| N8 Third button | `HomeScreen.kt` | HomeScreen unit test |
| N9 Fixed buzz text | `ntfy.py`, `AlertLogic.kt` | `tests/test_ntfy_nudge.py` |

## Left to the builder

Card ids, locks, the nudge-line prompt, logs. After N6, re-capture the workout reminder; remove the hand-added line only after his yes.
