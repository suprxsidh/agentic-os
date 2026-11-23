# Kai improvement pass 2026-11-23

## Summary

The biggest latency win is to start the warm model process when the mic opens. Terms: the "warm process" is a `claude` process started before a command arrives. The "broker" owns it and quits after 600 s with no command. The "listening ping" is the message the phone sends when the mic opens. "Cheap tier" is the fast model; "smart tier" is the slower model it hands hard commands to ("escalation").

Measured in `hands_log.jsonl` (140 commands since 2026-11-18). 43 of 139 gaps (31%) are longer than 600 s, so the broker had quit. After such a gap, the cheap model took 3.05 s median (5 commands). Inside the window it took 1.30 s (6 commands).

Stages per phone command:

1. Speech to text: not measured.
2. Relay hop and drain wait: not measured; the relay socket reconnects in 2 s median.
3. Process start: 0.34 s.
4. Cheap model: 2.27 s median, 5.26 s worst. Smart model: 7.65 s median, 9.64 s worst.
5. Tools and checks: 0.32 s median, 1.66 s p90.
6. Mac receive to reply sent: 4 s median, 8 s worst.
7. Piper speech: not measured.

Top 3 ideas:

1. I1. Start the warm process on the listening ping: 1-1.8 s on 31% of commands.
2. I2. Load the `anthropic` library only when needed: 0.2 s on every command.
3. I4. Make the hands log and pending file 0600. Today they are 0644 and hold contact names.

| id | area | idea | measured evidence | expected gain | effort | risk | depends-on |
|---|---|---|---|---|---|---|---|
| I1 | latency | The listening ping (and Mac mic open) calls the broker to have one ready hands process. | 43 of 139 gaps over IDLE_S 600 s; cheap model 3.05 s after idle (n=5) against 1.30 s inside it (n=6); hands_log since 2026-11-22 21:14 | 1.0-1.8 s on about 31% of commands | S | One spare spawn when he opens the mic and says nothing (about 200 MB for 10 min) | none |
| I2 | latency | Import `anthropic` lazily; hands pulls it through hands_tools, room_actions, builds, dispatch. | Import of hands takes 0.34 s; anthropic is 0.21 s of it (`python -X importtime`) | 0.15-0.2 s on every command | S | Low; a guard test can stop it coming back | none |
| I4 | security | Write `hands_log.jsonl`, `hands_pending.json` and `hands_aliases.json` with mode 0600, as `phone_log.jsonl` already is. | `stat`: all three are 0644; 58 hands_log rows carry a contact name field | Other local users and processes cannot read names or drafts | S | None | none |
| I7 | latency | Add ms timestamps per stage: phone speech end and send, Mac drain and hands start, phone reply received and first audio. | phone_log has whole-second Mac times only and no phone time; about 1 s gap between Mac receive-to-reply (4 s) and hands `total_ms` (2.99 s phone median) is unexplained | Makes 4 unmeasured stages measurable; finds the next win | S | Payload grows by a few bytes | none |
| I5 | efficiency | Ship only the English files of `espeak-ng-data` in the APK. | 18 MB of the 79 MB voice assets; `ru_dict` alone is 8.1 MB; 120 entries | 16-17 MB smaller APK and install | S | A missing file breaks Piper (falls back to Android voice); one listen test | none |
| I6 | efficiency | Drain every 60 s while the relay socket is up, every 10 s only while it is down. | Socket stays up 3,592 s median, reconnects in 2 s median (59 drops, agentd.log); 10 s drain is about 8.6k relay calls a day | About 7.2k fewer HTTPS calls a day (-83%); latency the same | S | A lost nudge waits up to 60 s | none |
| I3 | security | Sign each ntfy alert with the Mac's existing Ed25519 pair key; the phone drops unsigned ones. | `ntfy.py` posts plain text to public ntfy.sh; the M1 fix added only a rate limit (6 an hour) | Removes forged spoken alerts by anyone who learns the topic | M | Old APK ignores signed alerts until updated | none |
| I8 | latency | Load the Piper model when the mic opens, in the background, not on first speak. | `PiperSpeech.kt` loads the 61 MB model on first speak; load time goes only to logcat (not measured) | 0.5-2 s on the first reply after each app open (estimate) | S | 60-100 MB more phone RAM while the app is open | I7 to confirm |
| I12 | efficiency | Mark the gradle APK build and Kotlin end-to-end tests `slow`, run them only before an APK install. | `test_kotlin_slow.py` runs `assembleDebug` (500 s cap) and an e2e script (420 s cap) in every full run; per-test times not measured (one `--durations=25` run measures it) | Likely 2-5 min of the 8.5 min run (estimate) | S | An APK break shows up later | one durations run |
| I9 | efficiency | Keep a ready process only for hands (MAX_KEYS 2 to 1); other callers use the cold call. | MAX_KEYS = 2 in `claude_warm.py`; interactive `claude` processes here use 302-525 MB; idle `claude -p` RSS not measured (`ps` while the broker runs) | 150-300 MB less for 10 min after mixed use | S | A room reply is about 1 s slower | none |
| I10 | efficiency | A cheap reply with no steps and 0 actions heard is treated like "nothing to do", with no smart call. | 34 of 50 escalations (68%) had 0 steps and 0 actions heard; smart model 7.65 s median; live use sent only 5 of 134 commands to smart, so most are eval runs | About 5 s and one smart call on each such case | M | A misheard command loses its rescue; needs the eval | eval run |
| I11 | security | Run BUILD `claude -p` jobs inside the existing `dispatch.py` sandbox-exec profile. | `builds.py` runs acceptEdits with `Bash(git *)` and pytest allowed and no sandbox; `git -c x=y push` dodges the `git push*` deny; pytest runs any conftest code | Confines a prompt-injected build to its worktree | M | Build tools may fail in the sandbox (see audit L8) | none |
