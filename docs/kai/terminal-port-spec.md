# Terminal port spec: iTerm to WezTerm

Decision: one adapter layer, one setting `terminal: wezterm`, backends `wezterm` (default) and `iterm` (fallback). Terminal.app is not used.
Finding: 15 integration points; 2 are already WezTerm-ready. Disk free 122 GB.

## Adapter interface
Python module `terminal_adapter` (shared by deck and agentic-os; stdlib only).

| Function | Purpose |
|---|---|
| `current_session_id(env) -> str` | Read id from env (`WEZTERM_PANE` plus socket, or `ITERM_SESSION_ID`) |
| `list_sessions() -> list[Session]` | Panes with id, cwd, title |
| `focus(session_id) -> None` | Raise window and select the pane |
| `send_text(session_id, text, submit=True) -> None` | Type text; `submit` adds Enter |
| `open_dir(path) -> str` | New window in folder; returns a status line |
| `run_command(cmd, cwd=None) -> str` | New window running a command |
| `launch_claude(path, prompt="") -> (bool, str)` | Same contract as `meeting.wezterm_launch` |

Config: `backend()` reads env `TERMINAL_BACKEND`, then `~/.config/terminal-adapter/config.toml`, then defaults to `wezterm`. Each backend sits behind one `_run(argv)` seam so tests stub it.

## Backend notes (checked with `wezterm cli --help` only)
- WezTerm 20240203. CLI has `list --format json`, `send-text`, `activate-pane`, `spawn --new-window --cwd`, `get-text`.
- `send-text` sends a bracketed paste. Use `--no-paste` for the allow/deny keys (`1`, `\x1b`) and for `\r`.
- `activate-pane` focuses inside WezTerm only. Add `open -a WezTerm` to raise the app. Needs design.
- Pane ids are small integers that reset when WezTerm restarts. Store `WEZTERM_PANE:WEZTERM_UNIX_SOCKET`; in `focus`, check the id exists in `list` first.
- `wezterm cli` from the daemon needs to find the GUI socket. Verify under launchd.
- `open_dir` uses `wezterm start --cwd`. `run_command` uses `wezterm start --cwd -- zsh -lc <cmd>`.
- iTerm backend keeps today's code (iterm2 API, AppleScript) unchanged.
- Impossible: none. Hard: reading the live session id for a pane outside WezTerm.

## Repos that change
| Repo | Change |
|---|---|
| deck | Rename field to `terminal_session_id` (keep reading old `iterm_session_id` from snapshots); `deck-hook.sh` sends both env vars; `server.py` seams call the adapter; `iterm2` becomes optional |
| agentic-os | `actions.py` and `chat.py` use the adapter; `iterm.py` and `meeting.wezterm_launch` move into backends; tests split |
| hooks | `~/.claude/settings.json` 10 events run `cc-status` (iTerm tool). Wrap in a guard script. Needs your yes before any edit |

## Tests
1. Unit: stub `_run`; assert exact argv for each function and backend (no windows).
2. Config: env beats file beats default.
3. Deck routes: keep the existing `_iterm_send` seam tests, renamed.
4. Snapshot: old `iterm_session_id` loads.
5. One supervised real check (you watch): open WezTerm, run Claude, press Focus and Send in deck; confirm focus, text lands, `\r` submits, allow/deny keys work; then `open_dir` from Kai.

## Risks
1. `cc-status` is a symlink into `/Applications/iTerm.app`. Deleting iTerm breaks 10 hook events. Unknown behaviour inside WezTerm.
2. Stale pane ids after a WezTerm restart point at the wrong pane. Send-text into the wrong pane is dangerous.
3. Allow/deny keys and `\r` are still unverified even on iTerm.
4. Focus needs two steps (pane plus app raise).

## Tasks (Sonnet, separate files)
| Task | Owns | Tokens |
|---|---|---|
| A: adapter module plus backends plus tests | new `terminal_adapter/` | ~150k |
| B: deck wiring, hook, field rename, tests | `deck/` | ~150k |
| C: agentic-os wiring, chat prompt, test split | `agentic-os/` | ~120k |
Order: A first, then B and C in parallel. Hooks edit is manual, after approval.

## Open questions
1. Where does the shared module live? Example: `~/coding-projects/terminal-adapter` installed with `uv pip install -e`. Recommend: yes, one package.
2. Keep iTerm installed? Example: needed while `cc-status` hooks point into it. Recommend: yes, until hooks are guarded.
3. Replace `cc-status`? Example: a no-op script when `$WEZTERM_PANE` is set. Recommend: yes, ask before editing settings.
4. Deck new-window default: tab or window? Example: Kai "open vyoma" opens a window today. Recommend: window.
