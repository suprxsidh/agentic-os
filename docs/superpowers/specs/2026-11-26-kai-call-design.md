# Kai calls: design

Decision: build the call inside the Kai Android app: a full-screen ring, then a live voice talk.
It costs $0 a month; a phone-network call costs money, needs business KYC and a vendor hears it.
Audit (`docs/KAI_DOCS_AUDIT_2026-11-26.md`): no project questions in calls until bands are fixed (B0).

## Terms

- Full-screen intent: Android's incoming-call screen over the lock screen.
- Call turn: his answer and her reply.
- Inbox: `inbox.py`, Kai's question queue with deadlines.
- Alert service: the app's always-on ntfy stream that plays signed fixed texts.
- DND: Android Do Not Disturb.
- Band: a project's active or stale label.

## Options

| Point | 1. In-app call (pick) | 2. Phone-network call |
|---|---|---|
| Money | $0 | Plivo ₹0.38/min + ₹200/month number; Twilio $0.0496/min + number |
| Setup | Two Android toggles | Business KYC for an Indian number; voice-AI add-on per minute |
| Privacy | Text end-to-end encrypted on the relay | Vendor hears and transcribes audio |

## Call flow

| Step | Who | What happens |
|---|---|---|
| 1 | Mac `call.py` | Picks questions, checks rules, keeps the Mac awake |
| 2 | Mac | Sends signed fixed text "Kai is calling" via ntfy; no question text |
| 3 | Phone | Call-style full-screen ring, 30 s |
| 4 | He answers | The app fetches the first question over the relay |
| 5 | Phone | Piper speaks; the app listens with no hold, stops on 1.5 s silence |
| 6 | Mac | New message `call_turn` answers the inbox item or runs hands; sends the next line |
| 7 | Either | Call ends; a summary card stays |

## When she calls

| Rule | Value |
|---|---|
| Call-worthy | Big inbox item unanswered 2 h after its notification; a build doubt blocking a job; 3+ small doubts over 24 h old |
| Never | Status, reminders, band asks, freelance, EEN |
| Quiet hours | 00:30 to 07:30 |
| Caps | 2 calls a day, 3 h apart, 3 questions, 5 min |
| Skip | Room open, Mac in use, calendar event now |

Rules are code.

## How a call ends

1. All questions answered: "That's all. Bye."
2. He says he is done: hands tool `end_call` judges meaning, no word list.
3. He taps the red button.
4. 5 min pass, or 20 s of silence twice.

## Decline, missed, offline

- Decline: items stay in the inbox; no call for 3 h; two declines end calls that day.
- Missed (30 s ring): the same, plus "Kai tried to call".
- Small doubts still take their default at the deadline.
- Mac lost mid-call: "Lost the Mac", then hang up.

## Battery, always-on cost, privacy

- No new always-on process; the alert service carries the ring.
- Mac: one rule check per `agentd` tick, zero model calls.
- Mic at most 10 min daily; battery under 2% daily.
- The log keeps timings, not words.

## Dependencies, in order

| # | Must exist or be fixed | State today |
|---|---|---|
| 1 | Questions spoken right, not "That did not work, see the screen" | Another agent fixing |
| 2 | Unanswered hands questions (120 s life) move to the inbox | Not built |
| 3 | Mac awake during a call (`caffeinate -i`) | Not built; a sleeping Mac caused the 17 min delay |
| 4 | Signed media-stream alerts live-tested | Built, untested |
| 5 | Piper preload listen test | Built, unheard |
| 6 | `phone_log` stages for `call_turn` | Exist for commands only |

## Acceptance test

Phone locked, screen off, DND on.

| Step | He does | He sees |
|---|---|---|
| 1 | Mac: `agentic call test` | A test question joins the inbox |
| 2 | Waits | Full-screen ring within 60 s |
| 3 | Answers | Within 3 s: "Should the anime app keep its name?" |
| 4 | "Keep it" | "Got it. That's all. Bye." Call ends |
| 5 | Checks Mac | Item answered via call; ledger row; turn time logged |
| 6 | Second test, declines | "Kai will ask later"; item open |
| 7 | Third test at once | Refused: "3 h gap" |
| 8 | Fake clock at 01:00 | No ring |

Pass: 3 of 3 rings under 60 s with DND on; turn median at most 5 s; over 7 real days, at most 2 calls a day and none in quiet hours.

## Build blocks

Cost: 1.5M to 2.0M tokens for B1 to B6 (actual: 940k for 3 tasks). B0 costs 0 here; the project-files spec counts it.

| Block | Files | Order |
|---|---|---|
| B0 Shared audit fixes: project-files B0 and A2 | none here | First |
| B1 Pending to inbox | hands_store.py, inbox.py | After fix 1 |
| B2 Rules, picker, `agentic call test` | new `call.py`, cli.py | With B4 |
| B3 Signed ring text | ntfy.py, AlertLogic.kt | After B2 |
| B4 Ring screen, decline, missed | new CallActivity.kt, AlertService.kt | With B2 |
| B5 Talk loop, `end_call`, awake | Protocol.kt, phone_link.py, call.py, hands.py | After B2 to B4 |
| B6 Acceptance, battery | none | Last |

## Open questions

1. Which Android version? Example: Android 14 needs the full-screen permission by hand. Recommend: read it over adb at build time.
2. Ring on the alarm stream, which passes most DND? Example: DND on in a meeting. Recommend: yes.
3. May a call ask build plans? Example: "Start the service worker build?" Recommend: yes, after project-files B0, A2 and the pilot; today 9 of 46 bands are wrong.

Suggestions (not done): let him call Kai from the app.
