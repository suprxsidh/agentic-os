# Kai stage 1: reliability

Decision: close the rest of the failure audit in 8 parts, first a fixed test set that measures every later change. Waits on Suprasidh's yes.

Source: `docs/KAI_FAILURE_AUDIT.md` (54 incidents, classes K1-K15, code-sweep table). Done already: K1 core, K2, K3 core, K6, K8, K9, K10 (spec `2026-11-20-kai-generic-fixes.md`). Rule: fix the class, never one phrase.

Terms: an "eval case" is one sentence he might say, with the tool Kai should pick. The "eval set" is all of them, run against the real model with `--dry-run` (no action on the Mac).

| Part | What | Classes | Order reason |
|---|---|---|---|
| 1 | Fixed eval set: 54 incident texts plus 32 audit dry runs, with a pass score | all | Measures every later part |
| 2 | Finish "done without checking": media key, WhatsApp, open/close app, partial runs | K1, K4 | 5 high risks in the sweep |
| 3 | Security: the 4 open medium holes in phone sessions | K14 | Before daily phone use |
| 4 | Bad argument: re-ask the model once, then ask him | K15 | Small, removes dead ends |
| 5 | Two requests in one sentence: no part dropped | K7 | 5 incidents |
| 6 | No word lists routing his text | K11 | His standing rule |
| 7 | Correct lists (projects, sessions) | K13 | 5 incidents |
| 8 | `agentic doctor` and stale-code warning | K12 | 4 incidents |

## Part 1: eval set

1. Add every incident text and audit dry-run phrase to `scripts/hands_eval_cases.json`, in its current format. No contact names or message text: use a made-up contact.
2. `scripts/hands_eval.py` prints a score: cases passed out of total, and the failing phrases.
3. Save the first score as the baseline in `docs/KAI_EVAL_SCORES.md`. Each later part must not lower it.
4. Cost: one cheap-model call per case, about 90 calls per run.

## Part 2: finish checks

1. Media keys (`hands_media.py`): read the browser video state after the key press. Report "pressed, state unknown" when it cannot be read, never "paused".
2. When Sonora runs but a browser video is the one playing, transport acts on what is playing.
3. WhatsApp: an unreadable message list means "not confirmed", never "Sent". "Typed, press Return yourself" logs as partial, not done.
4. `open_app` and `close_app` get verifiers. Shortcuts log `unverified`.
5. If step 2 fails, the reply says step 1 already ran.

## Part 3: security (phone sessions)

1. Work filter: normalise text (NFKC) first. Match `rm` with r and f flags in any order, `find -delete`, force push, scp and rsync to remote.
2. Logs: run the secret filter on logged screen lines. `tail` logs the line count, not the lines. Rotate `phone_log.jsonl` and `claude_events.jsonl` at 1 MB.
3. A tap sends a hash of the screen it answered. The Mac acts only if the screen still matches.
4. A pane with an unknown folder counts as work.

## Part 4: bad argument

On an argument error, re-ask the model once with the error text. If it fails again, ask him one short question. Never end on "could not decide".

## Part 5: two requests

1. The model returns, per step, the words of his sentence it covers.
2. Code checks that the steps cover the sentence, apart from filler. A gap means one escalation to the smart model, then a question.

## Part 6: no word lists

1. Replace `meeting.py` `_LIVE_Q` and `_BIG` with model-filled fields.
2. Prompt rules describe what a tool does, not trigger words ("skip this" and "stop" failed because of word lists).
3. A test fails when routing modules read his text with `re.`. Safety filters are allowed, on a short list.

## Part 7: correct lists

Project lists come from one source with a `kind` field (project or container). Fixture tests: container folder, new project, the same session twice, a session in a second terminal app.

## Part 8: doctor

1. Each tool declares what it needs: a binary, a permission, an app setting.
2. `agentic doctor` checks them all and prints one line per problem.
3. Each log row records the code version. agentd warns when the code on disk is newer than the code it runs.

## How it runs

- One coder agent per part, one at a time. A separate agent writes the tests for parts 2, 3 and 5.
- After each part, the main session runs all tests, the eval set and one live check, then commits locally.
- Cost: about 600k to 900k tokens and 3 to 5 hours. Past actual: the 5-step block used about 450k tokens in 88 minutes.

## Open questions

1. May the eval set run on every part (about 90 cheap-model calls each, roughly 8 runs)? Recommended: yes.
2. Part 3.3 needs a phone app update and install over USB. Do it in this stage? Recommended: yes, when you are next at the Mac with the phone.

Suggestions (not done): none.
