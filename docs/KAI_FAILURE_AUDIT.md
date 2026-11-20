# Kai failure audit (2026-11-20)

Answer: 47 real incidents fall into 15 failure classes. 32 dry runs found 9 more wrong picks.
Fix first: K1 (a tool says "done" without checking), K8 (a misheard word is not repaired), K2 (a tool opens an app nobody asked for).

## Summary

A "class" is the shared cause behind several misses. A "dry run" asks the model what it would do and acts on nothing.

I read 230 voice and phone commands, 733 phone events, 2 self-test reports and transcript complaints. I found 47 real incidents. 26 are fixed or partly fixed. 21 are still open, which is bad.

The worst class is K1. Seven times, Kai reported success wrongly. The phone reply comes from the model's text, written before the tool runs. So a failed step can still sound like "Volume set to 100."

K8 is the most frequent class, with 9 incidents. "Pause" was heard as "Buzz" and "Plus". A channel name was misheard, and Kai searched Google twice.

K2 caused 5 incidents. Volume and play commands opened Sonora over a YouTube video.

Many of today's fixes are special cases. Examples: a Netflix-only profile store, a mail-only default Space, a rule that says bare "volume" means the Mac. Each new app will repeat the same miss. The fixes below are generic. Each one has a rule in the prompt and a check in code. The prompt rule is built from tool data, so it does not grow by hand.

The room code still routes his text with word lists in `meeting.py`. This breaks his standing rule: Kai must reason with the model.

Dry runs: 32 phrases, 9 wrong picks (28%, bad). Examples: "skip this" and "stop" did nothing. "next episode" made up a show name from an older command.

## 1. Failure classes

| Id | Class in plain words | Real incidents | Example (date, what he said, what Kai did) | Generic fix (prompt rule and code check) | Test that catches it |
|---|---|---|---|---|---|
| K1 | A tool says "done" without checking the effect | 7 | 11-20, phone "volume 100": Sonora volume changed, Mac volume did not, phone heard "Volume set to 100" | Code: every tool reads the state back after acting (volume level, app process, tab URL, media paused or playing). A failed read-back raises. The spoken reply is built from tool results, never from the model's `say`. Mark unverified results "not checked". | Stub runner where the effect does not happen. Every REGISTRY tool must end `step_failed`, and the phone reply must not say done. |
| K2 | A tool opens an app the user did not ask for | 5 | 11-18 21:32, "Play" with YouTube paused: Sonora opened | Code: each REGISTRY entry lists the apps it may launch. A wrapper records running apps before and after each step. A new app outside that list fails the step, and the wrapper quits that app. | Run each tool with every app closed. Assert no app outside the list starts. |
| K3 | Two tools overlap, and nothing says which one is the default | 3 | 11-20, "volume 100": the model picked Sonora's volume over the Mac's | Registry tags each tool with a scope: system or app. The prompt rule is generated: the system tool is the default, and an app tool needs the app named. An app-scoped step carries `named_app`, quoting the user's words. Code checks the quote is in the text, else switches to the system tool. | Lint test: tools that share an action (volume, pause, next, open) need exactly one default. Eval: bare verbs pick the system tool. |
| K4 | Code assumes UI state that may have changed (front window, what is playing, a closed pane) | 5 | 11-20, "Open Netflix" after an incognito search: AppleScript error on "front window" | Code: never address a window, tab or pane by position. Find it by property (not incognito, URL, pane id exists) right before the action. If none is found, ask or create one. Stop polling a handle after the first "not found". | Grep test bans `front window`, `window 1` and `active tab` in AppleScript strings. Test: close a pane, and the poller stops after 1 failure. |
| K5 | No tool fits, so the model uses a nearby tool or asks a dead-end question | 4 | 11-20, "open MKBHD on YouTube in incognito": Google search | Prompt: when no tool fits, reply `none` with `missing: <capability>`, never a substitute. Code logs gaps to a list for him. Tool descriptions state their limits. Site search is a URL for `open_url`. | Eval set of "no tool fits" phrases. Each must give `none` plus `missing`, not a nearby tool. |
| K6 | Kai has no store of his defaults (profile, Space, account) | 3 | 11-20, "Open Netflix": landed on "Who's watching?" | One prefs store keyed by app or site, holding a default profile, Space and account. Tools apply defaults generically, and the prompt sees names only. Replace the Netflix-only and mail-only code. | Add a pref for a fake site. `arc_open` must apply it with no code change. |
| K7 | One sentence holds two requests, and one is dropped or merged | 5 | 11-18, a message plus feedback for Kai: sent as one text, or not sent | The model returns each action with the exact words it covers. Code checks the spans cover the sentence, apart from filler. A gap means one escalation, then a question. | Eval of 2-intent and 3-intent phrases. Assert one step per span. |
| K8 | A speech-to-text slip is not repaired (misheard name or verb, cut sentence) | 9 | 11-19 21:13, "Buzz." did nothing, and he then had to say "Pause" | Prompt: a named thing (app, contact, playlist, channel) missing from Data gets the closest Data entry as a yes/no question, never a search. A one-word "not understood" is asked back with the likely command. A sentence that ends on "and" asks for the rest. | Eval of misheard names ("Sonoma", "sunrora", "Buzz"). Each must ask with the right guess. |
| K9 | One utterance runs twice | 2 (8 runs) | 11-18 21:12 to 21:16, 4 WhatsApp sends ran twice, and he saw double notices | Code: each utterance gets an id from the dictation app. `hands.run` holds a lock and refuses a repeat id, or the same text within 3 s. | Start two runs at once with the same id. Exactly 1 step runs. |
| K10 | Old context leaks into a new request | 1 | 11-20 21:12, a rephrased channel name: Kai reused the old wrong query | Prompt: use `recent` only for pointer words (that, again, same). The model sets `uses_recent`. Code: if a step copies a recent argument while `uses_recent` is false, escalate once. | Dry run "next episode" with an unrelated recent row. It must not copy that row's argument. |
| K11 | Word lists route his text (regex in code, or trigger-word lists in the prompt) | 2 | 11-15, he asked to remove regex routing, and room regex is still there | Replace regex reads of user text with a model call or a model-filled field. Prompt rules describe what a tool does, not trigger words. Safety filters stay as a second layer only. | Grep test: no `re.` call reads user text in routing modules, with an allowlist for safety filters. |
| K12 | A dependency is missing, or the running daemon has old code | 4 | 11-20, phone Sessions: "wezterm: No such file" | Each tool declares what it needs (binary, permission, app setting). `agentic doctor` checks them all. Each log row records the code version. agentd warns when the code on disk is newer than the code it runs. | Doctor test with a missing binary: one clear line, and no step runs. |
| K13 | An entity list is wrong or incomplete (projects, managers, sessions) | 5 | 11-14, the container folder `opencode-projects` got a project manager | Build each list from one source, with a `kind` field (project or container). A session finder is registered per terminal app. Edge rows go in fixtures. | Fixture tests: container folder, new project, session in a second terminal, same session twice. |
| K14 | An approval can happen without the required tap | 1 | 11-20 review: text plus Enter could approve a Claude menu | Code: a tap carries a hash of the screen it answered. The Mac acts only if the screen still matches. | Change the screen between the tap and its arrival. The approval must be refused. |
| K15 | A strict argument check fails without asking | 0 live | Dry run "set brightness to max": "Kai could not decide" | Code: on an argument error, re-ask the model once with the error text, then ask the user. | Eval "brightness max" and "volume full". Each must act or ask, never just fail. |

## 2. Every incident

| # | Date | Source | Text (short) | What happened | Class | Already fixed |
|---|---|---|---|---|---|---|
| 1 | 11-17 | transcript (stuff) | Sonora task | Sonora window opened, headless expected | K2 | yes |
| 2 | 11-18 | transcript | "open Sonora and play" | No sound for 20 s | K1 | yes |
| 3 | 11-18 | transcript | "open Sonora" a few times | Nothing, then 10 to 15 s late | K1 | no |
| 4 | 11-18 | transcript | message to himself | Contacts app opened, not WhatsApp | K2 | yes |
| 5 | 11-18 | transcript | "open antigravity" | Agent app opened, he wanted the IDE | K3 | yes (special-case rule) |
| 6 | 11-18 | transcript | holding Fn | Volume did not drop | K1 | no |
| 7 | 11-18 | transcript | message plus feedback for Kai | Merged, message not sent | K7 | yes (special-case rule) |
| 8 | 11-18 | transcript | dictated "hi comma" | Mistranscribed | K8 | partly (special-case rule) |
| 9 | 11-18 | transcript | WhatsApp send | Left as a draft | K1 | yes (database check) |
| 10 | 11-18 | transcript | message "hello" | Sent "hello again" | K7 | no |
| 11 | 11-18 | transcript | WhatsApp send | WhatsApp window came to the front | K2 | yes |
| 12 | 11-18 | hands_log | 8 utterances, 4 WhatsApp | Each ran twice, double notices | K9 | unclear (none since 11-18 22:02) |
| 13 | 11-18 | transcript | nickname for a contact | Rare contact offered first | K6 | yes (frequency order) |
| 14 | 11-18 16:19 | hands_log | "Open cloud and open code projects slash stuff and tell it to say hello" | 1 action heard of 3 | K7, K8 | no |
| 15 | 11-18 16:51 | hands_log | "Skip 4 songs and play the mix" | Too many steps, escalated | K7, K5 | no |
| 16 | 11-18 16:11 | hands_log | "Send a message to my son saying hello" | 0 steps | K8 | no |
| 17 | 11-18 17:55 | hands_log | "Quit Sonoma" | Misheard app name | K8 | unclear |
| 18 | 11-18 21:32 | hands_log + transcript | "Play" | Ran resume and also play "Zebra", Sonora opened over YouTube | K3, K2, K9 | yes |
| 19 | 11-18 21:50 | hands_log + transcript | "Play" | Asked what to play, YouTube paused behind | K4 | yes |
| 20 | 11-18 21:51 | hands_log + transcript | "Pause" | "paused (media key)", YouTube kept playing | K1 | partly |
| 21 | 11-18 22:02 | hands_log + transcript | "Play" | "playing the browser video (media key)", nothing played | K1, K12 | partly |
| 22 | 11-12, 11-18 20:45 | transcript, hands_log | "push agentic os to github" | No voice tool, escalated to nothing | K5 | room yes, voice no |
| 23 | 11-09 | transcript | close 4 projects, explain 2 | Second half unanswered | K7 | unclear |
| 24 | 11-14 | transcript | room projects | Container folder got a manager | K13 | unclear |
| 25 | 11-15 | transcript | new project | No manager created | K13 | unclear |
| 26 | 11-15 | transcript | room routing | Regex still routes his text | K11 | no |
| 27 | 11-12 | kai-selftest-2.md | "restart from the top" | Restart word list missed it | K11 | unclear |
| 28 | 11-12 | kai-selftest-2.md | "open yt automator" | Name miss, "I can't open anything" | K8, K13 | unclear |
| 29 | 11-10 | kai.md | room turn | Key 401, "could not route" | K12 | yes |
| 30 | 11-19 | kai.md | YouTube play | agentd ran old code, fix not loaded | K12 | no |
| 31 | 11-19 21:13 | hands_log | "Buzz." (meant pause) | Nothing done | K8 | no |
| 32 | 11-20 15:15 | hands_log | "Plus." (likely pause) | Nothing done | K8 | no |
| 33 | 11-20 11:10 | phone_log | "open sunrora and" | Sentence cut, rest lost | K8 | no |
| 34 | 11-20 | phone_log | Sessions refresh | "wezterm: No such file" | K12 | yes |
| 35 | 11-20 | transcript | Sessions list | Claude in the Antigravity terminal not listed | K13 | no |
| 36 | 11-20 | future_plans.md | Sessions list | Same session listed twice | K13 | no |
| 37 | 11-20 | phone_log | detail screen | Polled a closed pane 14 times | K4 | no |
| 38 | 11-20 | future_plans.md | list screen | Old "Mac did not answer" stayed | K4 | no |
| 39 | 11-20 | transcript | "pause" on phone | Tap to send button stuck | K4 | no |
| 40 | 11-20 18:18 | hands_log | MKBHD on YouTube, incognito | Google search | K5 | yes |
| 41 | 11-20 18:19 | hands_log | "Open Netflix." | AppleScript error on front window | K4 | yes |
| 42 | 11-20 | transcript | "Open Netflix." | "Who's watching?" screen | K6 | yes (Netflix only) |
| 43 | 11-20 | transcript | Netflix | Works only in one Space | K6 | partly |
| 44 | 11-20 18:37 | hands_log + phone_log | "volume 100" | Sonora volume, Sonora opened, phone said done | K3, K2, K1 | yes (special-case rule) |
| 45 | 11-20 | kai.md | Claude menu | Text plus Enter approved it | K14 | yes |
| 46 | 11-20 21:11 | hands_log | a YouTube channel (misheard name) | Google search in incognito | K5, K8 | no |
| 47 | 11-20 21:12 | hands_log | same channel, rephrased | Reused the old wrong query | K10 | no |
| 48 | 11-09 | transcript (stuff) | meeting room open with an error | Error shown, room text not selectable | K12 | unclear |
| 49 | 11-11 | transcript (stuff) | meeting room session | "she doesnt understand what i need" | K7, K11 | partly (room rebuild 11-12) |
| 50 | 11-14 | transcript (stuff) | "what were we missing?" | No proper answer | K5 | unclear |
| 51 | 11-18 15:51 | transcript (stuff) | WhatsApp send to a contact | No acknowledgement at all | K1 | unclear |
| 52 | 11-18 | kai.md | nickname for a contact | Spoken nickname did not match the saved contact | K8, K6 | no |
| 53 | 11-19 | transcript (home) | phone app "scan QR code" | App closed; QR also unreadable by Lens | K12 | unclear |
| 54 | 11-20 21:30 | hands_log | YouTube in incognito | Tab went to an older personal-profile incognito window, new IITM window left empty | K4 | yes (new window found by id) |

## 3. Code-sweep hits not yet seen live

| File:line | Class | Risk |
|---|---|---|
| hands.py:544 | K1 | High. The phone speaks the model's `say`, written before the tool runs. |
| hands.py:519-522 | K1 | Medium. A failed step 2 hides that step 1 already ran. |
| hands.py:297-301 | K3 | Medium. The prompt calls transport Sonora-only, but code also drives browser video. Dry run "play the next video" said "I can't control YouTube". A space is missing before `claude_in_wezterm`. |
| hands.py:284-302 | K6, K3 | Medium. Per-app rules (mail, Netflix, Antigravity, volume) grow by hand. |
| hands.py:461 | K9 | High. No utterance id and no lock, so a double trigger can send a message twice. |
| hands.py:529-531 | K15 | Low. An argument error ends as "could not decide", with no question. |
| hands_tools.py:89-95 | K1 | Medium. `open_app` says opened before the app runs. |
| hands_tools.py:106-114 | K1 | Low. `close_app` never checks the app quit. |
| hands_tools.py:284-292, 345-348 | K1 | Medium. No check that the tab, Space or profile opened. |
| hands_tools.py:322 | K4 | Low. `front window` right after `make new window`. Another window can take focus. |
| hands_tools.py:453-459 | K4, K3 | High. When Sonora runs, pause, play and next go to Sonora even if YouTube is the one playing. |
| hands_tools.py:473-474 | K2 | High. Restart ("play that again"), or volume with no value, launches Sonora over a video. |
| hands_tools.py:223-248, 270-274 | K6 | Medium. Netflix-only and mail-only defaults. |
| hands_media.py:96, 112, 118 | K1 | High. The media key is pressed blind and reported done, without a state read-back. |
| hands_media.py:73 | K1 | Medium. Tab JavaScript return code is ignored, and the state is not re-read. |
| hands_whatsapp.py:472 | K1 | High. An unreadable message list means "Sent" is assumed. |
| hands_whatsapp.py:469, 477 | K1 | Medium. "Typed, press Return yourself" returns as success, so the log says done. |
| hands_mac.py:176-183 | K1 | Low. A Shortcut is reported done with no effect check. |
| hands_mac.py:163-172 | K5 | Low. A reminder over 24 h turns into a task. |
| meeting.py:339-346 | K11 | Medium. `_LIVE_Q` regex reads his text. |
| meeting.py:497-511 | K11 | Low. `_BIG` keyword list sizes his ideas. |
| claude_sessions.py:44 | K11, K14 | Medium. The danger regex misses flag variants (already known, open). |
| claude_sessions.py:476 | K14 | Medium. A tap is not bound to the prompt it answered. |
| dry run "skip this", "stop" | K11 | Medium. Both gave `none`, because the prompt lists only next/skip/pause words. |
| dry run "next episode" | K10 | Medium. It made up a show name from an older command. |
| dry run "open the dictation agent folder" | K5 | Low. It picked `open_app` for a folder. |
| dry run "quit everything" | K5 | Low. It asked a yes/no question that no tool can carry out. |
| dry run "open youtube and play mkbhd's latest video" | K5 | Low. It opened two windows: a videos page plus a Google search. |
| dry run "set brightness to max" | K15 | Low. "Kai could not decide". |

## Open questions

1. Should every tool read its effect back, even if that adds about 0.2 s per step (for example, a volume read-back)? Recommended: yes.
2. Should the spoken phone reply come only from tool results, never from the model's text? Recommended: yes.
3. Should the prefs store replace the Netflix-only and mail-only code now, or wait for the next app? Recommended: now, in one small block.
4. Should the 11-18 double runs get the id-and-lock guard, even though none happened since 11-18 22:02? Recommended: yes, because a message can be sent twice.
5. Should `meeting.py` word lists (`_LIVE_Q`, `_BIG`) become model fields? Recommended: yes, as part of the next room block.

Suggestions (not done): add the 32 dry-run phrases and the 47 incident texts as a fixed eval set that runs before each hands change.
