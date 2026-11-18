# Kai voice-hands audit, 2026-11-18

**Verdict:** the core design is right and the prompt fixes generalise, but the safety and privacy guards are keyword lists that leak.
No frozen test set exists, so prompt changes so far are unmeasured.

## Decisions for Suprasidh

1. Hold every Claude launch with a prompt for one tap, and delete the `_OUTWARD` word list? Recommend: yes.
2. Split the 60-case set into 30 frozen test and 30 tuning cases, machine-scored? Recommend: yes.
3. Keep WhatsApp text and names out of `/tmp/dictationagent.log` and log rows? Recommend: yes, now.
4. Trial a direct free API (Gemini Flash) against `claude -p` on the test cases? Recommend: yes, trial only.
5. Browser and music adapters? Recommend: yes, inside the Arc-exit block.

## What holds up

- The model picks; code checks names against allowlists. Direct app paths are used (WhatsApp contacts: 571 in 4 ms).
- 3 of 3 rephrased past failures passed (louder, replay, semicolon). The rules generalised.
- 458 Python and 184 Swift tests pass, but all stub the model.

## What does not

- **Safety:** the outward-word regex caught only 2 of 6 outward phrasings. A dry run sent "ship agentic os to production" to Claude with no hold.
- **Privacy:** `hands` prints the WhatsApp name and text to stdout. The LaunchAgent writes it to a world-readable `/tmp` file (10 lines today). 45 log rows hold contact names.
- **Leakage:** each of the 5 test failures became a prompt rule in its own words, with no re-run. Two real contact names sit in the prompt.
- **Learning log:** 83 of 104 decision rows are untagged dry runs. A learner would study test noise.
- **Bugs:** the Sonora "Save X as Y?" question has no yes path. Filler ("uh") asks a question 2 of 2 times; that question then captures his next command.

## Efficiency (measured)

- Model call: 1.6 to 3.6 s per dry run (fine).
- RAM: 260 to 280 MB peak per command, mostly the `claude` CLI (heavy).
- Prompt: about 3,700 tokens; the 404-app list is half (waste).

## Missing for Jarvis level

1. A frozen, machine-scored eval on every prompt change. The learning loop needs it.
2. Short-term memory: last commands, results, now-playing and front app in context. Then "that", "him" and "undo" work without new rules.

## Not verified

Real sends, Claude Code's permission prompts, offline paths, Gemini speed.

## Appendix A: findings

| Rank | Finding | File:line | Evidence | Fix | Effort |
|---|---|---|---|---|---|
| High | Outward guard is a word list | src/agentic_os/hands_tools.py:472-483 | Missed "ship...production", "upload", "rm -rf", "open a pull request"; dry run launched with no hold | Hold every prompted launch for a tap, or start Claude in a mode that asks before push/deploy | S |
| High | WhatsApp text and names in /tmp log | src/agentic_os/hands.py:414,421; dictation-agent KaiHands.swift:28-36 (stdout not set) | 10 "Did: whatsapp_send" lines, 6 "Sent to" lines in /tmp/dictationagent.log (-rw-r--r--) | Print a redacted line; set the Swift process stdout to null or a private file | S |
| High | No frozen test set; rules tuned on the test | hands.py:200-246; scripts/hands_human_cases.json | 5 failures gave 5 rules (hands.py:228,229,231,232,234); no re-run; expects are free text | 30/30 split, structured expects, run before each prompt edit | M |
| Medium | Contact names in the prompt | hands.py:226-227 | Two real contacts sent to the model each call | Use made-up names in examples | S |
| Medium | Names logged despite "redacted" | hands.py:292-301; hands_whatsapp.py:326-334; hands_trace.py:4 | 45 rows with a name field | Log a hashed id or nothing | S |
| Medium | Test runs pollute the learning log | hands.py:314,327,336 | 104 decision rows, 21 real commands | Skip `_log` in dry run, or tag source | S |
| Medium | Sonora save question has no yes path | hands_tools.py:378-382; hands_whatsapp.py:468-478 | Pending has no payload; confirm says "nothing sent" | Store the link as payload; confirm saves the alias and plays | S |
| Medium | Filler asks instead of none | hands.py:244-245, 262-273 | "uh", "hmm okay": ASK 2 of 2; eval expects NONE | Code: no pending for empty asks on short input; add filler to test set | S |
| Medium | Filler escalates to the smart tier | hands.py:267-268 | 7 of 10 escalations had reason "none" | Accept a cheap "none" when actions_heard is 0 | S |
| Medium | Frequency DB read repeated per candidate | hands_whatsapp.py:171,197-202,309-310 | 174 ms per read; one whatsapp_send took 15.2 s | Read once per command | S |
| Medium | Favourite threshold has no data | hands_whatsapp.py:311 | 100 sent and 3x; 14 chats pass 100 | Learn an alias after any disambiguation answer, not only "Who is X" (line 317) | S |
| Medium | Send check ignores recipient | hands_whatsapp.py:358-373 | Matches text in any chat | Filter by chat JID of the number | S |
| Medium | claude CLI RAM per command | providers/claude_cli_adapter.py:94-113 | 260-280 MB peak (time -l) | Trial direct HTTP to a free API; keep CLI as fallback | M |
| Medium | Prompt bloat and no cache | hands.py:192-197, 249-259 | 14,716 chars; apps 7,305 chars; "now" in system prompt | Send /Applications apps only; move now to the user message | S |
| Medium | Arc and Sonora not swappable | hands_tools.py:117-290, 293-413 | Tool names and prompt say Arc and Sonora | `browser` and `music` adapters picked by config | M |
| Low | Two volume tools | hands_tools.py:407-411; hands_mac.py:68-77 | Eval wants transport, human set takes either | One volume tool; adapter decides | S |
| Low | One alias file for playlists and contacts | hands_store.py:103-115; hands_tools.py:365 | A contact alias can reach `sonora play` | Two namespaces | S |
| Low | Personal values in code | hands_tools.py:182,237,260,372,495 | Space, Spotify user, IDE name defaults | Move to one config file | S |
| Low | Pending file has no lock | hands_store.py:59-71; KaiHands.swift:28 | Two quick Fn presses run two processes | File lock or single-flight in Swift | S |
| Low | Dead code | hands_store.py:98; hands_whatsapp.py:49-70,113,377-390; scripts/hands_eval.py | Used only by tests or off by flag | Delete, or keep one fallback | S |
| Low | Unexplained constants | hands.py:165; hands_whatsapp.py:22,354-355 | 20 s timeout vs 6.2 s real max; 1.8 s pause; 3 presses | Log actual waits; set from p95 | S |
| Low | Privacy redaction by word list | hands_trace.py:21,60 | "ping her" would log text | Redact all text when no step ran | S |

## Appendix B: measurements

| What | Count or time | Good or bad |
|---|---|---|
| Python tests | 458 pass, 17 s | Good |
| Swift tests | 184 pass, 0.6 s | Good |
| Dry runs (10) | 1.6 to 3.6 s each | Fine |
| Python start | 0.41 s, 63 MB | Fine |
| claude CLI peak | 260 to 280 MB | Bad |
| Real commands logged | 21; 18 are WhatsApp | Small sample |
| Real total_ms p90 | 127 s (button wait) | Expected |
| WhatsApp sends verified | 6 of 6, 1 press each | Good |
| Paraphrased past failures | 3 of 3 pass | Good |
| Outward phrasings caught | 2 of 6 | Bad |
