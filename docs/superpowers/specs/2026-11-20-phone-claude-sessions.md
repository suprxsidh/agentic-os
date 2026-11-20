# Phone block 4: live Claude sessions on the phone

## Gist (approve this)

Your phone gets its own screen for live Claude Code sessions. The Mac reads each session's WezTerm pane and types into it. The phone shows the session list, the latest output and approval prompts. You answer by voice or tap.

Proof: a prompt appears on the phone; one tap approves it.

## Why this design

| Option | Live session? | Own UI? | Verdict |
|---|---|---|---|
| Official Remote Control | Yes | No (you dislike it) | Fallback only |
| `claude -p --resume` | No: it forks a second run | Yes | Rejected: clashes with an open session |
| Pane bridge (WezTerm) | Yes: same session, same screen | Yes | Chosen |

Facts checked 2026-11-20: `wezterm cli` lists panes, reads them (`get-text`) and types into them (`send-text`). `~/.claude/settings.json` has `Notification` and `Stop` hooks.

## Parts

1. **Hook emitter (Mac).** A script on the `Notification` and `Stop` hooks. It appends one line per event to `~/.config/agentic-os/claude_events.jsonl`. Each line has the session id, pane id, project folder, event and a short text.
2. **Session service (Mac, in `agentd`).** It lists panes running `claude`. It reads a pane's last 60 lines. It sends text or a single key to a pane. It never touches panes that are not running `claude`.
3. **Relay messages.** Three new signed message types, same crypto as today:
   - `sessions`: phone asks, Mac replies with a list (title, folder, state, last line).
   - `tail`: phone asks for one session's last N lines.
   - `say`: phone sends text or a key (`1`, `2`, `3`, `Enter`, `Esc`, `Up`, `Down`) to one session.
4. **Push on events.** A `Notification` event (Claude waits for you) sends a nudge through the existing `/listen` socket. The phone shows a notification.
5. **Phone screen.** A "Sessions" tab. Each row shows folder, state (working, waiting, idle) and the last line. A tap opens the session: the last 60 lines, plus a voice button and approval buttons.

## Message shapes (step 2)

| Phone sends | Mac replies |
|---|---|
| `{"type":"sessions"}` | `sessions_reply`: ok, list of pane_id, title, folder, state (waiting, idle, working, unknown), last, is_work, plus optional `kind` ("pane" or "transcript") and `session_id`. A transcript-only row has no pane_id |
| `{"type":"tail","pane":7,"n":60}` | `tail_reply`: ok, pane_id, lines. `n` max 60 |
| `{"type":"tail","session":"<id>"}` | `tail_reply`: ok, session_id, lines ("you:", "claude:", "[tool X]"). Pane plus session is refused |
| `{"type":"say","pane":7,"text":"hi"}` | `say_reply`: ok, text ("sent" or the refusal reason) |
| `{"type":"say","pane":7,"key":"1","tap":true}` | same |
| `{"type":"say","session":"<id>","text":"hi"}` | refused: "read-only: this session has no WezTerm pane" |
| Mac pushes (no request) | `{"type":"alert","session_id":"<id>","pane":7,"folder":"proj","is_work":false,"text":"Claude needs you"}`. `pane` -1 = none. 1 h expiry. No content in `text` |

Alerts: agentd tails `claude_events.jsonl` from its end. Each `Notification` sends one alert, except idle texts. Max 1 per session per 120 s. Logged without text.

Transcripts (`~/.claude/projects/*/<id>.jsonl`, changed in 24 h) give any terminal a read-only row. A pane with a same-cwd transcript takes its `last` and `state`. State: working (file changed under 15 s), waiting (last entry is a tool call, or a newer Notification hook event), else idle.

Rules: keys 1, 2, 3, Enter, Up and Down need `tap` exactly `true`; Esc does not. Text "1", "2", "3", "Enter", "Up" or "Down" counts as a key. Text plus key, or neither, is refused. So is a bad `n` or pane. A refusal never crashes the drain.

## Safety rules

- Tier 1 (read): list and tail. No tap needed.
- Tier 2 (write): `say` needs the paired phone's signature, as today. Approval keys (`1`, `2`) need one tap. Voice approval comes in a later block, after the guardrails are proven (decided 2026-11-20).
- The Mac refuses `say` to any pane not running `claude`.
- The Mac refuses `say` when the pane shows a prompt that is not a Claude prompt (a shell, an editor).
- Work panes (folder under `~/Intern Projects` or the EEN repos) are writable from the phone, behind a stricter work filter (decided 2026-11-20): text max 500 characters; refuse text with secret patterns, pushes or copies to personal accounts, or `rm -rf` and `curl | sh` shapes; every approval key needs its own tap.
- Every request and result goes to `~/brain/kai/phone_log.jsonl`. Pane text in the log is cut to 200 characters per line.
- Pane text can hold secrets. It travels sealed through the relay and the relay keeps it 1 hour, not 7 days.

## Out of scope for block 4

- Typing into sessions outside WezTerm (Antigravity, VS Code). They are read-only via transcripts.
- Starting a new session from the phone (block 4b).
- Streaming output as it types. Block 4 polls every 3 s while the session screen is open.
- A better voice and speech engine. Both wait for their own block.

## Build steps (small blocks, tests by a second agent)

| Step | Proof |
|---|---|
| 1 Hook emitter + pane reader, CLI only: `agentic claude list|tail|say` | Say "1" into a test session from the terminal |
| 2 Relay message types + Mac handlers + guards | Fake phone lists, tails and answers a prompt; guard tests refuse a shell pane |
| 3 Android Sessions tab | Phone lists this very session |
| 4 Push on `Notification` | Prompt appears on the phone within 5 s |
| 5 Security review, then your live test | You approve a prompt from the phone |

## Cost estimate

About 350k to 450k tokens in total (past actuals: block 1a 280k; 300k per SDD task). I report the actual at the end.

## Decisions (2026-11-20)

1. Work panes are writable, with the stricter work filter above.
2. Voice approval is wanted, but later, after guardrails are proven.
3. Auto mode for steps 1 to 4; ask before the relay deploy.

## Suggestions (not done)

- Alias `claude-rc` for official Remote Control.
