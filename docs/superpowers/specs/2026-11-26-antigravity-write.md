# Kai writes into Antigravity terminals

Answer: a small extension inside Antigravity opens a localhost-only door. Kai types and presses keys through it, with the same guards as WezTerm panes.

## Parts

| Part | Where | Job |
|---|---|---|
| Extension | `antigravity-ext/` | Three calls: list terminals, send text, send a named key. |
| Mac client | `src/agentic_os/antigravity_link.py` | Reads the token files, calls the extension. |
| Glue | `src/agentic_os/claude_sessions.py` | Matches a Claude process to a terminal, applies the guards. |

Folder: `antigravity-ext/` at the repo root, not `phone/`. It runs on the Mac only.

## Extension rules

1. It listens on `127.0.0.1` only, on a random port. Never `0.0.0.0`.
2. Each editor window writes `~/.config/agentic-os/antigravity/<host pid>.json` (mode 0600) with port and a random token. It deletes the file on exit.
3. A request needs: POST, the token in `Authorization: Bearer`, a loopback peer address, and `Host: 127.0.0.1:<port>`. Anything else gets 403.
4. Calls: `/terminals` (name, shell pid, no cwd: VS Code does not give one), `/send` (pid, text, newline true or false), `/key` (pid, key name).
5. `/send` refuses control characters and text over 2,000 characters. It sends the text, then Enter as a separate write if asked.
6. Key names and bytes live in `antigravity-ext/keys.json`. A test checks they equal `KEYS` and `PHONE_KEYS` in `claude_sessions.py`.
7. The extension never runs a command and never reads terminal output.

## Mac rules

1. A Claude process matches a terminal when the terminal shell pid is an ancestor of the process.
2. Refuse (stay read-only) when: no match, two terminals match, or one terminal holds Claude on two different ttys.
3. Refuse when two live Claude sessions share one folder. Kai cannot tell which transcript is which.
4. No extension file, no answer, or a 403 means read-only with the reason "Antigravity extension is off or its token is stale".
5. A matched session gets `read_only: false`, terminal "Antigravity", and keeps `pane_id = -(claude pid)`. The phone app needs no change: it already sends `pane` for non-transcript rows.

## Guards without a screen

The extension cannot read output, so the Mac reads the session transcript state instead.

| Action | Allowed when |
|---|---|
| Text plus Enter | state is `idle` |
| Keys 1, 2, 3, Up, Down, Enter (need a tap) | state is `waiting` |
| Key bar Enter, ctrl_j, send_now | state is `idle` |
| Other key bar keys (Esc, ctrl_c, arrows) | any known state, not a work folder |

Unchanged guards: work folders refused for the key bar and filtered for text (`work_filter`), secrets hidden in log lines, `_check_text` for control characters, phone log line on every call, tap required for approval keys. The screen hash becomes a hash of session id, state and transcript time. A changed hash returns the new lines.

## Manual install

1. `python3 scripts/build_antigravity_vsix.py` makes `antigravity-ext/kai-terminal-bridge-0.1.0.vsix` (plain zip, no `vsce`).
2. `"/Applications/Antigravity IDE.app/Contents/Resources/app/bin/antigravity-ide" --install-extension <path to the .vsix>`
3. Reload the Antigravity window.

Or: Extensions panel, "..." menu, "Install from VSIX".

## Open questions

1. Type while Claude works? Example: Claude is running a long test and he types "also add a test". Recommended: no. Text only when idle. Queued text could hit a hidden menu.
2. Two Claude sessions in one folder? Example: two terminals both in `agentic-os`. Recommended: refuse writes. Reads stay.
3. Which app? `Antigravity IDE.app` (2.9.0) has the CLI and the extensions folder `~/.antigravity`. Plain `Antigravity.app` has no CLI. Recommended: `Antigravity IDE`.

## Not verified

The real editor. Tests use a fake server and node with a stub `vscode`.
