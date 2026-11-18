# Kai Jarvis roadmap and phone link (spec, 2026-11-18)

**Answer:** Link the phone through one private Telegram bot; Telegram's server holds messages while the Mac sleeps, and `agentd` drains them on wake. Relay Claude sessions through hooks plus `wezterm cli`, so no session needs a restart.

**Spec card:** Scope fixed: ladder levels 1 to 3 (minimum), levels 4 to 7 ranked stretch. Free tools only. 0 new always-on processes. Permission mode for the build: approval-gated.

**Open questions**
1. Is your phone Android or iPhone? Example: anilist-continue ships an Android app, so I assume Android. If iPhone, iMessage to self beats ntfy as fallback. Recommended: tell me; Android assumed.
2. Telegram bot as primary, yes/no? Example: you send "run the tests in boardom" to `@kai_xyz_bot`. Telegram's server sees the text (not end-to-end encrypted). Recommended: yes.
3. When you are away, may a Claude permission prompt go to the phone instead of the Mac screen, yes/no? Example: "boardom wants Bash: npm test. yes / no". Recommended: yes.

## 1. Jarvis ladder

Facts: the Mac slept 130 times in 15 days (about 9 a day), so a wake queue matters. Of 67 hands commands, 58 stayed on the cheap model (88%, good). Gap (bad): the log stores no tool names or results, so Kai can not learn yet. Top apps by switches: Appendix F.

| Level | He sees | Needs | Effort | Risk |
|---|---|---|---|---|
| 1. Full log (**next**) | Nothing new; every command logs tools, result, time, tier | Log schema v2 in `hands.py` | S | Low |
| 2. Phone link (**next**) | Text or voice to Kai from the phone; reply arrives when the Mac is awake | Telegram bot, wake drain | M | Medium |
| 3. Session relay (**next**) | "What is boardom doing?" from the phone; answers prompts yes/no | Hooks, `wezterm cli` | M | Medium |
| 4. Learner | Weekly "You did X then Y 6 times. Make it one step? yes/no" | Level 1 data, 2+ weeks | M | Low |
| 5. Self-repair | "I misheard 'sonora' as 'sonar' 3 times. Add a hint? yes/no" | Level 1 | S | Low |
| 6. Initiative | On wake: "2 queued jobs done, 1 waits for your yes" | Levels 2, 3 | M | Medium |
| 7. Long jobs | "Fix the failing tests in boardom" runs alone, reports back, under a spend cap | Levels 3, 6, caps | L | High |
| 8. Talk back | Kai speaks | Last, by your rule | M | Low |

## 2. Learning loop

Kai learns; she gets no hand-built shortcuts. Weekly, one Haiku call reads the log. It finds repeated chains, retries, failures and "no, not that". She proposes up to 3 fixes with counts and asks once. On yes, she writes the fix as data (hint word, alias, prompt example), never code. She reverts a fix that raises failures. Steps: Appendix C.

## 3. Phone link and wake queue

Telegram holds undelivered bot messages for 24 hours.

| Step | What happens |
|---|---|
| 1 | You send text or a voice note to your bot. Phone shows one tick |
| 2 | Mac asleep: Telegram holds it. Mac awake: `agentd` long-polls (`getUpdates`, 50 s) and gets it in about 1 s |
| 3 | On wake, the existing `NSWorkspaceDidWakeNotification` hook in `ui/scheduler.py` starts an immediate poll after 15 s settle |
| 4 | `agentd` drops senders not on the allowlist (your Telegram user id) |
| 5 | Voice: `ffmpeg` turns the `.ogg` into WAV; Apple speech writes text |
| 6 | Text goes to `agentic hands`, same path as Fn voice |
| 7 | Kai replies in the chat with the result |
| 8 | Outward actions get Yes/No buttons; the step waits for your tap |

Duplicates, ordering, expiry and fallback rules: Appendix D.

Stays on the Mac: the model call, hands, brain, bot token (`~/agentic-os/.env`), allowlist, logs.

## 4. Claude-session relay

Channels need each session restarted with a flag. Hooks plus `wezterm cli` work with running sessions.

| Need | Mechanism |
|---|---|
| List sessions | A `SessionStart` hook writes `{session_id, cwd, $WEZTERM_PANE}` to `~/brain/kai/live_sessions/`; `wezterm cli list` finds older sessions by cwd and prunes dead panes |
| Send a message | `wezterm cli send-text --pane-id N --no-paste "<text>"`, then a carriage return |
| Read the reply | A `Stop` hook saves `last_assistant_message`; Kai sends a 600-character summary |
| Status | Last hook event per session: working, waiting, idle |
| Permission prompt | A `PermissionRequest` hook asks `presence.py`. You at the Mac: no change. Away: Kai sends Yes/No buttons and waits up to 10 min (hook limit 600 s) |
| No answer | Hook returns nothing; the Mac dialog stays open |

Kai types into a session only one you name. She never answers a prompt herself.

## 5. Safety rules

| Rule | Detail |
|---|---|
| Outward actions | WhatsApp send, git push, email, any Claude permission: one phone tap each |
| Unattended allowlist | open, play, status, read summaries, add task, queue a session message after your send |
| Never unattended | delete, push, send to others, spend over cap, EEN (work) projects |
| Spend cap | 50k tokens a day for phone traffic; Kai stops and says so |
| Kill switch | Send "kai stop": drain stops, pending buttons expire, flag `~/brain/kai/phone_off` set |
| Stale confirms | A button older than 10 min does nothing |

## 6. Build blocks

Eight blocks, listed in Appendix E, each with an integration check. Another agent writes tests for blocks 2, 3, 5 and 7 from this spec. Hook edits to `~/.claude/settings.json` need your yes first.

## 7. Suggestions (not done)

A free Cloudflare Worker queue removes the 24-hour limit. Tailscale later joins the homelab.

## Appendix A: transport facts

| Transport | Queue while Mac sleeps | Voice | Cost | Privacy | Setup | Verdict |
|---|---|---|---|---|---|---|
| Telegram bot | Yes, 24 h | Yes | Free | Server sees text | 10 min | Primary |
| ntfy.sh | Yes, 12 h | Attachments, 3 h | Free | Topic name is the key | 5 min | Fallback |
| WhatsApp self-chat | Yes | Yes | Free | E2E | Read local DB | Fragile layout, no clean reply |
| iMessage to self | Yes | Yes | Free | E2E | Full Disk Access | iPhone only |
| GitHub issue | Yes, forever | No | Free | Private repo | 15 min | Clunky on phone |
| Syncthing, iCloud | No (both ends awake) | Files | Free | Local | Medium | Rejected |
| Tailscale, Cloudflare tunnel | No | Via web | Free | Good | Medium | Homelab later |
| Claude Remote Control | Reconnects on wake | Claude app | Plan | Anthropic stores transcript | Low | You rejected its interface |
| Claude channels (Telegram plugin) | Yes, 24 h | Yes | Free | Server sees text | Restart each session with flag | One bot per session |

## Appendix C: learning loop steps

| Step | What Kai does |
|---|---|
| 1 | Logs each command: tools, args shape (not text), result, error, ms, tier |
| 2 | A weekly job (one Haiku call) reads the log and finds repeated chains, retried commands, failures and "no, not that" |
| 3 | It writes up to 3 proposals to `~/brain/kai/proposals.md`, each with counts |
| 4 | It asks you once, in the room or on the phone |
| 5 | On yes, it writes the fix as data (a hint word, an alias, a prompt example), never as code |
| 6 | It checks the next 2 weeks; it reverts a fix that raises the failure count |

## Appendix D: queue rules

| Rule | Value |
| Rule | Value |
|---|---|
| Duplicates | Kai stores the last `update_id` and the drained ids in `~/brain/kai/phone_queue.jsonl`; a repeat id is skipped |
| Ordering | By `update_id`, one at a time |
| Expiry | Telegram drops after 24 h. Kai asks "Still want this?" for any item older than 6 h |
| Unattended | Read-only and Kai-internal steps only (see section 5) |
| Fallback | ntfy.sh with a 32-character random topic; text only; 12 h cache |

## Appendix E: build blocks

| # | Block | Integration check |
|---|---|---|
| 1 | Log schema v2 | `room_scenarios.py` passes; 10 commands log full rows |
| 2 | Telegram poller in `agentd`, allowlist, queue file | Stub API test; real text "pause" pauses Sonora |
| 3 | Wake drain | Sleep Mac, send 3 texts, wake: 3 run in order, none twice |
| 4 | Voice notes | One phone voice note gives the right text |
| 5 | Buttons for outward actions | WhatsApp send to self waits for the tap |
| 6 | Session registry and send | Phone "list sessions" matches `wezterm cli list` |
| 7 | Stop and PermissionRequest hooks | Away test: prompt reaches phone; yes runs the tool |
| 8 | Weekly learner | Fake log with a repeated chain gives 1 proposal |

## Appendix F: app switches, 15 days

| App | Switches |
|---|---|
| Arc | 2,170 |
| Antigravity | 1,197 |
| WhatsApp | 1,063 |
| WezTerm | 1,025 |
| Zulip | 472 |
| Sonora | 169 |

## Appendix B: sources

| Fact | Source |
|---|---|
| Channels, permission relay | code.claude.com/docs/en/channels, /channels-reference |
| Remote Control | code.claude.com/docs/en/remote-control |
| Hooks, 600 s timeout | code.claude.com/docs/en/hooks |
| Telegram 24 h | core.telegram.org/bots/api |
| ntfy 12 h cache | docs.ntfy.sh/config |
| Local | `wezterm cli --help`, ffmpeg, bun, activity counts |
