# Friction offers: local presenter and LLM gateway (2026-12-01)

Goal: an offer shows real details on the user's own devices, and any LLM call carries placeholders for ALL personal data. Stage 1 is the Mac. The phone card is stage 2 (separate build, needs Android work).

Rules (user, 2026-12-01): personal data may move between his own devices only. Anything sent to Claude, Gemini or any other LLM or cloud service carries placeholders for all personal data: names, numbers, emails, URLs, titles, file and repo names, message text. Raw logs never leave the engine store. The cloud sender stays off until he checks the audit view.

## Block 1: presenter (`src/friction_engine/present.py`, new)
- Runs OUTSIDE the engine sandbox, on the Mac, with no network code and no network imports. A test asserts the module imports nothing from a network library.
- Input: a finding payload (primitive, counts, tokens). It looks tokens up in the local token map (`tokens.Tokenizer.lookup`; read how the engine loads its mapping and key from the encrypted store) and builds a detailed sentence, for example "You have waited about 8 h on <name> after 21 touches."
- Output goes only to: a local macOS notification and the local audit view. Never to a file outside the engine data dir, never to a log, never to stdout in a form a subagent could capture.
- If a token cannot be resolved, show the generic text from `offers.offer_text`.
- Test (fakes): known token resolves to the real string in the notification text; unknown token falls back to generic; the presenter never writes the resolved string to the store or the outbox.

## Block 2: offer actions
- Notification text ends with the offer id. Add `python -m friction_engine offers` (list live offers: id, generic text) and `mute ID` (calls `Offers.mute`). The `audit` view already exists; link to it.
- Test: mute stops the same finding key from offering again.

## Block 3: LLM gateway (`src/friction_engine/llm_gateway.py`, new)
- One function `prepare(summary: dict) -> str` that turns a finding summary into a prompt made only of the primitive name, bucketed counts and placeholders like `<PERSON_1>`, `<ITEM_2>`. It runs `leakscan` over the final text against the token map's raw strings. Any hit raises `Blocked` and logs only the hit count, never the string.
- It makes NO network call. It only builds and checks the text. A later build wires the cloud sender to it after the user checks the audit view.
- `sender.send_approved` keeps refusing. Do not add network code.
- Test: a prompt built from a summary that contains a real name token resolves to a placeholder, not the name; a deliberately planted raw string makes `prepare` raise `Blocked`; fuzz 1,000 random raw strings through the scanner, 0 leak.

## Do not
- Do not edit `phone_link.py`, `ui/`, `phone/` or the Android app. Do not add network code anywhere in `src/friction_engine`. Do not touch `~/brain` or the real Application Support data. Do not commit `future_plans.md` or `records/decisions.md`.

## Done when
- `pytest tests/test_fe_*.py -q` passes (main venv, changed files only), including a test that fails if any module under `src/friction_engine` other than `sandbox.py` imports socket, requests, httpx, urllib or http.client.
