# Kai meeting room (phase 5 interface) — design

**Answer:** A laptop-only window where you act as a hands-off CEO. Each project manager sits at a table as a character. You talk to all, to one, or through Kai. Managers ask you for time. Nothing runs without your yes.

## Spec card

| Item | Value |
|---|---|
| What | One window: meeting table, "asking for you" strip, one input bar |
| For | Suprasidh, picking projects by mood each night |
| Scope | Laptop only. No phone, no always-on agents (decided 2026-11-05). |
| Builds on | Phase 2 managers: `~/brain/kai/managers/<project>.md`, 2 reminders a day, 200k tokens a day |
| Characters | Emoji placeholders now. Real character art later, animated like Oswald in OswaldBar. |
| Done when | You ask "any games to polish before the party?" and the right managers answer, then you green-light one |

## Goals, non-goals, anti-goals

| Goals | Non-goals | Anti-goals (failure even if it works) |
|---|---|---|
| One place to talk to every manager | Phone, voice, calendar UI | Feels like Slack or a chat app |
| Managers own their deadlines | Always-on agents | Managers start work alone |
| Kai routes by intent | Real character art in v1 | Dozens of managers talking at once |
| Each manager has a personality | Idea capture | Nagging: the 2-a-day reminder limit stays |

## How it works

1. **Three ways to talk, one input bar.**
   - Everyone: each manager answers from its own project, for ideation.
   - One-on-one: a normal chat with one manager.
   - Via Kai: she picks the managers that fit, collects short answers, and brings back a ranked list.
2. **Example.** You say "party tonight, any games to polish?" Kai reads each manager file. She seats the social and game projects, such as `worlds-game` and `outlier`. Each answers in one line. She asks which one you green-light.
3. **Managers ask you.** A manager with an ask (for example "tonight?") moves to the "asking for you" strip, oldest ask first. Stale managers sleep until they have an ask.
4. **Deadlines.** Each manager adds and tracks its own deadlines in its file. It brings one to you when it matters, through a notification and the strip. The calendar is not something you check.
5. **Green light.** You say yes or stop. Yes lets the manager start a work session (phase 4). Stop parks the project.
6. **Personality.** Each manager has a `personality` line in its file, taken from its character. Emoji stand in now.

## His decisions (2026-11-05)

Laptop only. Managers as characters, emoji first. Layout = office-floor cards plus inbox strip, not a chat room. Kai disperses instructions. Quotes are in `records/decisions.md`.

## My calls (check these)

- **Technology:** the window is a native Swift app (SwiftUI, like OswaldBar) that reads and writes the plain manager files. Python `agentd` stays the engine. Why: animation, and Kai's mind stays portable.
- **Deadlines live in the manager file.** Calendar write is optional later.
- **A new project gets a manager** when its brain note appears. `outlier` has no brain note yet, so it has no manager.
- **Chat model:** the same as phase 2 (`claude-work-no-mods -p`, Haiku for short lines).
- **Real cartoon art** is for your own use only. Do not share builds that bundle it.
- **What a manager reads to answer:** its own file, its brain note, and the first 40 lines of the project's `BUILD_PLAN.md`. Same as phase 2.
- **EEN projects** sit at the table by name, with their deadlines. They never call a model. Their lines are fixed text.
- **Green light in v1** only records "yes" or "stop" in the manager file and shows it. Starting a session is phase 4, which is not built.
- **Window to engine:** `agentd` has no socket or HTTP interface today, only the `agentic` CLI and the files. The window shells out to new `agentic managers` verbs and reads the files.
- **Asks** are a field in the manager file. A reply word or a green light clears it.
- **Seats:** at most 6 managers sit at once: those asking, those Kai picks, and those you call. The other managers wait off screen. The table has no 43-person crowd.

## Left to the builder

Window framework details, animation method, how the window talks to `agentd`, how Kai's routing prompt reads manager files, file format for deadlines.

## Decided (his, 2026-11-05)

1. The meeting room replaces the old ⌥Space panel. The menu-bar icon opens the meeting room.
2. Live chat gets its own 100k tokens-a-day cap, apart from the 200k for reminders.
3. `outlier` gets a brain note and a manager (done).
