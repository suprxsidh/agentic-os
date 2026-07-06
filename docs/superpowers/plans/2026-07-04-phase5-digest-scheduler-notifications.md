# Phase 5: Digest Scheduler + Notifications + launchd LaunchAgent Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Once a day, `agentd` shows a macOS notification summarizing overdue/due-today tasks, today's calendar, and project next-actions (same data as `agentic plate`), and `agentd` auto-starts at login via a launchd LaunchAgent instead of being run manually.

**Architecture:** A pure, fully-tested `digest.py` module owns "should I fire today", "what does the digest say", and "how do I pop a notification". A thin `ui/scheduler.py` NSObject wraps that in a 60-second NSTimer + background thread, following the exact off-main-thread pattern already used in `ui/panel.py`. A launchd `.plist` + install script handles auto-start.

**Tech Stack:** Python 3.12, PyObjC (`Foundation.NSTimer`), `subprocess` + `osascript` for notifications (no new dependency), launchd (macOS built-in), pytest.

## Global Constraints

- Idle RSS budget ≤200MB total for `agentd`. No Electron/Tauri, no local LLM, no vector DB. Justify any new dependency against RAM — this plan adds none.
- API keys/secrets live only in `.env`, loaded via `config.load_env()` — never inline in code, plists, or commands.
- Any code that does network I/O or a slow permission wait (EventKit) and runs inside the panel/app process must not block the main thread.
- `performSelectorOnMainThread_withObject_waitUntilDone_` must always be called with a bound method (`self.setOutput_`), never a string selector name — the string form silently never delivers on this PyObjC/macOS setup.
- Any `NSObject` subclass method that takes one or more arguments must end in a trailing underscore per argument (Objective-C selector-colon convention), e.g. `checkDigest_(self, timer)` — PyObjC raises `BadPrototypeError` at class-definition time otherwise.
- The digest scheduler must compare wall-clock date/time on each tick, never rely on elapsed `sleep()` time — macOS system sleep stalls timers/`sleep()`, so a sleep-elapsed counter would miss the digest entirely on some days.
- EventKit access denial must be distinguishable from "no events" — reuse the existing `CalendarAccessDenied` exception, don't reintroduce an ambiguous empty-list case.

---

### Task 1: `config.digest_time()` — read `DIGEST_TIME` from the environment

**Files:**
- Modify: `src/agentic_os/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `digest_time() -> datetime.time` — reads `DIGEST_TIME` env var (`"HH:MM"` 24h, default `"08:00"`), returns a `datetime.time`. Later tasks (`ui/scheduler.py`, Task 6) call this directly.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_config.py` (add `from datetime import time` to the existing imports at the top of the file):

```python
from datetime import time


def test_digest_time_default(monkeypatch):
    monkeypatch.delenv("DIGEST_TIME", raising=False)
    assert config.digest_time() == time(8, 0)


def test_digest_time_env_override(monkeypatch):
    monkeypatch.setenv("DIGEST_TIME", "07:30")
    assert config.digest_time() == time(7, 30)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_config.py -k digest_time -v`
Expected: FAIL with `AttributeError: module 'agentic_os.config' has no attribute 'digest_time'`

- [ ] **Step 3: Write minimal implementation**

In `src/agentic_os/config.py`, add `from datetime import time` to the imports at the top, and append at the end of the file:

```python
def digest_time() -> time:
    value = os.environ.get("DIGEST_TIME", "08:00")
    hour_str, _, minute_str = value.partition(":")
    return time(int(hour_str), int(minute_str))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_config.py -v`
Expected: all PASS (existing config tests + the 2 new ones)

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/config.py tests/test_config.py
git commit -m "feat: add config.digest_time() for the daily digest schedule"
```

---

### Task 2: `digest.py` — persist and load "last fired" date

**Files:**
- Create: `src/agentic_os/digest.py`
- Test: `tests/test_digest.py` (new file)

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces: `DIGEST_STATE_FILENAME: str`, `load_last_fired(state_dir: Path) -> date | None`, `save_last_fired(state_dir: Path, day: date) -> None`. Task 3 (`should_fire`) and Task 6 (scheduler) call these.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_digest.py`:

```python
from datetime import date

from agentic_os.digest import load_last_fired, save_last_fired


def test_load_last_fired_missing_file_returns_none(tmp_path):
    assert load_last_fired(tmp_path) is None


def test_save_then_load_round_trips(tmp_path):
    save_last_fired(tmp_path, date(2026, 7, 4))
    assert load_last_fired(tmp_path) == date(2026, 7, 4)


def test_load_last_fired_corrupt_file_returns_none(tmp_path):
    (tmp_path / "digest_state.json").write_text("not json")
    assert load_last_fired(tmp_path) is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_digest.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.digest'`

- [ ] **Step 3: Write minimal implementation**

Create `src/agentic_os/digest.py`:

```python
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

DIGEST_STATE_FILENAME = "digest_state.json"


def load_last_fired(state_dir: Path) -> date | None:
    path = state_dir / DIGEST_STATE_FILENAME
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
        return date.fromisoformat(data["last_fired"])
    except (json.JSONDecodeError, KeyError, ValueError):
        return None


def save_last_fired(state_dir: Path, day: date) -> None:
    path = state_dir / DIGEST_STATE_FILENAME
    path.write_text(json.dumps({"last_fired": day.isoformat()}))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_digest.py -v`
Expected: all 3 PASS

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/digest.py tests/test_digest.py
git commit -m "feat: add digest state persistence (last-fired date)"
```

---

### Task 3: `digest.should_fire` — wall-clock firing decision

**Files:**
- Modify: `src/agentic_os/digest.py`
- Test: `tests/test_digest.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `should_fire(now: datetime, digest_time: time, last_fired: date | None) -> bool`. Task 6 calls this with `datetime.now()`, `config.digest_time()`, and `load_last_fired(state_dir)`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_digest.py` (add `from datetime import datetime, time` alongside the existing `date` import):

```python
from datetime import datetime, time

from agentic_os.digest import should_fire


def test_should_fire_false_before_digest_time():
    now = datetime(2026, 7, 4, 7, 59)
    assert should_fire(now, time(8, 0), last_fired=None) is False


def test_should_fire_true_at_digest_time_when_not_yet_fired_today():
    now = datetime(2026, 7, 4, 8, 0)
    assert should_fire(now, time(8, 0), last_fired=None) is True


def test_should_fire_false_if_already_fired_today():
    now = datetime(2026, 7, 4, 9, 0)
    assert should_fire(now, time(8, 0), last_fired=date(2026, 7, 4)) is False


def test_should_fire_true_next_day_even_if_fired_before():
    now = datetime(2026, 7, 5, 8, 30)
    assert should_fire(now, time(8, 0), last_fired=date(2026, 7, 4)) is True


def test_should_fire_catches_up_after_overslept_wake():
    # Mac was asleep through 8am and only ticks again at 9am — must still fire once.
    now = datetime(2026, 7, 4, 9, 0)
    assert should_fire(now, time(8, 0), last_fired=date(2026, 7, 3)) is True
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_digest.py -k should_fire -v`
Expected: FAIL with `ImportError: cannot import name 'should_fire'`

- [ ] **Step 3: Write minimal implementation**

In `src/agentic_os/digest.py`, change the `datetime` import line to `from datetime import date, datetime, time` and append:

```python
def should_fire(now: datetime, digest_time: time, last_fired: date | None) -> bool:
    if last_fired is not None and last_fired >= now.date():
        return False
    return now.time() >= digest_time
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_digest.py -v`
Expected: all 8 PASS

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/digest.py tests/test_digest.py
git commit -m "feat: add digest.should_fire wall-clock scheduling check"
```

---

### Task 4: `digest.build_digest_text` — condensed notification body

**Files:**
- Modify: `src/agentic_os/digest.py`
- Test: `tests/test_digest.py`

**Interfaces:**
- Consumes: `build_plate` from `agentic_os.plate` (existing, `Plate` dataclass with `.overdue`, `.due_today`, `.events`, `.project_actions`).
- Produces: `build_digest_text(store: BrainStore, brain_root: Path, events: list[CalendarEvent], today: date) -> str`. Task 6 calls this.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_digest.py`:

```python
from agentic_os.brain import BrainStore
from agentic_os.calendar_types import CalendarEvent
from agentic_os.digest import build_digest_text
from agentic_os.task_model import Task

TODAY = date(2026, 7, 4)


def test_build_digest_text_summarizes_counts(tmp_path):
    store = BrainStore(tmp_path)
    store.add(Task(text="renew license", due=date(2026, 7, 1)), "personal")
    store.add(Task(text="standup notes", due=TODAY), "work")
    text = build_digest_text(store, tmp_path, events=[], today=TODAY)
    assert text.startswith("1 overdue, 1 due today, 0 events")


def test_build_digest_text_includes_task_highlights(tmp_path):
    store = BrainStore(tmp_path)
    store.add(Task(text="renew license", due=date(2026, 7, 1)), "personal")
    text = build_digest_text(store, tmp_path, events=[], today=TODAY)
    assert "renew license" in text


def test_build_digest_text_includes_event_highlights(tmp_path):
    store = BrainStore(tmp_path)
    event = CalendarEvent(
        title="Dentist",
        start=datetime(2026, 7, 4, 14, 0),
        end=datetime(2026, 7, 4, 15, 0),
        calendar_name="Personal",
    )
    text = build_digest_text(store, tmp_path, events=[event], today=TODAY)
    assert "14:00 Dentist" in text


def test_build_digest_text_no_highlights_is_just_summary(tmp_path):
    store = BrainStore(tmp_path)
    text = build_digest_text(store, tmp_path, events=[], today=TODAY)
    assert text == "0 overdue, 0 due today, 0 events"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_digest.py -k build_digest_text -v`
Expected: FAIL with `ImportError: cannot import name 'build_digest_text'`

- [ ] **Step 3: Write minimal implementation**

In `src/agentic_os/digest.py`, add these imports alongside the existing ones:

```python
from .brain import BrainStore
from .calendar_types import CalendarEvent
from .plate import build_plate
```

Append:

```python
def build_digest_text(
    store: BrainStore, brain_root: Path, events: list[CalendarEvent], today: date
) -> str:
    plate = build_plate(store, brain_root, events, today)
    summary = (
        f"{len(plate.overdue)} overdue, {len(plate.due_today)} due today, "
        f"{len(plate.events)} events"
    )
    highlights = (
        [task.text for _, _, task in plate.overdue[:3]]
        + [task.text for _, _, task in plate.due_today[:3]]
        + [f"{event.start:%H:%M} {event.title}" for event in plate.events[:3]]
    )
    if not highlights:
        return summary
    return summary + " — " + "; ".join(highlights)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_digest.py -v`
Expected: all 12 PASS

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/digest.py tests/test_digest.py
git commit -m "feat: add digest.build_digest_text condensed summary"
```

---

### Task 5: `digest.send_notification` — deliver via `osascript`

**Files:**
- Modify: `src/agentic_os/digest.py`
- Test: `tests/test_digest.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `send_notification(title: str, body: str) -> None`. Task 6 calls this.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_digest.py`:

```python
from agentic_os import digest


def test_send_notification_calls_osascript_with_escaped_strings(monkeypatch):
    calls = []
    monkeypatch.setattr(
        digest.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs))
    )
    digest.send_notification('Title "quoted"', "plain body")
    assert len(calls) == 1
    (command,), kwargs = calls[0]
    assert command == [
        "osascript",
        "-e",
        'display notification "plain body" with title "Title \\"quoted\\""',
    ]
    assert kwargs == {"check": True, "capture_output": True}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_digest.py -k send_notification -v`
Expected: FAIL with `AttributeError: module 'agentic_os.digest' has no attribute 'subprocess'` (module doesn't import subprocess yet)

- [ ] **Step 3: Write minimal implementation**

In `src/agentic_os/digest.py`, add `import subprocess` to the imports (alongside `json`). Append:

```python
def _applescript_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def send_notification(title: str, body: str) -> None:
    script = (
        f"display notification {_applescript_string(body)} "
        f"with title {_applescript_string(title)}"
    )
    subprocess.run(["osascript", "-e", script], check=True, capture_output=True)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_digest.py -v`
Expected: all 13 PASS

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/digest.py tests/test_digest.py
git commit -m "feat: add digest.send_notification via osascript"
```

---

### Task 6: `ui/scheduler.py` — wire the digest into `agentd`'s run loop

**Files:**
- Create: `src/agentic_os/ui/scheduler.py`
- Modify: `src/agentic_os/ui/app.py`

**Interfaces:**
- Consumes: `config.state_dir()`, `config.brain_root()`, `config.digest_time()` (Task 1); `digest.load_last_fired`, `digest.should_fire`, `digest.build_digest_text`, `digest.send_notification`, `digest.save_last_fired` (Tasks 2-5); `calendar_source.fetch_todays_events`, `calendar_source.CalendarAccessDenied` (existing); `brain.BrainStore` (existing).
- Produces: `DigestScheduler` (NSObject subclass) with `.start()`. `app.py`'s `AppDelegate` owns one instance.

No automated test here — this is PyObjC/AppKit glue code (`NSTimer`, background thread), the same category as `ui/panel.py` and `ui/app.py`, neither of which have pytest coverage in this codebase; they're verified by the manual smoke checklist instead (see Task 8).

- [ ] **Step 1: Create the scheduler**

Create `src/agentic_os/ui/scheduler.py`:

```python
# src/agentic_os/ui/scheduler.py
from __future__ import annotations

import threading
from datetime import datetime

from Foundation import NSObject, NSTimer

from .. import config, digest
from ..brain import BrainStore
from ..calendar_source import CalendarAccessDenied, fetch_todays_events

DIGEST_CHECK_INTERVAL_SECONDS = 60.0


class DigestScheduler(NSObject):
    def start(self) -> None:
        NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            DIGEST_CHECK_INTERVAL_SECONDS, self, "checkDigest:", None, True
        )

    def checkDigest_(self, timer) -> None:
        threading.Thread(target=self._maybe_send_digest, daemon=True).start()

    def _maybe_send_digest(self) -> None:
        now = datetime.now()
        state_dir = config.state_dir()
        last_fired = digest.load_last_fired(state_dir)

        if not digest.should_fire(now, config.digest_time(), last_fired):
            return

        today = now.date()
        try:
            try:
                events = fetch_todays_events(today)
            except CalendarAccessDenied:
                events = []
            store = BrainStore(config.brain_root())
            text = digest.build_digest_text(store, config.brain_root(), events, today)
            digest.send_notification("What's on your plate", text)
        except Exception as exc:  # any digest failure is logged, not fatal to agentd
            print(f"digest error: {exc}")
        finally:
            digest.save_last_fired(state_dir, today)
```

- [ ] **Step 2: Wire it into the app delegate**

In `src/agentic_os/ui/app.py`, add the import alongside the existing `.panel` import:

```python
from .scheduler import DigestScheduler
```

In `AppDelegate.applicationDidFinishLaunching_`, after the existing `self.hotkeys.register(...)` line, add:

```python
        self.scheduler = DigestScheduler.alloc().init()
        self.scheduler.start()
```

- [ ] **Step 3: Run the full test suite to confirm nothing broke**

Run: `pytest -q`
Expected: same pass count as before this task, no failures or import errors (this task adds no new pytest tests, but a broken import in `app.py`/`scheduler.py` would fail collection if anything imports them — confirm `pytest -q` still collects and passes cleanly)

- [ ] **Step 4: Commit**

```bash
git add src/agentic_os/ui/scheduler.py src/agentic_os/ui/app.py
git commit -m "feat: wire digest scheduler into agentd's run loop"
```

---

### Task 7: launchd LaunchAgent — auto-start `agentd` at login

**Files:**
- Create: `packaging/com.suprasidh.agentd.plist`
- Create: `scripts/install_launchagent.sh`

**Interfaces:** none (shell/plist only, no Python).

- [ ] **Step 1: Write the plist template**

Create `packaging/com.suprasidh.agentd.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.suprasidh.agentd</string>
    <key>ProgramArguments</key>
    <array>
        <string>__AGENTD_BIN__</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>__HOME__/Library/Logs/agentd.log</string>
    <key>StandardErrorPath</key>
    <string>__HOME__/Library/Logs/agentd.log</string>
</dict>
</plist>
```

`__AGENTD_BIN__` and `__HOME__` are placeholders substituted by the install script below — a plist can't reference shell variables or `~`, so it needs real absolute paths baked in at install time.

- [ ] **Step 2: Write the install script**

Create `scripts/install_launchagent.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AGENTD_BIN="$REPO_ROOT/.venv/bin/agentd"
PLIST_SRC="$REPO_ROOT/packaging/com.suprasidh.agentd.plist"
PLIST_DEST="$HOME/Library/LaunchAgents/com.suprasidh.agentd.plist"

if [ ! -x "$AGENTD_BIN" ]; then
    echo "error: $AGENTD_BIN not found — run 'uv sync --extra ui' first" >&2
    exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents"
sed -e "s#__AGENTD_BIN__#$AGENTD_BIN#" -e "s#__HOME__#$HOME#" "$PLIST_SRC" > "$PLIST_DEST"

launchctl unload "$PLIST_DEST" 2>/dev/null || true
launchctl load "$PLIST_DEST"

echo "installed and loaded: $PLIST_DEST"
echo "logs: $HOME/Library/Logs/agentd.log"
```

- [ ] **Step 3: Make it executable and verify the substitution**

Run:
```bash
chmod +x scripts/install_launchagent.sh
sed -e "s#__AGENTD_BIN__#$HOME/agentic-os/.venv/bin/agentd#" -e "s#__HOME__#$HOME#" packaging/com.suprasidh.agentd.plist
```
Expected: printed XML with both placeholders replaced by real absolute paths, no `__AGENTD_BIN__`/`__HOME__` left in the output.

- [ ] **Step 4: Commit**

```bash
git add packaging/com.suprasidh.agentd.plist scripts/install_launchagent.sh
git commit -m "feat: add launchd LaunchAgent for auto-starting agentd at login"
```

---

### Task 8: docs, `.env.example`, and the manual smoke test

**Files:**
- Modify: `.env.example`
- Modify: `BUILD_PLAN.md`
- Modify: `docs/RAM_GATE.md`

**Interfaces:** none.

- [x] **Step 1: Add `DIGEST_TIME` to the example env file**

In `.env.example`, append:

```
# Daily digest notification time, 24h HH:MM. Defaults to 08:00 if unset.
DIGEST_TIME=08:00
```

- [x] **Step 2: Run the real manual smoke test (you, not an automated step)** — items 1-4, 6 done and passed on 2026-07-06; item 5 (calendar-access-denied) attempted same day but inconclusive (stdout buffering swallowed the confirming log line) and deferred by user — see `docs/RAM_GATE.md` Phase 5 section.

This step has to be done by hand on your Mac — it can't be scripted:

1. In `~/agentic-os/.env`, set `DIGEST_TIME` to 2 minutes from now (24h `HH:MM`).
2. `uv run --extra ui agentd`
3. Wait up to 2 minutes. Confirm a macOS notification banner appears with the digest text (counts + highlights matching what `agentic plate` shows).
4. Confirm it does **not** fire again on a second tick (check `~/.config/agentic-os/digest_state.json` — `last_fired` should be today's date).
5. Revoke Calendar access for this app in System Settings → Privacy & Security → Calendars (or test on a day with no prior grant), restart `agentd`, and confirm the notification still fires but omits calendar events rather than crashing `agentd`.
6. Note the idle RSS (Activity Monitor or `ps -o rss= -p <pid>`) before and after the digest fires.

- [ ] **Step 3: Run the launchd smoke test (you, not an automated step)** — deferred by user; intended to run right before actually relying on the LaunchAgent day-to-day, not as a phase-close gate.

1. `./scripts/install_launchagent.sh`
2. Confirm the menu-bar icon (⊙) appears without manually running `agentd`.
3. `kill -9 <agentd pid>` — confirm launchd respawns it within a few seconds (`KeepAlive`).
4. Log out and back in (or restart) — confirm it starts automatically (`RunAtLoad`).

- [x] **Step 4: Record the results and close out the phase**

In `docs/RAM_GATE.md`, add a "Phase 5 digest + launchd smoke test" section following the same format as the Phase 3/Phase 4 sections already in that file — record what you actually observed in Steps 2-3 above (pass/fail per item, real RSS numbers, any bugs found and fixed).

In `BUILD_PLAN.md`, change the Phase 5 line from `⬜` to `✅` with a one-line summary, matching how Phase 4's line reads after it was closed out.

- [ ] **Step 5: Commit**

```bash
git add .env.example BUILD_PLAN.md docs/RAM_GATE.md
git commit -m "docs: close out Phase 5 (digest scheduler + notifications + launchd)"
```
