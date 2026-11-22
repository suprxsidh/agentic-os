# Decisions ledger

| Date | Quote | Scope |
|---|---|---|
| 2026-11-04 | "default to everything using claude-work-no-mods for now" | All manager and green-light LLM runs |
| 2026-11-04 | "for now, let the final decision rest with me. it needs to get the green light" | Managers never start work without his yes |
| 2026-11-04 | "yes" (keep no-dispatch-in-EEN rule; watchdog exception) | EEN manager plans only; watchdog restarts locally |
| 2026-11-04 | "yes" (200k tokens/day cap) | All managers combined |
| 2026-11-04 | "sure ur call" (chosen: `claude-work-no-mods -p`, Dispatch v2 untouched) | Green-light sessions |
| 2026-11-04 | "id like a notification on my mac, dont want to connect my phone right now" | Delivery channel v1 |
| 2026-11-04 | "we can do the interface part later. thats the final layer" | Interface out of this spec |
| 2026-11-05 | "start everything that i haven't touched in more than a month as stale. when managers ask me, ill tell them whether to close it or update status" | Phase 2 initial bands |
| 2026-11-05 | "i kinda wanna redesign kai's current interface. i realised im not really using it for scheduling stuff or reminders. this is the interface i said we'll talk about later" | Phase 2 replies via CLI; interface redesign = phase 5, separate design |
| 2026-11-05 | "no need, u can build" | Phase 2 starts now, no wait for 2026-11-11 |
| 2026-11-05 | "i was open to phone only if i have always on agents. but if we're not doing that, lets limit scope to laptop only" | Phase 5 interface: laptop only, no phone, no always-on agents (opendots-style dots dropped on price) |
| 2026-11-05 | "bro B+C. i dont want it to feel like slack ... assign a fictional character to each manager ... a place where i can talk to all, all can talk to me, i can talk one on one, or talk to kai and disperse instructions" | Phase 5 layout and talk modes |
| 2026-11-05 | "have emoji's as placeholders now. we can add characters later" | Characters: emoji in v1 |
| 2026-11-05 | "replace it with this interace" (re: retire the old ⌥Space panel) | Phase 5: meeting room replaces the panel |
| 2026-11-05 | "sure ig" (separate 100k tokens/day cap for live chat) | Phase 5 live chat budget |
| 2026-11-05 | "yes - look at my github, in case there are other projects there without a brain" | Brain note for outlier; GitHub repos without notes reviewed |
| 2026-11-05 | "mark boardom and guitar app as gated-stale" then "yes" (meaning blocked stale) | boardom, guitar-app band = blocked stale |
| 2026-11-05 | "hvnt read it but trust u, sure" | Meeting-room design doc approved; next step = build plan |
| 2026-11-05 | "yeah sure add managers. yes, those are the same projects" | Managers for anilist-continue, batterylab, binge-butler, velanthor-rpg; ari-verse = ariana-world |
| 2026-11-06 | "dont send notification till i open the laptop and id prefer a notification system rather than the meeting room opening and interrupting what im doing. keep sending notifs at regular intervals till i check" | Manager reminders: banner only when he is present (screen awake and unlocked); never auto-open the meeting room; repeat un-acknowledged reminders at regular intervals until he checks |
| 2026-11-19 | "i will barely text kai on the phone. this will be majorly voice control" | Phone app is voice-first; voice is phone block 3 |
| 2026-11-19 | "1. tap to talk 2. on device or free stuff. we absolutely dont pay 3. for now yeah, we can use everything built in. but build in such a way that it can be easily swapped out later" | Phone voice: tap-to-talk (no wake word); speech-to-text and text-to-speech free/on-device only, never paid; built-in Android engines behind swappable interfaces |
| 2026-11-19 | "if i talk to her on mac to say send a message or play, she does it on the mac. if im on the phone, she does it on the phone" | Kai acts on the device he is talking from (phone hands later) |
| 2026-11-19 | "most importantly, an active claude session like this, shd be readily interactable from my phone" | Top priority after voice: live Claude Code sessions usable from the phone |
| 2026-11-20 | "no, i will also be doing work stuff through rc. but u can have a better instruction filter n stuff specifically for work" | Phone block 4: work panes writable, with a stricter work filter |
| 2026-11-20 | "yes, well add this once we perfect guardrails" | Voice approval wanted, but deferred past block 4 |
| 2026-11-20 | "sure" | Block 4 build: auto for steps 1-4, ask before relay deploy |
| 2026-11-20 | "if checking is happening in the bg after the task is already done, it shd be fine" | Kai tools verify their effect in the background after acting; no added wait |
| 2026-11-20 | "yes" | Phone's spoken reply comes only from tool results, never the model's text |
| 2026-11-20 | "sure" | One defaults store (app/site: profile, Space, account) replaces Netflix-only and mail-only code now |
| 2026-11-20 | "go with ur recommendation" | Misheard name: ask "did you mean X?" when unsure, search with the corrected name when confident |
| 2026-11-20 | "every solution has to be generic, not for a specific case" | Kai fixes target the failure class, never one phrase |
| 2026-11-20 | "ur call" | Phone alerts via ntfy (instant, no account, generic text only); runner-up count peek. Built in stage 2 |
| 2026-11-21 | "sure do whatever" | Stage 1 reliability approved: eval set runs after every part; part 3.3 phone app installed over USB (phone connected) |
| 2026-11-22 | "sure, go ahead n start" | Stage 2 feel started; part 2 warm claude process measured first, kept only with numbers and his yes; now-playing read on mic-open ping, no poller; simple actions tone only |
| 2026-11-22 | "yes" | Stage 2 part 6 includes a new phone voice (Android TTS was muted 2026-11-20) |
| 2026-11-22 | "once functionality is set, ui next" | Stage 3 = phone UI redesign, after stage 2 |
| 2026-11-22 | "sure" | Order after phone WhatsApp card: warm model, now playing, follow-ups, voice + spoken replies, ntfy, then stage 3 UI; mockups offered after stage 2 |
