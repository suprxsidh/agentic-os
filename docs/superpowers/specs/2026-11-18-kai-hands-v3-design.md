# Kai hands v3: plate and tasks, Mac controls, timers, file finder (2026-11-18)

**Answer:** Add 9 tools to `agentic hands`. They wrap what already exists: Kai's task files, calendar, macOS scripting and Shortcuts. No new background process, no new model call.

## Spec card

| Field | Value |
|---|---|
| Trigger | Same Fn voice path |
| Scope | Fixed: the tools below. Stretch: none |
| Mechanism | Existing agentic-os code first. Then `osascript`, `pmset`, `networksetup`, `shortcuts`, `mdfind`, `terminal-notifier -in` |
| Safety | Allowlists for every model-supplied name. Nothing destructive. No new permission asked |
| Idle RAM added | 0 MB |
| Prompt growth | About 500 tokens |

## Probe findings (done before design)

| Need | Direct path found |
|---|---|
| Tasks | `~/brain/tasks/{personal,work,freelance}.md`, one line per task. `brain.py` already writes them |
| Plate | `plate.build_plate`, `render_plate` |
| Calendar | `calendar_source.fetch_events_range`, `calendar_write.create_event` (EventKit, no scripting) |
| Volume, dark mode | `osascript` (volume reads 31 now; appearance is Dark) |
| Any other control | `shortcuts list` works, and `shortcuts run` is the escape hatch for anything native |
| Timers and reminders | `terminal-notifier -in 10m` is delivered by macOS, so no process stays alive. The room's old "remind" path is a stub (it replies "I did not save that reminder"). Apple Reminders is skipped: its permission is per process |
| Files | `mdfind` (Spotlight) |
| Not found | `blueutil` and `brightness` are not installed |

## Tools

| Tool | Args | Does |
|---|---|---|
| `plate()` | none | Banner with the top 5 tasks and events of today |
| `add_task(text, category, due)` | category: personal, work, freelance; due optional date | Appends a line in the task file format. Banner "Added: ..." |
| `next_event(days)` | 1 to 7 | Banner with the next 3 events |
| `add_event(title, start, minutes)` | ISO start time | Creates it on the default calendar. Banner "Added: ..." |
| `mac_control(action, value)` | allowlist below | Runs one fixed command |
| `run_shortcut(name)` | name from `shortcuts list` | `shortcuts run <name>`. Name must be on the list |
| `timer(minutes, label)` | 1 to 600 | Scheduled notification |
| `reminder(text, when)` | ISO date-time, in the future | Within 24 h: a scheduled notification (same as `timer`). Later: one task line with `!YYYY-MM-DD` in the personal task file, which the daily digest already shows |
| `find_file(query, days)` | query text; days optional | Best Spotlight hit, newest first. One strong hit: open it. Several: banner lists the top 3 and asks |

`mac_control` actions: `volume` (0 to 100), `mute`, `unmute`, `dark_mode` (on, off, toggle), `brightness` (up or down, 1 to 8 steps, key presses), `sleep_display`, `wifi` (on, off), `screenshot` (saves to Desktop). Not included: empty trash, shutdown, delete, anything that sends data out.

## Rules

1. Dates come from the model as ISO text. Code parses them and refuses a past start for `add_event` and `reminder`.
2. `add_task` writes only to the three task files and only one line. It never edits an existing line.
3. `find_file` opens a file only in the user's home folder and never runs it. Apps and scripts (`.app`, `.command`, `.sh`) are shown, not opened.
4. `run_shortcut` runs only a Shortcut that exists. It may do anything its author built, so the banner names it.
5. Every handler uses the injectable runner, so tests run no real command.
6. Logs hold tool names only, never task text or file names.

## Failure behaviour

| Failure | Result |
|---|---|
| Calendar access missing | Banner "Calendar access is off for Kai" |
| Unknown Shortcut | Banner names it; nothing runs |
| No file match | "No file found for <query>" |
| Unknown `mac_control` action | Rejected by the allowlist before any command |

## Build blocks

| # | Block | Check |
|---|---|---|
| 1 | `hands_mac.py`: `mac_control`, `timer`, `reminder`, `run_shortcut` | Tests with a fake runner; argv exact |
| 2 | `hands_brain.py`: `plate`, `add_task`, `next_event`, `add_event` | Tests on a temp brain; task line format matches `brain.py` |
| 3 | `hands_files.py`: `find_file` | Tests with fake `mdfind` output |
| 4 | Register tools, prompt text, 12 spoken-style strings | Dry run picks the right tool and args |
| 5 | Live: you say 6 commands | Each does its job |

A different agent than the coder writes the tests, from this spec.

## Open questions

None open. Suprasidh chose: `add_event` creates at once, no Send button; reminders as above.

## Suggestions (not done)

Screenshot-and-describe ("what am I looking at"). Bluetooth control through `blueutil`. Brightness by exact percent. A voice "undo".
