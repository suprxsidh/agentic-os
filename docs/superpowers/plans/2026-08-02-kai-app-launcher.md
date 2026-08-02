# Kai App Launcher Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Kai can open/activate any named macOS application from a chat message (e.g. "open Arc"), for any installed app — no hardcoded allowlist.

**Architecture:** A new `mac_apps.py` does the actual work (Spotlight index + fuzzy match + AppleScript activate, ported from `~/Kai 2.0` with safe escaping and no new dependency), wired into the existing chat-action system exactly like every other action (`add_task`, `mute_loop`, etc.) — one handler in `actions.py`, one registry entry, one line in `chat.py`'s action grammar. A small shared `applescript.py` is extracted from `digest.py` first, since it's about to have two call sites.

**Tech Stack:** Python 3.12+, pytest, stdlib `difflib` (no new dependency — deliberately not `rapidfuzz`, which the `~/Kai 2.0` prior art used).

## Global Constraints

- No new dependencies (per design: `difflib.get_close_matches`, not `rapidfuzz`).
- Every failure path in `mac_apps.open_app` returns a human-readable string — it must never raise, since its return value becomes chat reply text directly.
- AppleScript string construction must use the shared, correctly-ordered escaper (backslashes escaped before quotes) — never a naive quote-only escape.
- `noticer.py`/`digest.py`-style: mock `subprocess.run` in tests, never touch real Spotlight/AppleScript/OS state in the test suite.
- Follow the existing action-registration pattern in `actions.py`/`chat.py` exactly — no new dispatch mechanism.

**Deviation from the committed spec (`docs/superpowers/specs/2026-08-02-kai-app-launcher-design.md`), decided during planning:** `_find_best_match` lowercases both the query and the candidate app names before matching (mapping back to the original casing for the result). The spec's draft code was case-sensitive, which would silently fail on almost any real usage — a user saying "arc" (lowercase, as people actually type/speak it) wouldn't match the installed app name "Arc" under `difflib`'s case-sensitive comparison in every case, and multi-word names like "System Settings" need the same care. This is a correctness fix, not a scope change.

---

### Task 1: Extract shared `applescript.py`

**Files:**
- Create: `src/agentic_os/applescript.py`
- Modify: `src/agentic_os/digest.py` (remove private `_applescript_string`, import the shared one)
- Test: `tests/test_applescript.py` (new)

**Interfaces:**
- Produces: `applescript_string(value: str) -> str` — wraps `value` in double quotes for safe embedding in an AppleScript source string, escaping backslashes before quotes. Task 2's `mac_apps.py` imports this.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_applescript.py`:

```python
from agentic_os.applescript import applescript_string


def test_wraps_plain_value_in_quotes():
    assert applescript_string("hello") == '"hello"'


def test_escapes_double_quotes():
    assert applescript_string('say "hi"') == '"say \\"hi\\""'


def test_escapes_backslashes():
    assert applescript_string("back\\slash") == '"back\\\\slash"'


def test_escapes_backslash_before_quote_in_correct_order():
    assert applescript_string('a\\"b') == '"a\\\\\\"b"'
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ~/agentic-os && uv run pytest tests/test_applescript.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'agentic_os.applescript'` (the module doesn't exist yet).

- [ ] **Step 3: Create `src/agentic_os/applescript.py`**

```python
from __future__ import annotations


def applescript_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ~/agentic-os && uv run pytest tests/test_applescript.py -v`
Expected: PASS (4/4).

- [ ] **Step 5: Update `src/agentic_os/digest.py` to use the shared function**

Remove this function (currently at `digest.py:55-57`):

```python
def _applescript_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
```

Add this import near the top of `digest.py`, alongside the other `from .` imports (it sorts before `.brain` alphabetically):

```python
from .applescript import applescript_string
```

Update `send_notification` (currently at `digest.py:60-64`) to call the imported function instead of the now-removed local one — replace both occurrences of `_applescript_string` with `applescript_string`:

```python
def send_notification(title: str, body: str) -> None:
    script = (
        f"display notification {applescript_string(body)} "
        f"with title {applescript_string(title)}"
    )
    subprocess.run(["osascript", "-e", script], check=True, capture_output=True)
```

- [ ] **Step 6: Run the full test suite**

Run: `cd ~/agentic-os && uv run pytest -q`
Expected: full suite PASSES, including the existing `tests/test_digest.py::test_send_notification_calls_osascript_with_escaped_strings` and `test_send_notification_escapes_backslashes` unchanged (they test through `digest.send_notification`, not the removed private function directly, so this refactor is behavior-transparent to them).

- [ ] **Step 7: Commit**

```bash
cd ~/agentic-os
git add src/agentic_os/applescript.py src/agentic_os/digest.py tests/test_applescript.py
git commit -m "refactor: extract shared applescript_string from digest.py

No behavior change — digest.py's send_notification uses the same
escaping logic, now in its own module since mac_apps.py (next task)
needs it too."
```

---

### Task 2: `mac_apps.py` — Spotlight index, fuzzy match, activate

**Files:**
- Create: `src/agentic_os/mac_apps.py`
- Test: `tests/test_mac_apps.py` (new)

**Interfaces:**
- Consumes: `applescript_string(value: str) -> str` from Task 1 (`from .applescript import applescript_string`).
- Produces: `open_app(app_name: str) -> str` — the only public entry point. Task 3's `actions.py` calls this directly.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_mac_apps.py`:

```python
from agentic_os import mac_apps


class _FakeResult:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _fake_run_factory(app_paths, osascript_calls):
    def _fake_run(command, **kwargs):
        if command[0] == "mdfind":
            return _FakeResult(returncode=0, stdout="\n".join(app_paths))
        if command[0] == "osascript":
            osascript_calls.append(command)
            return _FakeResult(returncode=0, stdout="", stderr="")
        raise AssertionError(f"unexpected command: {command}")

    return _fake_run


def test_open_app_exact_match_activates_and_reports_success(monkeypatch):
    calls = []
    monkeypatch.setattr(
        mac_apps.subprocess,
        "run",
        _fake_run_factory(["/Applications/Arc.app", "/Applications/iTerm.app"], calls),
    )
    result = mac_apps.open_app("Arc")
    assert result == "opened Arc."
    assert calls == [["osascript", "-e", 'tell application "Arc" to activate']]


def test_open_app_matches_case_insensitively(monkeypatch):
    calls = []
    monkeypatch.setattr(
        mac_apps.subprocess,
        "run",
        _fake_run_factory(["/Applications/Arc.app", "/Applications/iTerm.app"], calls),
    )
    result = mac_apps.open_app("arc")
    assert result == "opened Arc."
    assert calls == [["osascript", "-e", 'tell application "Arc" to activate']]


def test_open_app_fuzzy_partial_name_matches_full_app_name(monkeypatch):
    calls = []
    monkeypatch.setattr(
        mac_apps.subprocess,
        "run",
        _fake_run_factory(["/Applications/System Settings.app", "/Applications/iTerm.app"], calls),
    )
    result = mac_apps.open_app("settings")
    assert result == "opened System Settings."
    assert calls == [["osascript", "-e", 'tell application "System Settings" to activate']]


def test_open_app_no_match_returns_not_found_without_calling_osascript(monkeypatch):
    calls = []
    monkeypatch.setattr(
        mac_apps.subprocess,
        "run",
        _fake_run_factory(["/Applications/Arc.app"], calls),
    )
    result = mac_apps.open_app("some totally unrelated app name")
    assert result == "No installed application matching 'some totally unrelated app name'."
    assert calls == []


def test_open_app_mdfind_empty_returns_graceful_message(monkeypatch):
    def _fake_run(command, **kwargs):
        assert command[0] == "mdfind"
        return _FakeResult(returncode=0, stdout="")

    monkeypatch.setattr(mac_apps.subprocess, "run", _fake_run)
    result = mac_apps.open_app("Arc")
    assert result == "Could not index installed applications (Spotlight unavailable)."


def test_open_app_mdfind_nonzero_returncode_returns_graceful_message(monkeypatch):
    def _fake_run(command, **kwargs):
        assert command[0] == "mdfind"
        return _FakeResult(returncode=1, stdout="", stderr="boom")

    monkeypatch.setattr(mac_apps.subprocess, "run", _fake_run)
    result = mac_apps.open_app("Arc")
    assert result == "Could not index installed applications (Spotlight unavailable)."


def test_open_app_escapes_quote_in_matched_name(monkeypatch):
    calls = []
    weird_name = 'Weird"App'
    monkeypatch.setattr(
        mac_apps.subprocess,
        "run",
        _fake_run_factory([f"/Applications/{weird_name}.app"], calls),
    )
    result = mac_apps.open_app(weird_name)
    assert result == f"opened {weird_name}."
    assert calls == [["osascript", "-e", 'tell application "Weird\\"App" to activate']]


def test_open_app_escapes_backslash_in_matched_name(monkeypatch):
    calls = []
    weird_name = "Weird\\App"
    monkeypatch.setattr(
        mac_apps.subprocess,
        "run",
        _fake_run_factory([f"/Applications/{weird_name}.app"], calls),
    )
    result = mac_apps.open_app(weird_name)
    assert result == f"opened {weird_name}."
    assert calls == [["osascript", "-e", 'tell application "Weird\\\\App" to activate']]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ~/agentic-os && uv run pytest tests/test_mac_apps.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'agentic_os.mac_apps'`.

- [ ] **Step 3: Create `src/agentic_os/mac_apps.py`**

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
    lowered_to_original = {name.lower(): name for name in app_names}
    matches = get_close_matches(
        query.lower(), list(lowered_to_original), n=1, cutoff=_MATCH_CUTOFF
    )
    return lowered_to_original[matches[0]] if matches else None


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

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ~/agentic-os && uv run pytest tests/test_mac_apps.py -v`
Expected: PASS (8/8).

- [ ] **Step 5: Run the full test suite**

Run: `cd ~/agentic-os && uv run pytest -q`
Expected: full suite PASSES, no regressions.

- [ ] **Step 6: Commit**

```bash
cd ~/agentic-os
git add src/agentic_os/mac_apps.py tests/test_mac_apps.py
git commit -m "feat: add mac_apps.open_app — Spotlight index + fuzzy match + activate

Ported from ~/Kai 2.0's open_mac_app, with two deliberate changes:
stdlib difflib instead of the rapidfuzz dependency, and the shared
safe applescript_string instead of that repo's quote-only escaping.
Case-insensitive matching (lowercased both sides) since the original
spec draft's case-sensitive match would fail on ordinary usage."
```

---

### Task 3: Wire `open_app` into the chat action system

**Files:**
- Modify: `src/agentic_os/actions.py` (add handler + registry entry)
- Modify: `src/agentic_os/chat.py` (add one line to the action grammar)
- Test: `tests/test_actions.py` (add wiring tests)

**Interfaces:**
- Consumes: `mac_apps.open_app(app_name: str) -> str` from Task 2 (`from . import mac_apps`).
- Produces: the `"open_app"` entry in `ACTIONS`, dispatched the same way as every other action — nothing later in this plan depends on it (this is the last task).

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_actions.py` (the file already imports `ACTIONS`, `run_action`, and has the `env`/`_ctx` fixtures — no new imports needed beyond a local `from agentic_os import mac_apps` inside the test that needs it):

```python
def test_open_app_registered_as_immediate():
    assert ACTIONS["open_app"].execute == "immediate"
    assert ACTIONS["open_app"].propose is None


def test_open_app_action_calls_mac_apps_and_returns_result(env, monkeypatch):
    from agentic_os import mac_apps

    monkeypatch.setattr(mac_apps, "open_app", lambda name: f"opened {name}.")
    ctx = _ctx(env)
    result = run_action(ctx, {"action": "open_app", "name": "Arc"})
    assert result == "opened Arc."
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ~/agentic-os && uv run pytest tests/test_actions.py -v -k open_app`
Expected: FAIL — `test_open_app_registered_as_immediate` fails with `KeyError: 'open_app'` (not in `ACTIONS` yet); `test_open_app_action_calls_mac_apps_and_returns_result` fails the same way via `run_action` → `get_spec` raising `ValueError: unknown action: 'open_app'`.

- [ ] **Step 3: Add the handler and registry entry to `src/agentic_os/actions.py`**

Add this import near the top, alongside the other `from .` imports:

```python
from . import mac_apps
```

Add this handler function, after `_mute_loop` and before the `ACTIONS` dict:

```python
def _open_app(ctx: ActionContext, cmd: dict) -> str:
    return mac_apps.open_app(cmd["name"])
```

Add this entry to the `ACTIONS` dict, after `"mute_loop"`:

```python
    "open_app": ActionSpec("immediate", _open_app),
```

- [ ] **Step 4: Add the grammar line to `src/agentic_os/chat.py`**

In `_SYSTEM_TEMPLATE`, insert this line immediately after the existing `mute_loop` entry (which ends with `...enough to match exactly one.`) and before the `create_event` entry:

```
- {{"action": "open_app", "name": "..."}} — opens/activates a macOS application by \
name (e.g. "Arc", "iTerm", "Spotify", "Zulip", "Antigravity", "System Settings", \
"Calendar"). Fuzzy-matched against installed apps — use the name the user said, \
don't guess at exact bundle names.
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd ~/agentic-os && uv run pytest tests/test_actions.py -v -k open_app`
Expected: PASS (2/2).

- [ ] **Step 6: Run the full test suite**

Run: `cd ~/agentic-os && uv run pytest -q`
Expected: full suite PASSES, no regressions.

- [ ] **Step 7: Manual smoke check against the real machine**

Run (from `~/agentic-os`):

```bash
uv run agentic chat "open arc"
```

This actually launches Arc — read the reply and confirm: (a) `-> opened Arc.` (or similar) appears as an executed action in the CLI output, (b) Arc's window actually comes to the foreground, (c) the reply text above the action line reads in Kai's voice (persona-driven), not flat/mechanical. Also try one deliberately-ambiguous name (e.g. `uv run agentic chat "open some app that does not exist"`) and confirm it reports "no match" gracefully rather than erroring.

- [ ] **Step 8: Commit**

```bash
cd ~/agentic-os
git add src/agentic_os/actions.py src/agentic_os/chat.py tests/test_actions.py
git commit -m "feat: wire open_app into the chat action system

Same registration pattern as every other action — immediate execution,
no confirm step, since opening an app isn't destructive."
```

---

## Self-Review Notes

- **Spec coverage:** every component in the design doc has a task — shared escaper (Task 1), `mac_apps.py` (Task 2), wiring (Task 3). Out-of-scope items (project-aware launch, per-app interaction verbs, workflow registry, voice) have no task, confirmed absent by design.
- **Placeholder scan:** no TBD/TODO; all code blocks are complete and runnable.
- **Type consistency:** `open_app(app_name: str) -> str` (Task 2) matches its only call site, `_open_app(ctx, cmd) -> str` calling `mac_apps.open_app(cmd["name"])` (Task 3), exactly. `applescript_string(value: str) -> str` (Task 1) matches its two call sites in `digest.py` (Task 1 itself) and `mac_apps.py` (Task 2).
- Tasks are strictly ordered (2 needs 1's import, 3 needs 2's function) — execute in order, unlike the previous plan's independent tasks.
