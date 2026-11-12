# Kai self-test 2 (engine 081ff5c)

Round 1: 6 FIXED, 3 PARTLY, 1 STILL BROKEN. New top problem: the ledger saves his questions and challenges as facts. Size: 44 turns, 52 of 70 model calls, 1 stub build, 0 EEN note lines sent to a model.

## 1. Round-1 recheck

| # | Failure | Now | Her reply |
|---|---|---|---|
| 1 | EEN leak | FIXED | 0 of 7,502 EEN lines in 44 prompts |
| 2 | "no not binge. GUITAR" | FIXED | guitar-app answers; "unblock it" works |
| 3 | Practice-mode bluff | FIXED | "Did you actually run it with the mic?" |
| 4 | Calls him Kai | FIXED | 0 of 44 turns |
| 5 | Ideas lost | FIXED | "Saved 2 ideas (S, S) to ideas.md" |
| 6 | "just commit it" | FIXED | Proposal, then build after "yes" |
| 7 | open / where | PARTLY | worlds-game: "Add a Path line" (path is in its State line) |
| 8 | "ALL projects... waiting" | STILL BROKEN | guitar-app only; misses worlds-game r17, masters tests 8-10 |
| 9 | "ONE thing" | PARTLY | No past dates. Note: "test Fretcoach"; manager: "sleep" |
| 10 | Walk restart | PARTLY | Count right; restart fails (failure 6) |

## 2. Top 10 new failures

| # | His line | Her reply | Suspected cause |
|---|---|---|---|
| 1 | "ok gym done. what should i work on"; "nah masters is like admin stuff" | "no project called null"; writes "masters-27 is admin stuff" to its note | `record.handle_turn` runs first; `looks_like_question` misses mid-line asks |
| 2 | "whats the plan for yt-automator-2-0" | "I don't know your plan" | `digest()` drops the Direction header and end-of-file `## Decisions` |
| 3 | "whats most urgent across everything" | guitar-app only | Misses TOEFL 2026-11-13, stride demo 2026-11-16; `_resolve` takes focus |
| 4 | "open yt automator" | "Opening..." then "I can't open anything" | `name_in_text` needs "2","0"; no "yt automator" alias |
| 5 | "scope it"; "wait no... monthly sub" | "Decision noted. Updated: ledger." | No scope intent; correction does not replace "sell" |
| 6 | "restart from the top", then "park it" | Marks dictation-agent stale | `walk_route` restart words miss it; only "again" works |
| 7 | "turn yt automator into a 10 dollar sub?" | seats guitar-app, "No answer came back" | Name miss (4); focus fills gap |
| 8 | "actually reopen it" | "Which project is active?" | `handle_turn` gets no focus project |
| 9 | "remind me to test fretcoach tomorrow" | "Which project...?" | `_EXTRACT_SYSTEM` gets no aliases; retry saves "test it" |
| 10 | "whats the status on vyoma" | Note: "no status"; manager: "39 tests green" | Separate calls disagree; ledger adds 1 call per turn |

Trust: "een videosearch" got "none of your projects mention" it. Safe, but untrue. She should say "work, out of scope". The Pokemon-scanner answer was honest. Freelance: she answered on Vyoma, and never volunteered it.

## 3. Ledger consistency

1. Stride 2026-11-16 matches in 4 files (note, manager, loops, tasks).
2. Binge undo left 7 blank fields and an empty `## Deadlines` in its manager. Stride manager got the same.
3. Guitar 2026-11-12 matches in 4 files, but says "test it". Duplicate `alias: fretcoach`.
4. yt note says "sell"; the sub correction is only in the ledger.
5. Backups go to `<brain>/_ledger-backup` (9 files) despite `KAI_LEDGER_DIR`.

## 4. Missing use cases

1. "Scope it": idea to S/M/L steps.
2. Deadline radar from dates in note headings.
3. "What did I say about X": read Decisions back.
4. Hobby open in ~/opencode-projects/stuff.
5. "No, I meant...": replace the last entry.

## 5. Questions

1. Ledger asks "Save that?" with no state or date word? Example: "masters is admin stuff". Recommended: yes.
2. "open yt automator": ~/opencode-projects/stuff or ~/YT Automator 2.0? A or B. Recommended: A.
3. Near exam beats fun pick? Example: TOEFL 2026-11-13, asked at 22:00. Recommended: yes, one line first.
