# Kai app launcher ("hands", phase 1: open/activate) — design

Date: 2026-08-02
Status: approved (user going with recommended options)

## Context

User wants Kai to eventually orchestrate full work setups by voice ("I'm at
work, launch Antigravity, open the Eagle Eye project, run /recap") — a
"calendar manager to orchestrator" evolution. That's a large, multi-part
vision spanning: app launching, project-aware launching, running commands
inside launched apps, per-app interaction verbs, work/personal safety
boundaries, and eventually voice control instead of typed chat.

This spec scopes down to the first, foundational slice, per explicit user
decision: **just launch/open any named macOS app**, generically, for the
named set (Arc, iTerm, Antigravity, Spotify, Settings, Calendar, Zulip) and
any other installed app. Real in-app interaction (Spotify play/pause,
Antigravity+Claude-Code-with-a-command, Settings deep-links, Zulip
messaging) is explicitly deferred to future, separate design passes — each
needs its own automation surface and, for work apps (Zulip, and Antigravity
when pointed at the EEN project), its own care around the
"Kai never acts inside work apps autonomously, read-only is fine" boundary
the user set. That boundary isn't load-bearing yet at "launch only" scope
(activating a window takes no action inside the app), but it becomes
central to whatever comes next.

Prior art found in `~/Kai 2.0/tools.py` (parts-donor repo, `future_plans.md`
already lists "port Spotify/audio/iTerm2 integration" as an approved-but-
unbuilt idea): a working `open_mac_app` — Spotlight (`mdfind`) index, fuzzy
name match (that repo uses `rapidfuzz`), AppleScript `activate`. Reusable in
spirit, but its AppleScript string escaping only escapes quotes, not
backslashes-then-quotes — the exact injection risk `agentic-os`'s own
`CLAUDE.md` already documented and fixed once, in `digest.py`'s
`_applescript_string`. Port the *idea*, not that file's escaping.

## Design

**New module: `src/agentic_os/mac_apps.py`**

```python
from __future__ import annotations

import subprocess
from difflib import get_close_matches

from .applescript import applescript_string

_MATCH_CUTOFF = 0.6
_SUBPROCESS_TIMEOUT = 5.0


def _index_applications() -> list[str]:
    try:
        result = subprocess.run(
            ["mdfind", 'kMDItemKind == "Application"'],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return []
    if result.returncode != 0:
        return []
    names = []
    for line in result.stdout.strip().splitlines():
        line = line.strip()
        if line.endswith(".app"):
            names.append(line.rsplit("/", 1)[-1][: -len(".app")])
    return names


def _find_best_match(query: str, app_names: list[str]) -> str | None:
    matches = get_close_matches(query, app_names, n=1, cutoff=_MATCH_CUTOFF)
    return matches[0] if matches else None


def open_app(app_name: str) -> str:
    app_names = _index_applications()
    if not app_names:
        return "Could not index installed applications (Spotlight unavailable)."

    matched = _find_best_match(app_name, app_names)
    if matched is None:
        return f"No installed application matching '{app_name}'."

    script = f"tell application {applescript_string(matched)} to activate"
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=_SUBPROCESS_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return f"Timed out opening '{matched}'."
    except FileNotFoundError:
        return "osascript not found — is this macOS?"

    if result.returncode != 0:
        return f"AppleScript error opening '{matched}': {result.stderr.strip()}"
    return f"opened {matched}."
```

Notes on deviations from the `~/Kai 2.0` prior art, deliberate:
- `difflib.get_close_matches` (stdlib) instead of `rapidfuzz` — no new
  dependency for a small (~few hundred entries), infrequent (chat-triggered,
  not per-tick) match. `_MATCH_CUTOFF = 0.6` is `difflib`'s similarity-ratio
  scale (0-1), not `rapidfuzz`'s 0-100 partial-ratio scale — not a
  transliteration of the old threshold, a fresh pick for the new scorer.
- App name extraction is done with plain string slicing
  (`line.rsplit("/", 1)[-1][:-len(".app")]`) instead of `pathlib.Path`,
  matching this repo's existing lightweight style in similar spots (no
  `Path` import needed just to strip a suffix).
- Uses the shared `applescript_string` (see below) instead of duplicating
  escaping logic.
- Every failure path returns a human-readable string, never raises — this
  return value becomes the chat reply text directly.

**New shared module: `src/agentic_os/applescript.py`**

```python
from __future__ import annotations


def applescript_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
```

**Modify `src/agentic_os/digest.py`**: remove its private
`_applescript_string` (lines 55-57) and its two call sites in
`send_notification`, replacing them with an import of the shared
`applescript_string` from the new module. No behavior change — same
function body, moved.

**Modify `src/agentic_os/actions.py`**: add one handler and one registry
entry, following the exact existing pattern (compare `_add_task`/
`_save_fact` — no confirm step, no `ActionContext` fields needed since this
action doesn't touch the brain):

```python
from . import mac_apps
...

def _open_app(ctx: ActionContext, cmd: dict) -> str:
    return mac_apps.open_app(cmd["name"])
```

```python
ACTIONS: dict[str, ActionSpec] = {
    ...
    "mute_loop": ActionSpec("immediate", _mute_loop),
    "open_app": ActionSpec("immediate", _open_app),
}
```

**Modify `src/agentic_os/chat.py`**: add one line to `_SYSTEM_TEMPLATE`'s
action grammar (after the `mute_loop` line, before "Refer to existing
events..."):

```
- {{"action": "open_app", "name": "..."}} — opens/activates a macOS \
application by name (e.g. "Arc", "iTerm", "Spotify", "Zulip", "Antigravity", \
"System Settings", "Calendar"). Fuzzy-matched against installed apps — use \
the name the user said, don't guess at exact bundle names.
```

## Out of scope (future passes, not this one)

- Project-aware launching (`antigravity-ide <path>`), the
  `.vscode/tasks.json` auto-run mechanism for "Claude Code literally inside
  Antigravity," and the work/EEN read-only boundary that goes with it —
  already designed in conversation, not yet spec'd; a separate pass.
- Per-app interaction verbs: Spotify play/pause/search, Settings deep-links
  (`x-apple.systempreferences:...`), Arc URL/tab opening, Zulip (with its
  work-app boundary enforced), Mail/Notes/Reminders/etc.
- Any workflow registry / trigger-phrase-to-sequence mechanism — this spec
  is a single stateless action, not a saved workflow.
- Voice control.

## Testing

Mirror the existing `test_digest.py` pattern for `subprocess`-touching code
(`monkeypatch.setattr(module.subprocess, "run", lambda *a, **k: ...)` —
never hit real Spotlight/AppleScript in tests):

- `applescript.py`: move `test_send_notification_calls_osascript_with_escaped_strings`
  and `test_send_notification_escapes_backslashes`'s escaping assertions
  into a direct unit test of `applescript_string`, in a new
  `tests/test_applescript.py` — the digest tests already prove behavior via
  `send_notification`, but the string function deserves its own direct
  tests now that it's shared.
- `mac_apps.py` (new `tests/test_mac_apps.py`): mock the `mdfind` call to
  return a small fixed app list, mock the `osascript` call, and cover:
  exact-name match activates and returns `"opened X."`; fuzzy/partial name
  matches the right app; no-match returns the not-found string without
  calling `osascript` at all; `mdfind` returning empty/erroring is handled
  gracefully; the AppleScript command sent to `osascript` uses properly
  escaped app names (a name containing a quote or backslash, even though
  unlikely for a real `.app` name, must not break the script).
- `actions.py` / `chat.py`: no new automated test needed beyond what
  `mac_apps.py`'s own tests cover — `_open_app` is a one-line pass-through
  with no logic of its own (existing precedent: other simple pass-through
  handlers like `_mute_loop` aren't separately unit-tested either, the
  covered module underneath is). Manual verification instead, via
  `uv run agentic chat "open arc"` against the real machine.
