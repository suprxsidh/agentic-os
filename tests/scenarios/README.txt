Room scenarios. Run: scripts/room_scenarios.py [--only name] [--live --cap 40] [-v] [--list]

A file is a JSON list of scenarios. seed.json is the base brain (projects, aliases, apps); a
scenario's "setup" is merged over it (projects, inbox, inbox_release, env).
Scenario keys:
  name, live (true = also runs in --live mode), live_only (true = skipped in stub mode), setup, stub_replies
    stub_replies: [{"match": regex on the model prompt, "system": regex on the system prompt,
                    "reply": text}]. First match wins. {today} {tomorrow} {in3} are dates.
  steps: ordered. One of
    {"say": text}              typed in Kai mode (agentic managers kai)
    {"button": label}          a quick-reply button (same as typing the label)
    {"say_to": [project, text]}  one-on-one with a manager (agentic managers say)
    {"inbox_answer": [key, choice]}  inbox card button; key = "inbox:0" or "release:<project>"
    {"chips": true}            the "Asking for you" chips (agentic managers list --json)
    step checks: contains, not_contains, regex, not_regex, choices, calls (exact model calls),
                 max_chips, raw (skip the banned-word and filler checks)
  scenario checks: files_changed, files_unchanged (paths under the brain), repo_ahead,
    logs ({"gh.log": {contains, not_contains, lines}}), inbox_status, ledger_kinds, max_calls.
Every non-raw reply is also checked for the words owner and digest and the old
"Which one do you green-light?" filler.
