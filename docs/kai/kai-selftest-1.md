# Kai self-test 1 (engine afd2118)

He would quit after round 2. Kai drops his corrections, loses his ideas, and says "I can't" with no next step. Test size: 35 turns, 47 of 70 model calls, 0 builds started. No bluff on coding hours.

## Top 10 failures (worst first)

| # | His line | Her reply | Suspected cause |
|---|---|---|---|
| 1 | any router turn | (no leak in replies) | `is_een` misses `yt-automator-2-0`, though its note says "work project". Its line goes into about 20 router prompts. Fix `_WORK_MARKERS` in managers.py. |
| 2 | "no not binge. GUITAR. fretcoach" | binge-butler answers again | `_PRONOUN` matches a leading "no"/"that", so the focus project wins. `name_in_text` needs "guitar" AND "app". Also: "then unblock it" lists 3 random projects (`kai_act` ignores focus). |
| 3 | "guitar-app. did i test practice mode" | "Yes, you did... 19 of 19 vitest tests green" | Bluff: unit tests are not the live test. `_MANY_SYSTEM` has no "unsure: ask him" rule. |
| 4 | "ok gym done. what should i work on" | "Good work finishing the gym, Kai." | Router note calls him Kai in 7 of 35 turns. `_ROUTE_SYSTEM` says "speaks to him as Kai". |
| 5 | "2 ideas... remember both for later" | talks about unit tests, then "I can't store anything" | No capture intent in `kai_route`. No ideas file. |
| 6 | "can u just do it urself" / "just commit it for me" | "I can't build or change anything from here" | BUILD exists only in `say()`. The room path (`say_many`) forbids it. No handoff. |
| 7 | "k open it" / "where is it like the folder" | "I can't open anything" / "I don't know where the folder is" | `digest()` drops the path line (`~/coding-projects/guitar-app`). No open action. |
| 8 | "ALL projects. which ones are waiting for me to test" | guitar-app only | Missed the binge-butler Netflix fix and the worlds-game test list. Router sees only `_what_line`. Laziness and binge-butler are 2 managers for 1 app, so "netflix?" got "I don't know". |
| 9 | "just tell me what to do tonight. ONE thing" | ariana-world (birthday passed 2026-11-06) | Picks chase past deadlines and folders (first pick: `opencode-projects`). Note and answer contradict. |
| 10 | walk: "restart... from the top", then "stop" | "You marked 1 project." (he marked 2) | `walk_start` resets the count. "how many left" exits the walk. "Which one do you green-light?" shows in 9 of 35 turns. |

## Missing use cases (hobby side)

1. Idea inbox: save an idea with a size guess, review weekly. S
2. Test checklist from the plan before a test night. S
3. "Where did I stop": last session's 3 lines plus a resume command. S
4. Alias merge (Laziness = binge-butler). S
5. Kai runs the loop, pings him only to approve. M
6. Gym-aware 22:00 start: one 30-minute task. M
7. Past-deadline sweep: "ariana-world date passed: close it?" S
8. Phone voice note to the inbox, tagged by project. L

## Questions for him

1. Where does "remember this idea" go? Example: "gym roast bot" goes to `~/brain/ideas.md` sized S. Recommended: one ideas file, read back on Sundays.
2. May "just do it" start a sonnet build with no second yes? Example: "commit the Netflix fix". Recommended: yes for S tasks under $1, ask first above that.
3. Walk-through: 5 stale projects per screen, or 1? Example: "5 stale: boardom, vlm, gesturejam...". Recommended: 5, oldest first.
