# Kai room: from dumb to Jarvis

Decision: feed Kai a 100-word "about" file per project and use the cheap tier (haiku). It scored 6 of 6, at the same cost as today.
Then build 3 slices: she knows projects, she speaks first, she acts.

## Spec card

1. What: the Kai meeting room (`KaiMeetingRoom.app`, `meeting.py`) he opens every night.
2. User: Suprasidh. Nights, no routine, picks by pull, 48 projects.
3. Root cause of "dumb": bad context, not a weak model (Part A).
4. Opening: Kai speaks first with one code-built card. 0 model calls, instant.
5. Memory: this chat (room log, last 30 min) and last night (journal entry).
6. Tonight: 3 ranked picks, each with a reason and a 10-minute first step.
7. Stale: one stale project per night, 4 buttons.
8. Actions: open project, start build, log decision, set reminder, mark state.
9. Cost: about 1.4k tokens per turn on haiku; 20 turns = about 28k of the 100k daily cap.
10. Never: work notes to a model, more than 1 unasked nag a night, invented facts.

## Capabilities and Jarvis closeness

"Now" = buildable this week. "1 month" = needs new parts. "Not yet" = beyond this stack.

| # | Capability | How | Jarvis rating |
|---|---|---|---|
| 1 | Knows what each project is | About file + haiku (Part A) | Now |
| 2 | Remembers this chat | Engine reads room log (decided) | Now |
| 3 | Speaks first, useful line | Code builds card from managers, journal, room log | Now |
| 4 | Picks tonight's 3 | Code ranks: user-only steps, deadlines, last touch | Now |
| 5 | Un-forgets stale projects | One stale card a night (stale first, decided) | Now |
| 6 | Start a build | `builds.start_job` exists | Now |
| 7 | Log a decision | Append line to project note | Now |
| 8 | Open a project | `open -a` exists in routines | Now |
| 9 | Set a reminder | Loop line with `until=`, shown on next open | Now (small) |
| 10 | Remembers last night | Distill room log into journal at idle | 1 month |
| 11 | Argues with dated evidence | Cites journal and decisions with dates | 1 month |
| 12 | Speaks out loud | `kai-lite-voice`, opening line only | 1 month |
| 13 | Knows what he is doing now | Phase 1 activity recorder, open repo | 1 month |
| 14 | Interrupts mid-work with the right fact | Needs live context, timing | Not yet |
| 15 | Voice in, always listening | RAM and privacy cost too high | Not yet |
| 16 | Sees the world (glasses) | Step 2 body | Not yet |

Limits: each `claude -p` call takes 2 to 5 s, so opening never waits on a model. She remembers only what files hold.

## Part A result

Question: "what is <project> about, in detail", for air-drums, deck, FinTrack, stride, anilist-continue, guitar-app. 24 calls on a brain copy (deleted).

| Way | Right and specific | Invented facts | Tokens in / out (avg) | Cost per 1,000 answers |
|---|---|---|---|---|
| A0 engine today (digest, haiku, 1-3 sentences) | 2 of 6 | 0 | 1,199 / 317 | $0.40 |
| 1. about.md + haiku | 6 of 6 | 0 | 984 / 400 | $0.40 |
| 2. digest + sonnet | 1 of 6 | 0, but guesses ("suggests a tracker") | 1,055 / 321 | $7.43 |
| 3. about.md + sonnet | 6 of 6 | 0 | 964 / 292 | $6.78 |

Winner: way 1. Sonnet on the digest still failed air-drums and anilist-continue: no model fixes missing facts. Way 3 reads smoother but costs 17 times more. Data: `jarvis-exp/` (`results.jsonl`, `about/`).

## The 3 slices for tomorrow night

| Slice | What he sees | Work | Files |
|---|---|---|---|
| 1. She knows | "what is air drums" gets a real answer. "and the other one?" works. | Plan fixes 1 to 4. About files: one haiku pass, 80 to 120 words each, he skims. | `meeting.py`, `managers.py`, `~/brain/kai/about/*.md` |
| 2. She speaks first | On open: "Evening, Suprasidh. Last night: air-drums, dot jumping to your lips. Tonight: 1. guitar-app, 5-min live test, 123 days waiting. 2. deck, smoke test. 3. stride, first phone test. Graveyard minute: vault-logic. Revive, park, done, kill?" | Code only, 0 tokens | `meeting.py` (new `opening()`), `RoomViewModel.swift`, `ThreadView.swift` |
| 3. She acts | "open deck" opens the folder. "remind me tomorrow to test fretcoach" adds a loop and shows it on next open. | Two new actions, code-checked | `kai_actions.py`, `loops.py` |

Each slice ships alone. Slice 1 goes first.

Never: send blue-ocean, emergein-ainvcf-app, Eagle Eye Networks or Intern Projects notes to a model (plan fix 9 goes first). Never call sonnet unless he asks for depth. Never claim an action code did not run.

## Open questions

1. Should about files be 80 to 120 words, not 1 to 2 sentences? Example: the 106-word deck file scored right; the 1-line digest title did not. Recommend: yes.
2. Kai speaks first on every open, or only the first after 18:00? A or B. Example: he opens it 5 times a night. Recommend: B.
3. Opening card: code-only, or one cached haiku line? A or B. Recommend: A first.
4. What does "open <project>" open: Antigravity, or iTerm with claude in the folder? A or B. Recommend: B.
5. How many unasked pushbacks per night? Example: "18 active projects; this is a 19th." Recommend: 1.
6. Speak the opening line aloud with kai-lite-voice? yes/no. Recommend: no, for now.

Suggestions (not done): a "what Kai used" chip under each reply that lists the files she read.
