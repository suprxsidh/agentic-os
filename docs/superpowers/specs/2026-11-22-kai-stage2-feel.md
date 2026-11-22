# Kai stage 2: feel (fast, talks well, knows the room)

Decision: make Kai feel fast and aware in 7 parts: an instant reply on the phone, a quicker model path, a "what is playing" read, short spoken replies, and ntfy alerts. Waits on Suprasidh's yes.

Facts (2026-11-22, last 90 commands):
- A non-WhatsApp command takes 2.7 s median on the Mac. That is bad for a Jarvis feel.
- The model call takes 2.1 s of it. Haiku through the Claude app measured 1.5-2.1 s, and Gemini Flash-Lite 1.7 s, so a model swap alone does not help.
- WhatsApp's 2-minute rows count his wait before "yes". A real send takes about 15 s.
- The system prompt is 18,735 characters.

Terms:
- An "ack" is the instant sign on the phone that Kai heard him.
- "Now playing" is what plays at this moment: Sonora's state and whether a browser video plays.

| Part | What he notices | Classes / why |
|---|---|---|
| 1 | A tone and a buzz under 0.3 s after he stops talking | Waiting feels shorter |
| 2 | Commands take about 1 s less | Model is 80% of the time |
| 3 | Fewer 5-9 s commands | Smart hand-offs |
| 4 | "skip this", "louder" and "stop" act on what plays | Eval case a22 |
| 5 | Follow-ups work: "no, the other one", "do that again but quieter" | Audit K5 |
| 6 | Kai says "Muted, and paused YouTube", not "Heard: X. Did: Y" | Talk back |
| 7 | A phone alert when a session waits for him or a long job ends | Chosen 2026-11-20 |

## Part 1: instant ack

1. When speech ends, the phone plays a short tone and a light buzz before it sends. This runs on the phone only, so it needs no Mac.
2. The screen shows "On it" until the reply comes.
3. If the reply takes over 4 s, the phone says "still working" once.

## Part 2: quicker model path

1. Measure first. Keep one `claude` process warm between commands (stream-json input), and time 20 commands warm against 20 cold.
2. Keep the warm process only if the median drops by 0.5 s or more. Otherwise, drop it and record the number.
3. Trim the prompt: Data lists only what tools need, and RULES keep one line per behaviour. Target: under 12,000 characters, with no eval score drop (noise rule in `docs/KAI_EVAL_SCORES.md`).

## Part 3: fewer smart hand-offs

1. Count the hand-off reasons in the log (for example `too_many_steps`).
2. Change the rule only where the eval shows the cheap model already gets those cases right.
3. The cheap model keeps the choice to hand off when it is unsure. No separate router model: it would add a call to every command to save one on about 10%.

## Part 4: now playing

1. When the phone mic opens, the phone sends a "listening" ping. agentd then reads now playing once (about 1.5 s) while he talks, and writes it to a small file. No poller runs.
2. Hands reads the file (0 ms) and puts `now_playing` in the prompt Data. Mac voice commands (no ping) read it in a thread started at once.
3. A reading older than 10 s counts as unknown. This fixes a22 without trigger words.

## Part 5: follow-ups

1. Data gets `last_target`: what the last command acted on (app, tab, song, volume level), taken from tool results.
2. RULES get one line: a reply that refers back ("the other one", "again") uses last_target.

## Part 6: spoken replies

1. Each tool returns a short `spoken` phrase from its own result, for example "paused YouTube".
2. Code joins the phrases into one sentence. There is no extra model call.
3. "not confirmed" stays honest: "I pressed send, but could not check it went".
4. Note: the 2026-11-18 roadmap put talk back last, by his rule. His "sure" on 2026-11-22 moves it here.

## Part 7: ntfy alerts

1. The Mac posts to a random 32-character ntfy topic: "A session needs your answer" or "Your job finished".
2. Alerts hold no message text, file names or contact names.
3. He installs the ntfy app and subscribes once.

## How it runs

- One coder agent per part, one at a time. A separate agent writes the tests for parts 2, 4 and 6.
- After each part, the main session runs all tests, the eval set and one live phone check, then commits locally.
- The eval doc also records median command time per part.
- Cost: about 0.8-1.2M tokens and 4-6 hours. Past actual: stage 1 used about 1.1M tokens in 5.5 hours for 8 parts.

## Open questions

1. Part 2 starts a long-running `claude` process. Is one more always-on process OK? It would replace 0 today. Recommended: yes, if it saves 0.5 s or more.
2. Part 4 reads Arc tabs every 3 s, about 0.6 s of work each time. OK, or only when he speaks? Recommended: every 3 s, paused when no video tab is open.
3. Part 6: the phone speaks every reply. Should it stay silent for simple actions, such as pause? Example: just the tone for pause, words for "sent to Ravi". Recommended: tone only for actions he can hear or see.

Suggestions (not done): phone app redesign, after this stage (he asked for it next).
