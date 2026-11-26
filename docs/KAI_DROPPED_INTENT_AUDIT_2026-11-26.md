# Kai dropped-intent audit, 2026-11-26

Answer: 10 more places drop part of his words. Root cause: the tool schema holds only type and required; ranges, units and counts live in RULES prose.

## (a) Findings, most often hit first

| # | Tool | What is dropped | Generic fix | Size |
|---|---|---|---|---|
| 1 | mac_control volume | "up twice", "much louder": always one notch of 10. Brightness takes steps. | One "direction plus steps" value for all relative actions. | S |
| 2 | transport next/prev | Each press re-picks the player; press 2 can hit Sonora. Unverified. | Pick the target once; verify N changes. | M |
| 3 | Any chain | A step that asks ends the run; later steps vanish. | Save the remaining steps with the question. | M |
| 4 | Coverage check | "skip 2": "2" in covers, not args. | Model lists quantities per step; code checks args hold them. | M |
| 5 | transport volume | "Music louder" fails; no value runs bare `sonora volume`. Eval h42 expects "up"; schema rejects it. | Same relative form as #1; reject a missing value. | S |
| 6 | timer | Whole minutes: "30 second timer" fails or rounds. | Accept seconds; say any rounding. | S |
| 7 | State tools | No undo: results say "volume up", not the old level. | Return before/after values. | M |
| 8 | next_event | Shows 3 events, hides the rest. | Say "and N more". | S |
| 9 | whatsapp_send x2 | One pending slot: draft 2 overwrites draft 1. | Queue drafts, or ask first. | M |
| 10 | reminder | Over 24 hours: a task, clock time silently dropped. | Keep the time, or say so. | S |

## (b) Design checklist for new tools

1. Schema holds each arg's range, unit, default; prompt text is generated from it.
2. Actions take a count; levels accept relative values.
3. Never clamp, round or truncate in silence.
4. Return before and after state, so "again" and "undo" work.
5. A verifier reads the effect back, counts included.
6. Add eval cases with args_contain: count, unit, relative, "both", chain with a question.

## (c) Not checked

claude_in_wezterm, arc_open, add_event, find_file picker, phone path, hands_spoken, live logs.
