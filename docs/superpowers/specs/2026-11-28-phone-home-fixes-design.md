# Phone home fixes (block F1)

Decision: fix three live bugs found on the phone on 2026-11-28. Files edited: `progress.py`, `builds.py`, `HomeScreen.kt` and its logic file (and tests).

## Bug 1: stale running line
The phone showed "Running: build block U6 ... Plan, step 1 of 6, 992 min" for a build that finished 16 hours ago.
Cause: a build plan gets a stage file named after the plan id. When the plan is started, the job gets a new id, and the plan's stage file is never closed. The Mac sends the newest open file.

Fix:
1. When a plan becomes a job, close and delete the plan's stage file. Test: start a plan, check no open file remains for the old id.
2. When the Mac picks the file to send, use only files whose job is running or needs you now (check the job status), and ignore any file with no event in the last 30 minutes. Test with a fake old file.
3. The phone hides the running line when the Mac sends none. Minutes show as "about N min left" only when N is 1 or more; otherwise show the stage name alone.

## Bug 2: Send button hidden by the keyboard
With the keyboard open, "Send to Kai" is covered. Fix: the whole home column uses `imePadding()` and scrolls, so the textbox and Send button stay above the keyboard. The talk button may scroll out of view; the textbox and Send never do. Add the keyboard action "Send" on the textbox so the keyboard check key also sends. Test: a pure function for the visible-area rule, if one exists; otherwise a Kotlin unit test of the send-on-IME-action handler.

## Bug 3: a swipe dismissed a card by accident and he did not notice
Fix, in `HomeScreen.kt` and its logic file:
1. The card slides away with a short animation (about 200 ms) in the swipe direction.
2. One firm haptic tick at the moment of dismissal.
3. A small bar "Dismissed. Undo" shows for 5 seconds at the card's place. Undo brings the card back. After 5 seconds the dismissal is saved (as in block U3).
4. A swipe under about a third of the card width springs back with no dismissal and no haptic.
Test the rule in a pure function: swipe distance, card width and elapsed time in, an action out (spring back, dismiss, undo window over).

## Rules
No regex on his text. Do not ask about the APK or a device check: the main chat builds and installs with his approval.
