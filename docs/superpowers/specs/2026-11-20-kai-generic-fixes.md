# Kai generic fixes (from the failure audit)

Decision: build 5 generic fixes in order, each with tests and a live check. Approved by Suprasidh 2026-11-20 ("sure", "ok"). Source: `docs/KAI_FAILURE_AUDIT.md` (54 incidents, classes K1-K15). Rule: fix the class, never one phrase.

| Step | Fix | Classes |
|---|---|---|
| 1 | Tools check their effect after acting; the reply comes from tool results | K1 |
| 2 | One defaults store for apps and sites | K6, K3 |
| 3 | Tools declare which apps they may open; code catches the rest | K2 |
| 4 | Misheard names: ask when unsure, correct when sure | K8, K10 |
| 5 | One utterance runs once | K9 |

Terms: a "step" is one tool call the model chose. "Effect" is the real change on the Mac (volume level, app running, tab open). The "reply" is the line Kai prints and the phone speaks.

## Step 1: check the effect, truthful reply

1. A REGISTRY entry may name a `verify(args, result) -> str | None` function. It reads the state back and returns None when the effect is there, or a short reason when it is not.
2. Verify runs after the reply is printed, in a background thread with a 3 s cap, so no command waits on it. Suprasidh approved this ("if checking is happening in the bg after the task is already done, it shd be fine").
3. A failed verify logs `verify_failed` with the tool name and reason in `hands_log.jsonl`. It also tells him: a Mac banner, or on the phone the existing phone notice path, if one exists. If none exists, log only and say so in the report.
4. The spoken phone reply is built only from tool results (`short_say` from what ran), never from the model's `say`. Asks stay as they are.
5. First verifiers: `mac_control` volume, mute and dark mode (read the setting); `transport` (Sonora state, or the browser video state the media code already reads); `open_app` (app is running); `arc_open`, `open_url`, `web_search` (a tab with that address exists). Tools with no verifier log `unverified`, never a failure.

Tests (written by a separate agent): a verifier that finds the effect missing gives `verify_failed` in the log and one notice; the reply does not wait on verify; the phone reply never contains the model's `say` text; a tool with no verifier logs `unverified`.

## Step 2: one defaults store

1. `~/brain/kai/prefs.json` holds defaults keyed by site host or app name: `space`, `account`, `profile`, `profiles` (name to id), and `profile_url` (a template such as `https://www.netflix.com/SwitchProfile?tkn={id}`). Global web defaults: `incognito_space` (now IITM).
2. `arc_open` uses the site's `space` when the user names none and more than one Space matches. This replaces the mail-only `HANDS_PERSONAL_SPACE` branch.
3. Profiles work for any site with `profile_url`. This replaces the Netflix-only code. The current Netflix data moves to the new shape.
4. `_incognito_space` reads `incognito_space` from prefs; the env var still overrides.
5. The model sees site and app names with their default and profile names, never ids.
6. A missing or broken prefs file means today's behaviour plus one warning in the log.

## Step 3: no unasked app launches

1. Each REGISTRY entry declares `may_launch`: the apps it may open (for example `play`: Sonora; `open_app`: the named app).
2. The step loop reads running apps before and after each step (one cheap call, for example `lsappinfo` or the app list code already in `mac_apps`). A new app outside `may_launch` is logged as `unexpected_launch` and named in the reply. Do not quit it.
3. `transport` never launches Sonora. When Sonora is closed, every transport action goes to the browser media path first, as pause does today. Only `play` (music named) launches Sonora.

## Step 4: misheard names

1. The model may return `"unsure": {"heard": "...", "guess": "..."}` when a name it needs is not in Data and it is not confident of the real name.
2. Code turns that into one pending question, "Did you mean <guess>?". A yes runs the request with the guess; a no drops it.
3. When the model is confident, it uses the corrected name with no question (as today).
4. A one-word command that sounds like a known command ("Buzz", "Plus" for pause) follows the existing "guess and say the guess" rule for undoable actions. Add the two incidents as eval cases.
5. `recent` is used only for pointer words (that, again, same). A rephrased request after a failure must not copy the last command.

## Step 5: run once

1. Each utterance gets an id: the dictation or phone message id if one exists, else a hash of source and text.
2. `hands.run` takes a lock file in the state directory. The same id inside 10 s is refused, logged `duplicate`, and nothing runs. A different utterance waits for the lock, up to 30 s.
3. A real repeat (he says the same words again after 10 s) still runs.

Tests (written by a separate agent): two runs with the same id 1 s apart run the tools once; the same text after 11 s runs twice; two different texts at once both run, one after the other; a crashed run leaves no stale lock that blocks the next run for more than 30 s.

## Rules for every step

- TDD. Run tests only via `scripts/safe_pytest.sh` with `UV_PROJECT=/Users/Suprasidh/agentic-os`. Keep RAM low.
- Never run `agentic hands` without `--dry-run`. Live checks are done by the main session.
- No regex or word lists that route his text.
- Commit each step locally; never push.

## Open questions

None. All 5 answers are in `records/decisions.md` (2026-11-20).

Suggestions (not done): turn the 54 incident texts and 32 audit dry runs into a fixed eval set.
