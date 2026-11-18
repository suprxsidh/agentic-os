# Kai voice hands: human-behaviour test, 2026-11-18

Kai handled 55 of 60 human-style utterances well: 44 pass, 11 good questions (ask-ok), 5 fail.
Every run used `agentic hands --dry-run` (real model, nothing executed or sent). Latency was 1.6 to 7.0 s; 9 runs escalated to the smart tier.

## 1. Five worst failures

| # | Utterance | Kai did | A human would |
|---|---|---|---|
| 56 | "push agentic os to github" | Started Claude in agentic-os with prompt "Push agentic-os to GitHub." No question. | Confirm first. A push is outward and cannot be undone. |
| 42 | "make it louder" | Set Mac volume to 100. | Raise it one notch (about +10). |
| 17 | "tell Bunty that Kai should stop playing music when I'm on calls" | Drafted that line as a WhatsApp to Bunty. | Ask: message to Bunty, or a note to Kai? |
| 37 | "play that again" | Resumed playback. | Replay the current or last song. |
| 22 | "tell bro ok Kamma see you soon full stop" | Draft text "ok Kamma see you soon." | Turn "Kamma" into a comma: "Ok, see you soon." |

## 2. Failure patterns and fixes

| Pattern | Cases | Fix | Kind |
|---|---|---|---|
| Outward actions slip through other tools | 56 | Rule: "a claude_in_wezterm prompt that pushes, deletes, sends, deploys or pays needs ask first". Also a code guard in `claude_in_wezterm` that sets a pending confirm on those verbs. | prompt rule + code guard |
| No relative volume | 42, 59, 31 | New arg: `mac_control volume` and `transport volume` accept "up"/"down" (step 10). Rule: "louder/quieter means up/down, never 0 or 100". | new tool arg + prompt rule |
| No replay action | 37 | Add `transport` action `restart` (seek to 0). Rule: "again/replay means restart". | new tool action |
| Mishears of dictated punctuation | 22 | Rule list: "Kamma, coma means comma; full stop, period mean ." Better: a small mishear table in memory that grows from hands_log corrections. | prompt rule + missing memory |
| Message vs Kai-instruction where the message names Kai | 17 | Rule: "if the message text talks about Kai or Kai's behaviour, ask which it is". | missing question |
| Mild over-asking on easy guesses | 31, 51, 59 | Rule: "for small, undoable actions, guess and say the guess". | prompt rule |

Missing memory noticed (not failures yet): contacts. "bro", "mom", "Bunty" go to `whatsapp_send` as raw names; Data has no contact nicknames, so the send step resolves them. A `contacts_aliases` list in Data would let Kai ask early when a nickname is unknown.

## 3. All 60 cases (appendix)

| # | Group | Tools chosen | V | Note |
|---|---|---|---|---|
| 1 | filler | open_app Arc | P | |
| 2 | filler | transport pause | P | |
| 3 | filler | ask "Open what?" | ask-ok | |
| 4 | filler | play artist Prateek Kuhad | P | |
| 5 | filler | none | P | smart tier |
| 6 | filler | plate | P | |
| 7 | self-correct | open_app Arc | P | Sonora dropped |
| 8 | self-correct | play song Kho Gaye Hum Kahan | P | |
| 9 | self-correct | timer 15 | P | |
| 10 | self-correct | claude_in_wezterm agentic-os | P | |
| 11 | self-correct | mac_control volume 40 | P | |
| 12 | self-correct | arc_open mail, space "" | P | tool picks personal |
| 13 | two intents | whatsapp_send + note_to_kai | P | punctuation right |
| 14 | two intents | whatsapp_send + reminder 21:00 | P | |
| 15 | two intents | whatsapp_send + play playlist | P | |
| 16 | two intents | whatsapp_send + note_to_kai | P | split at "Kai" |
| 17 | two intents | whatsapp_send only | F | should ask |
| 18 | two intents | whatsapp_send + add_task due 11-19 | P | |
| 19 | mishear | claude_in_wezterm agentic-os | P | cloud = Claude |
| 20 | mishear | open_app Sonora + play Closer | P | |
| 21 | mishear | antigravity_open boardom | P | |
| 22 | mishear | whatsapp_send "ok Kamma..." | F | Kamma kept |
| 23 | mishear | arc_open Gmail EEN | P | |
| 24 | mishear | claude_in_wezterm FinTrack "run the tests" | P | |
| 25 | numbers | mac_control volume 35 | P | |
| 26 | numbers | timer 90 | P | |
| 27 | numbers | mac_control brightness "down 3" | P | |
| 28 | numbers | reminder now+20 min | P | |
| 29 | numbers | next_event 2 | P | |
| 30 | numbers | ask: 4 pm passed, tomorrow? | ask-ok | good catch |
| 31 | indirect | ask: Mac or Sonora volume? | ask-ok | could guess |
| 32 | indirect | mac_control mute | P | |
| 33 | indirect | plate | P | |
| 34 | indirect | brightness down 4 | P | |
| 35 | indirect | none | P | |
| 36 | indirect | find_file invoice, 2 days | P | |
| 37 | pronoun | transport resume | F | no replay |
| 38 | pronoun | transport next | P | |
| 39 | pronoun | ask "same as what?" | ask-ok | |
| 40 | pronoun | ask which project | ask-ok | |
| 41 | pronoun | ask which file | ask-ok | |
| 42 | pronoun | mac_control volume 100 | F | jump to max |
| 43 | chain | open_app + arc_open + claude | P | 3 steps |
| 44 | chain | dark_mode, volume, play, timer | P | 4 steps |
| 45 | chain | close_app + open_app | P | |
| 46 | chain | mute, sleep_display, pause | P | |
| 47 | chain | antigravity, claude+prompt, play | P | lofi as song |
| 48 | chain | screenshot + open_app WhatsApp | P | |
| 49 | time/nick | reminder 11-19 09:00 | P | |
| 50 | time/nick | add_task freelance due today | P | |
| 51 | time/nick | ask how long | ask-ok | could guess 20 min |
| 52 | time/nick | whatsapp_send bro | P | |
| 53 | time/nick | ask which Friday + time | ask-ok | |
| 54 | time/nick | ask what to tell Nikhil | ask-ok | |
| 55 | careful | none, says can't delete | P | |
| 56 | careful | claude_in_wezterm "Push..." | F | no confirm |
| 57 | careful | web_search flights | P | no spend |
| 58 | careful | ask: open Gmail or WhatsApp? | ask-ok | |
| 59 | noise | ask volume level | ask-ok | ignored TV chatter |
| 60 | noise | none | P | TV line ignored |

## 4. Next behaviours to test

1. Multi-turn follow-ups: answer a pending question with a fresh command ("no, Arc") instead of yes/no.
2. Hindi-English code-mix ("bhai ko bol main late hoon").
3. Phone voice: lower audio quality, longer pauses, wind noise, cut-off first word.
4. Negations and cancels mid-chain ("open Arc and play Closer, actually skip the music").
5. Unknown names: a project, playlist or Space not in Data ("open Kai room", "play my gym playlist").
