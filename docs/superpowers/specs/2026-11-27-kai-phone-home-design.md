# Kai phone home screen: design

Decision: rebuild the phone home screen in 6 small blocks, built by Kai. Layout B ("Glance") with the live voice-level bar from layout C.
Voice fix is a separate block after we measure.

## Why

Suprasidh wants less friction. On opening the app he wants updates first, a big talk button with a textbox, and a small Ping button always on screen. Today the keyboard hides card buttons, old cards cover new ones, and the screen shows debug text. Voice only hears him when he shouts.

## Goals

- Updates first: one card, newest on top, "+N more".
- Big hold-to-talk button, textbox below it, Kai's last reply under that.
- Ping always visible, with a dot: Mac on, asleep (with time) or queued.
- One running-work line (stage, step, minutes left) from the shared progress tracker.
- Buttons Logs, Sessions, More. Fingerprints and setup move under More.
- Logs coloured: grey info, blue running, amber waiting, green done, red failed, white bold his own. Each line also gets an icon.
- Haptics on send, approve and error. Notifications with Approve and Deny.

## Non-goals

- Galaxy Watch (later).
- A new look for the Sessions screen.
- Any server change except the two named below.

## Anti-goals

- Colour as the only signal.
- A card button the keyboard can hide.
- A card that shows once and then never returns.

## Constraints

- Kotlin, Compose, one `MainActivity.kt` (669 lines) today. Keep Android 8+ working as now.
- Kai builds every block. Each APK build and install asks his approval (a card on the phone).
- No regex on his text (tests/test_no_word_routing.py). Doc and code style as in CLAUDE.md.
- Memory cap 6 GB for any run.

## Approaches considered

| Approach | Verdict |
|---|---|
| A. Small blocks on the same screen | Chosen. Each block tests and installs. The old screen works until the end. |
| B. One big replacement | Rejected. One bug breaks the app. Hard for Kai to retry. |
| C. Mockups first, then A | Done: he picked layout B with C's level bar. |

## Blocks

| Block | Does | Files |
|---|---|---|
| U1 Voice level | Show a live level bar while he talks, from `onRmsChanged`. Log min, max and average level per press to the phone log. No recognizer change yet. | `AndroidSpeech.kt`, new `VoiceLevel.kt`, one call in `MainActivity.kt` |
| U2 Home layout | New `HomeScreen.kt`: top bar with Ping and Mac dot, update area, talk button, textbox, last reply, button row. Fingerprints and setup go under More. | new `HomeScreen.kt`, `MainActivity.kt` |
| U3 Cards | Card stays above the keyboard. Newest only, "+N more". Swipe dismiss, saved on the phone. The Mac re-sends open cards when the app starts. | `HomeScreen.kt`, `phone_link.py`, `builds.py` |
| U4 Running line | Mac sends the stage file (stage, step, minutes) over the phone link. The phone shows it. | `progress.py`, `phone_link.py`, `Phone.kt`, `HomeScreen.kt` |
| U5 Logs | Colours, icons, one list. | new `LogScreen.kt` |
| U6 Feel | Haptics, notification Approve and Deny buttons. | `AlertService.kt`, `AlertLogic.kt`, `HomeScreen.kt` |

Order: U1, U2, U3, U4, U5, U6. Files shared between blocks mean one at a time. Tests: Kotlin unit tests for each pure function, Python tests for Mac parts.

## Voice fix (V2, not yet designed)

U1 gives the level numbers. If normal speech is quiet, record the audio ourselves, boost it and send it to a better recognizer on the Mac. If words are missing at the start, keep one recognizer ready and show "now speak". He tests with the phone tomorrow.

## Left to the builder

Colours and spacing: follow the mockup `home-layouts.html` (layout B). Names of new classes. How the Mac stores the "dismissed" list.

## Open questions

1. How long does a dismissed card stay gone? Default: for good, until a new card for a new event.
2. Is "Mac asleep" shown from the last pong? Default: yes, with time since the last pong.
