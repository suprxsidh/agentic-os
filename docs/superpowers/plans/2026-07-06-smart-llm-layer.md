# Smart LLM Layer + NL Calendar Write (B1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Panel chat becomes a conversation (history while panel is open) that can create calendar events immediately and move/rename/cancel them behind a confirm step, with finished conversations distilled into `~/brain/memories/chat_log.md`.

**Architecture:** The proven fenced-`actions` JSON pattern is extended, not replaced. A new action registry (`actions.py`) replaces `chat.py`'s if/elif dispatch; each action carries an `immediate`/`confirm` policy. A new EventKit write layer (`calendar_write.py`) mirrors `calendar_source.py`. Confirm-policy actions come back from `handle_chat_message` as `PendingAction`s that the panel renders as a proposal strip; confirm re-runs event matching at execute time (no EKEvent held across turns). A new `distill.py` makes one cheap-tier call on panel close, best-effort.

**Tech Stack:** Python 3.12, PyObjC (EventKit/AppKit/WebKit), pytest. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-07-06-smart-llm-layer-design.md`

**One deliberate refinement over the spec's literal signatures:** the spec sketches `update_event(match, ...)` taking a `MatchResult`. Because confirm happens a turn (or minutes) later, holding EKEvent references across turns risks staleness. Instead `update_event`/`delete_event` take the *search parameters* (title, date, optional start time) and re-run matching inside one EventKit session at execute time. `find_event` still exists and is used at proposal time to validate the match and build the human description — so ambiguity errors still surface in `actions_taken` during the chat turn, exactly as the spec requires.

## Global Constraints

- ≤200MB idle RSS; no new dependencies of any kind.
- Provider-agnostic: everything works over plain text completion (`chain.complete(tier, system, messages)`) on Anthropic/Gemini/OpenAI-compat identically. No native tool-use APIs.
- Capture and board stay zero-LLM and fully offline. Distillation makes an LLM call ONLY when a conversation (≥1 user + ≥1 assistant message) happened.
- Conversation runs on `"smart"` tier; distillation on `"cheap"` tier.
- EventKit imports in `calendar_write.py` must be inside functions, never at module top — `actions.py`/`chat.py` must stay importable without the `ui` extra.
- Panel: network I/O and EventKit waits off the main thread; marshal back with `self.performSelectorOnMainThread_withObject_waitUntilDone_(self.boundMethod_, arg, False)` — bound method reference, NEVER a string selector name (string selectors silently never deliver).
- PyObjC `NSObject` subclass methods need one trailing underscore per argument.
- `CalendarWriteDenied` (denied/timed-out full access) must never be conflated with success or with read denial.
- Event matching never guesses: zero or >1 candidates is an error surfaced to chat.
- Keys/config in `.env` only (`DEFAULT_CALENDAR` lives there); never inline.
- Run tests with `.venv/bin/python -m pytest -q` from the repo root. Baseline before this plan: 111 passed (plus board-ui additions); all existing tests must stay green after every task.
- Commit after every task with a conventional-commits message.

---

### Task 1: Action registry (`actions.py`) + `chat.py` delegation

Move the three existing chat actions out of `chat.py`'s if/elif into a registry. Behavior is unchanged — every existing test in `tests/test_chat.py` must still pass untouched.

**Files:**
- Create: `src/agentic_os/actions.py`
- Create: `tests/test_actions.py`
- Modify: `src/agentic_os/chat.py` (delete `_execute_command` and `_save_fact`, dispatch through the registry)

**Interfaces:**
- Consumes: `BrainStore` (`.complete(category, index)`), `submit_capture(text, today=...)` from `capture.py`.
- Produces (later tasks rely on these exact names):
  - `ActionContext(store: BrainStore, brain_root: Path, today: date)` — dataclass.
  - `ActionSpec(execute: Literal["immediate","confirm"], handler: Callable[[ActionContext, dict], str], propose: Callable[[ActionContext, dict], str] | None = None)` — frozen dataclass.
  - `ACTIONS: dict[str, ActionSpec]` module-level registry.
  - `get_spec(cmd: dict) -> ActionSpec` — raises `ValueError(f"unknown action: {name!r}")` (and `KeyError` if `"action"` key missing, same as today).
  - `run_action(ctx: ActionContext, cmd: dict) -> str`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_actions.py`:

```python
import subprocess
from datetime import date
from pathlib import Path

import pytest

from agentic_os.actions import ACTIONS, ActionContext, get_spec, run_action
from agentic_os.brain import BrainStore

TODAY = date(2026, 7, 6)


@pytest.fixture
def env(monkeypatch, tmp_path):
    brain = tmp_path / "brain"
    brain.mkdir()
    subprocess.run(["git", "init", "-q", str(brain)], check=True)
    subprocess.run(["git", "-C", str(brain), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(brain), "config", "user.name", "t"], check=True)
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    (tmp_path / "state").mkdir()
    return brain


def _ctx(brain: Path) -> ActionContext:
    return ActionContext(store=BrainStore(brain), brain_root=brain, today=TODAY)


def test_registry_has_existing_actions_as_immediate():
    for name in ("add_task", "complete_task", "save_fact"):
        assert ACTIONS[name].execute == "immediate"
        assert ACTIONS[name].propose is None


def test_get_spec_unknown_action_raises_value_error():
    with pytest.raises(ValueError, match="unknown action"):
        get_spec({"action": "reticulate_splines"})


def test_get_spec_missing_action_key_raises_key_error():
    with pytest.raises(KeyError):
        get_spec({"text": "no action key"})


def test_run_action_add_task_creates_task(env):
    result = run_action(_ctx(env), {"action": "add_task", "text": "buy milk #personal"})
    assert "buy milk" in result
    assert "buy milk" in (env / "tasks" / "personal.md").read_text()


def test_run_action_complete_task(env):
    (env / "tasks").mkdir(exist_ok=True)
    (env / "tasks" / "personal.md").write_text("- [ ] pay rent\n")
    result = run_action(_ctx(env), {"action": "complete_task", "category": "personal", "index": 1})
    assert result == "completed: pay rent"


def test_run_action_save_fact_appends_to_memories(env):
    result = run_action(_ctx(env), {"action": "save_fact", "content": "gym is closed Sundays"})
    assert result == "saved fact: gym is closed Sundays"
    assert "- gym is closed Sundays" in (env / "memories" / "chat_facts.md").read_text()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_actions.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'agentic_os.actions'`

- [ ] **Step 3: Create `src/agentic_os/actions.py`**

```python
# src/agentic_os/actions.py
"""Action registry: every chat-triggerable command is one ActionSpec entry.

Adding a future action (Kai's play_music, B2 scheduling proposals) means
writing a handler and registering it here — chat.py never changes.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Literal

from .brain import BrainStore
from .capture import submit_capture


@dataclass
class ActionContext:
    store: BrainStore
    brain_root: Path
    today: date


@dataclass(frozen=True)
class ActionSpec:
    execute: Literal["immediate", "confirm"]
    handler: Callable[[ActionContext, dict], str]
    # confirm-policy only: validate the command (raising ValueError on bad
    # matches) and return the human description shown on the proposal strip.
    propose: Callable[[ActionContext, dict], str] | None = None


def _add_task(ctx: ActionContext, cmd: dict) -> str:
    # submit_capture() writes via BrainStore(config.brain_root()) — the global
    # brain root, not ctx.store. Callers must keep AGENTIC_BRAIN pointed at the
    # same root as ctx.brain_root (same pre-existing property as cli.py's `add`).
    return submit_capture(cmd["text"], today=ctx.today)


def _complete_task(ctx: ActionContext, cmd: dict) -> str:
    task = ctx.store.complete(cmd["category"], cmd["index"])
    return f"completed: {task.text}"


def _save_fact(ctx: ActionContext, cmd: dict) -> str:
    memories_dir = ctx.brain_root / "memories"
    memories_dir.mkdir(parents=True, exist_ok=True)
    path = memories_dir / "chat_facts.md"
    existing = path.read_text() if path.exists() else "# Chat-learned facts\n\n"
    if not existing.endswith("\n"):
        existing += "\n"
    path.write_text(existing + f"- {cmd['content']}\n")
    return f"saved fact: {cmd['content']}"


ACTIONS: dict[str, ActionSpec] = {
    "add_task": ActionSpec("immediate", _add_task),
    "complete_task": ActionSpec("immediate", _complete_task),
    "save_fact": ActionSpec("immediate", _save_fact),
}


def get_spec(cmd: dict) -> ActionSpec:
    action = cmd["action"]
    spec = ACTIONS.get(action)
    if spec is None:
        raise ValueError(f"unknown action: {action!r}")
    return spec


def run_action(ctx: ActionContext, cmd: dict) -> str:
    return get_spec(cmd).handler(ctx, cmd)
```

- [ ] **Step 4: Rework `chat.py` to dispatch through the registry**

In `src/agentic_os/chat.py`:
- Replace the import block's `from .capture import submit_capture` with `from .actions import ActionContext, run_action` (keep all other imports).
- In `handle_chat_message`, replace the line `actions_taken.append(_execute_command(store, brain_root, today, cmd))` with:

```python
    ctx = ActionContext(store=store, brain_root=brain_root, today=today)
    ...
            actions_taken.append(run_action(ctx, cmd))
```

(build `ctx` once, before the `try:` block that parses the JSON).
- Delete `_execute_command` and `_save_fact` entirely (they now live in `actions.py`).

- [ ] **Step 5: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all tests pass, including every existing test in `tests/test_chat.py` unmodified.

- [ ] **Step 6: Commit**

```bash
git add src/agentic_os/actions.py src/agentic_os/chat.py tests/test_actions.py
git commit -m "feat: action registry replaces chat.py if/elif dispatch (B1 task 1)"
```

---

### Task 2: EventKit write layer (`calendar_write.py`)

Mirror of `calendar_source.py`. Pure matching logic is a plain function tested in pytest; EventKit I/O is thin and covered by the manual smoke checklist (Task 7). **All EventKit imports go inside functions** so this module imports cleanly without the `ui` extra and no test ever creates an `EKEventStore` (which would trigger a TCC prompt).

**Files:**
- Create: `src/agentic_os/calendar_write.py`
- Create: `tests/test_calendar_write.py`

**Interfaces:**
- Consumes: `DEFAULT_CALENDAR` from `os.environ` (loaded from `.env` by callers via `config.load_env()`).
- Produces (Task 3 relies on these exact names):
  - `CalendarWriteDenied(Exception)`
  - Candidate tuple shape: `(title: str, start: datetime, label: str, payload: object)` — `payload` is the EKEvent in prod, anything (e.g. `None`) in tests.
  - `select_matches(candidates, title, start_time=None) -> list` — pure.
  - `MatchResult(candidates: list)` with `.status` property (`"one" | "none" | "ambiguous"`) and `.require_one() -> str` (returns the single match's label, raises `ValueError` otherwise).
  - `create_event(title: str, start: datetime, end: datetime, calendar_name: str | None = None) -> str`
  - `find_event(title: str, on_date: date, start_time: time | None = None) -> MatchResult`
  - `update_event(title: str, on_date: date, *, start_time: time | None = None, new_title: str | None = None, new_start: datetime | None = None, new_end: datetime | None = None) -> str`
  - `delete_event(title: str, on_date: date, start_time: time | None = None) -> str`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_calendar_write.py`:

```python
from datetime import datetime, time

import pytest

from agentic_os.calendar_write import MatchResult, select_matches


def _cand(title, start_str):
    start = datetime.strptime(start_str, "%Y-%m-%d %H:%M")
    label = f"'{title}' {start:%Y-%m-%d %H:%M}"
    return (title, start, label, None)


CANDIDATES = [
    _cand("Team standup", "2026-07-07 09:30"),
    _cand("Standup retro", "2026-07-07 14:00"),
    _cand("Dentist", "2026-07-07 15:00"),
]


def test_select_matches_case_insensitive_containment():
    hits = select_matches(CANDIDATES, "dentist")
    assert [h[0] for h in hits] == ["Dentist"]


def test_select_matches_multiple_hits_sorted_by_start():
    hits = select_matches(CANDIDATES, "STANDUP")
    assert [h[0] for h in hits] == ["Team standup", "Standup retro"]


def test_select_matches_start_time_narrows():
    hits = select_matches(CANDIDATES, "standup", start_time=time(14, 0))
    assert [h[0] for h in hits] == ["Standup retro"]


def test_select_matches_no_hits():
    assert select_matches(CANDIDATES, "yoga") == []


def test_match_result_statuses():
    assert MatchResult(select_matches(CANDIDATES, "dentist")).status == "one"
    assert MatchResult(select_matches(CANDIDATES, "yoga")).status == "none"
    assert MatchResult(select_matches(CANDIDATES, "standup")).status == "ambiguous"


def test_require_one_returns_label():
    label = MatchResult(select_matches(CANDIDATES, "dentist")).require_one()
    assert label == "'Dentist' 2026-07-07 15:00"


def test_require_one_none_raises():
    with pytest.raises(ValueError, match="no matching event"):
        MatchResult(select_matches(CANDIDATES, "yoga")).require_one()


def test_require_one_ambiguous_raises_with_candidate_labels():
    with pytest.raises(ValueError, match="2 events match"):
        MatchResult(select_matches(CANDIDATES, "standup")).require_one()


def test_module_import_does_not_touch_eventkit():
    # EventKit imports must be lazy — importing calendar_write on a machine
    # without pyobjc (or in CI) must work, and importing must never create an
    # EKEventStore (TCC prompt).
    import sys

    import agentic_os.calendar_write  # noqa: F401

    assert "agentic_os.calendar_write" in sys.modules
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_calendar_write.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'agentic_os.calendar_write'`

- [ ] **Step 3: Create `src/agentic_os/calendar_write.py`**

```python
# src/agentic_os/calendar_write.py
"""EventKit write layer — mirror of calendar_source.py's shape.

Uses the modern requestFullAccessToEventsWithCompletion_ API (macOS 14+).
Matching never guesses: zero or multiple candidates raise ValueError and the
caller surfaces it. All EventKit imports are inside functions so this module
imports without the `ui` extra and never triggers a TCC prompt at import time.
All datetimes are naive local, consistent with calendar_source.py.
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

_ACCESS_TIMEOUT = 30.0


class CalendarWriteDenied(Exception):
    """Raised when full calendar access was denied or not determined in time."""


# --- pure matching (pytest-covered) --------------------------------------

# candidate tuple: (title, start datetime, human label, payload)
# payload is the EKEvent in production, anything in tests.


def select_matches(
    candidates: list[tuple], title: str, start_time: time | None = None
) -> list[tuple]:
    """Case-insensitive title containment, optionally narrowed by start time."""
    needle = title.strip().lower()
    hits = [c for c in candidates if needle in c[0].lower()]
    if start_time is not None:
        hits = [c for c in hits if c[1].time() == start_time]
    return sorted(hits, key=lambda c: c[1])


@dataclass
class MatchResult:
    candidates: list[tuple]

    @property
    def status(self) -> str:
        if len(self.candidates) == 1:
            return "one"
        return "none" if not self.candidates else "ambiguous"

    def require_one(self) -> str:
        """Label of the single match; raises ValueError otherwise — never guess."""
        if self.status == "one":
            return self.candidates[0][2]
        if self.status == "none":
            raise ValueError("no matching event")
        labels = ", ".join(c[2] for c in self.candidates)
        raise ValueError(f"{len(self.candidates)} events match — which one? {labels}")


# --- EventKit boundary (manual-smoke-covered) -----------------------------


def _request_full_access(store, timeout: float) -> bool:
    result = {"granted": False}
    done = threading.Event()

    def handler(granted, error):
        result["granted"] = bool(granted)
        done.set()

    store.requestFullAccessToEventsWithCompletion_(handler)
    done.wait(timeout=timeout)
    return result["granted"]


def _writable_store(timeout: float = _ACCESS_TIMEOUT):
    from EventKit import EKEventStore

    store = EKEventStore.alloc().init()
    if not _request_full_access(store, timeout):
        raise CalendarWriteDenied()
    return store


def _resolve_calendar(store, calendar_name: str | None):
    from EventKit import EKEntityTypeEvent

    name = calendar_name or os.environ.get("DEFAULT_CALENDAR")
    if not name:
        return store.defaultCalendarForNewEvents()
    for cal in store.calendarsForEntityType_(EKEntityTypeEvent):
        if cal.title().lower() == name.strip().lower():
            return cal
    raise ValueError(f"no calendar named {name!r}")


def _ns_date(dt: datetime):
    from Foundation import NSDate

    return NSDate.dateWithTimeIntervalSince1970_(dt.timestamp())


def _candidates_on(store, on_date: date) -> list[tuple]:
    start = datetime.combine(on_date, datetime.min.time())
    end = start + timedelta(days=1)
    predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
        _ns_date(start), _ns_date(end), None
    )
    out = []
    for e in store.eventsMatchingPredicate_(predicate):
        e_title = e.title() or "(untitled)"
        e_start = datetime.fromtimestamp(e.startDate().timeIntervalSince1970())
        label = f"'{e_title}' {e_start:%Y-%m-%d %H:%M} ({e.calendar().title()})"
        out.append((e_title, e_start, label, e))
    return out


def _save(store, event) -> None:
    from EventKit import EKSpanThisEvent

    ok, error = store.saveEvent_span_error_(event, EKSpanThisEvent, None)
    if not ok:
        raise ValueError(f"calendar save failed: {error}")


def create_event(
    title: str, start: datetime, end: datetime, calendar_name: str | None = None
) -> str:
    from EventKit import EKEvent

    store = _writable_store()
    cal = _resolve_calendar(store, calendar_name)
    event = EKEvent.eventWithEventStore_(store)
    event.setTitle_(title)
    event.setStartDate_(_ns_date(start))
    event.setEndDate_(_ns_date(end))
    event.setCalendar_(cal)
    _save(store, event)
    return f"created: {title} {start:%a %Y-%m-%d %H:%M}–{end:%H:%M} ({cal.title()})"


def find_event(title: str, on_date: date, start_time: time | None = None) -> MatchResult:
    store = _writable_store()
    return MatchResult(select_matches(_candidates_on(store, on_date), title, start_time))


def update_event(
    title: str,
    on_date: date,
    *,
    start_time: time | None = None,
    new_title: str | None = None,
    new_start: datetime | None = None,
    new_end: datetime | None = None,
) -> str:
    store = _writable_store()
    match = MatchResult(select_matches(_candidates_on(store, on_date), title, start_time))
    label = match.require_one()
    _, _, _, event = match.candidates[0]
    old_start = datetime.fromtimestamp(event.startDate().timeIntervalSince1970())
    old_end = datetime.fromtimestamp(event.endDate().timeIntervalSince1970())
    if new_title is not None:
        event.setTitle_(new_title)
    if new_start is not None:
        event.setStartDate_(_ns_date(new_start))
        if new_end is None:  # moving an event keeps its duration
            event.setEndDate_(_ns_date(new_start + (old_end - old_start)))
    if new_end is not None:
        event.setEndDate_(_ns_date(new_end))
    _save(store, event)
    changes = []
    if new_title is not None:
        changes.append(f"renamed to '{new_title}'")
    if new_start is not None:
        changes.append(f"moved to {new_start:%Y-%m-%d %H:%M}")
    if new_end is not None:
        changes.append(f"ends {new_end:%H:%M}")
    return f"updated {label}: " + ", ".join(changes)


def delete_event(title: str, on_date: date, start_time: time | None = None) -> str:
    from EventKit import EKSpanThisEvent

    store = _writable_store()
    match = MatchResult(select_matches(_candidates_on(store, on_date), title, start_time))
    label = match.require_one()
    _, _, _, event = match.candidates[0]
    ok, error = store.removeEvent_span_error_(event, EKSpanThisEvent, None)
    if not ok:
        raise ValueError(f"calendar delete failed: {error}")
    return f"deleted {label}"
```

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass (new calendar_write tests + everything existing).

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/calendar_write.py tests/test_calendar_write.py
git commit -m "feat: EventKit write layer with never-guess matching (B1 task 2)"
```

---

### Task 3: Calendar actions in the registry

Register `create_event` (immediate), `update_event` and `delete_event` (confirm) in `actions.py`, with datetime parsing and proposal descriptions. Handlers call through the `calendar_write` module namespace so tests monkeypatch `agentic_os.calendar_write.<fn>` — no EventKit is ever touched in tests.

**Files:**
- Modify: `src/agentic_os/actions.py`
- Modify: `tests/test_actions.py` (append tests)

**Interfaces:**
- Consumes: everything Task 2 produced.
- Produces: `ACTIONS` gains keys `create_event` (immediate), `update_event` / `delete_event` (confirm, with `propose`). Command dict shapes (these exact keys are what the system prompt in Task 4 documents):
  - `{"action": "create_event", "title": str, "start": "YYYY-MM-DD HH:MM", "end": "YYYY-MM-DD HH:MM" (optional → start+1h), "calendar": str (optional)}`
  - `{"action": "update_event", "title": str, "date": "YYYY-MM-DD", "start_time": "HH:MM" (optional), "new_title": str (optional), "new_start": "YYYY-MM-DD HH:MM" (optional), "new_end": "YYYY-MM-DD HH:MM" (optional)}`
  - `{"action": "delete_event", "title": str, "date": "YYYY-MM-DD", "start_time": "HH:MM" (optional)}`

- [ ] **Step 1: Append failing tests to `tests/test_actions.py`**

```python
from datetime import datetime, time as time_cls

from agentic_os import calendar_write
from agentic_os.actions import ActionSpec  # noqa: F401  (existing import block gains nothing)


def test_calendar_actions_registered_with_policies():
    assert ACTIONS["create_event"].execute == "immediate"
    assert ACTIONS["create_event"].propose is None
    for name in ("update_event", "delete_event"):
        assert ACTIONS[name].execute == "confirm"
        assert ACTIONS[name].propose is not None


def test_create_event_parses_and_calls_calendar_write(env, monkeypatch):
    calls = {}

    def fake_create(title, start, end, calendar_name=None):
        calls.update(title=title, start=start, end=end, calendar_name=calendar_name)
        return "created: Dentist"

    monkeypatch.setattr(calendar_write, "create_event", fake_create)
    result = run_action(_ctx(env), {
        "action": "create_event", "title": "Dentist",
        "start": "2026-07-09 15:00", "end": "2026-07-09 16:00", "calendar": "Personal",
    })
    assert result == "created: Dentist"
    assert calls["start"] == datetime(2026, 7, 9, 15, 0)
    assert calls["end"] == datetime(2026, 7, 9, 16, 0)
    assert calls["calendar_name"] == "Personal"


def test_create_event_missing_end_defaults_to_one_hour(env, monkeypatch):
    calls = {}

    def fake_create(title, start, end, calendar_name=None):
        calls.update(start=start, end=end)
        return "ok"

    monkeypatch.setattr(calendar_write, "create_event", fake_create)
    run_action(_ctx(env), {"action": "create_event", "title": "Call", "start": "2026-07-09 15:00"})
    assert calls["end"] == datetime(2026, 7, 9, 16, 0)


def test_create_event_bad_datetime_raises_value_error(env):
    with pytest.raises(ValueError):
        run_action(_ctx(env), {"action": "create_event", "title": "X", "start": "3pm thursday"})


def test_update_event_propose_validates_match_and_describes(env, monkeypatch):
    def fake_find(title, on_date, start_time=None):
        assert title == "standup"
        assert on_date == date(2026, 7, 7)
        assert start_time == time_cls(9, 30)
        return calendar_write.MatchResult(
            [("Team standup", datetime(2026, 7, 7, 9, 30), "'Team standup' 2026-07-07 09:30 (Work)", None)]
        )

    monkeypatch.setattr(calendar_write, "find_event", fake_find)
    cmd = {"action": "update_event", "title": "standup", "date": "2026-07-07",
           "start_time": "09:30", "new_start": "2026-07-07 14:00"}
    description = ACTIONS["update_event"].propose(_ctx(env), cmd)
    assert "'Team standup' 2026-07-07 09:30 (Work)" in description
    assert "2026-07-07 14:00" in description


def test_update_event_propose_ambiguous_raises(env, monkeypatch):
    two = calendar_write.MatchResult([
        ("Team standup", datetime(2026, 7, 7, 9, 30), "'Team standup' 2026-07-07 09:30", None),
        ("Standup retro", datetime(2026, 7, 7, 14, 0), "'Standup retro' 2026-07-07 14:00", None),
    ])
    monkeypatch.setattr(calendar_write, "find_event", lambda *a, **k: two)
    cmd = {"action": "update_event", "title": "standup", "date": "2026-07-07", "new_title": "x"}
    with pytest.raises(ValueError, match="2 events match"):
        ACTIONS["update_event"].propose(_ctx(env), cmd)


def test_update_event_handler_calls_calendar_write(env, monkeypatch):
    calls = {}

    def fake_update(title, on_date, *, start_time=None, new_title=None, new_start=None, new_end=None):
        calls.update(title=title, on_date=on_date, new_start=new_start)
        return "updated"

    monkeypatch.setattr(calendar_write, "update_event", fake_update)
    result = run_action(_ctx(env), {
        "action": "update_event", "title": "standup", "date": "2026-07-07",
        "new_start": "2026-07-07 14:00",
    })
    assert result == "updated"
    assert calls["on_date"] == date(2026, 7, 7)
    assert calls["new_start"] == datetime(2026, 7, 7, 14, 0)


def test_delete_event_propose_and_handler(env, monkeypatch):
    one = calendar_write.MatchResult(
        [("Dentist", datetime(2026, 7, 9, 15, 0), "'Dentist' 2026-07-09 15:00 (Personal)", None)]
    )
    monkeypatch.setattr(calendar_write, "find_event", lambda *a, **k: one)
    monkeypatch.setattr(calendar_write, "delete_event", lambda *a, **k: "deleted 'Dentist'")
    cmd = {"action": "delete_event", "title": "dentist", "date": "2026-07-09"}
    description = ACTIONS["delete_event"].propose(_ctx(env), cmd)
    assert description.startswith("Cancel ")
    assert run_action(_ctx(env), cmd) == "deleted 'Dentist'"
```

- [ ] **Step 2: Run tests to verify the new ones fail**

Run: `.venv/bin/python -m pytest tests/test_actions.py -q`
Expected: new tests FAIL with `KeyError: 'create_event'` etc.; Task-1 tests still pass.

- [ ] **Step 3: Implement in `src/agentic_os/actions.py`**

Add to the imports: `from datetime import date, datetime, time, timedelta` (replacing the existing `from datetime import date`) and `from . import calendar_write` (module import so monkeypatching works).

Append below `_save_fact`:

```python
def _parse_dt(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d %H:%M")


def _parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def _parse_time(value: str | None) -> time | None:
    return None if value is None else datetime.strptime(value, "%H:%M").time()


def _create_event(ctx: ActionContext, cmd: dict) -> str:
    start = _parse_dt(cmd["start"])
    end = _parse_dt(cmd["end"]) if cmd.get("end") else start + timedelta(hours=1)
    return calendar_write.create_event(cmd["title"], start, end, cmd.get("calendar"))


def _update_changes(cmd: dict) -> str:
    changes = []
    if cmd.get("new_title"):
        changes.append(f"rename to '{cmd['new_title']}'")
    if cmd.get("new_start"):
        changes.append(f"move to {cmd['new_start']}")
    if cmd.get("new_end"):
        changes.append(f"end at {cmd['new_end']}")
    if not changes:
        raise ValueError("update_event needs new_title, new_start, or new_end")
    return ", ".join(changes)


def _propose_update(ctx: ActionContext, cmd: dict) -> str:
    changes = _update_changes(cmd)  # validate before touching EventKit
    match = calendar_write.find_event(
        cmd["title"], _parse_date(cmd["date"]), _parse_time(cmd.get("start_time"))
    )
    return f"Update {match.require_one()}: {changes}"


def _update_event(ctx: ActionContext, cmd: dict) -> str:
    new_start = cmd.get("new_start")
    new_end = cmd.get("new_end")
    return calendar_write.update_event(
        cmd["title"],
        _parse_date(cmd["date"]),
        start_time=_parse_time(cmd.get("start_time")),
        new_title=cmd.get("new_title"),
        new_start=_parse_dt(new_start) if new_start else None,
        new_end=_parse_dt(new_end) if new_end else None,
    )


def _propose_delete(ctx: ActionContext, cmd: dict) -> str:
    match = calendar_write.find_event(
        cmd["title"], _parse_date(cmd["date"]), _parse_time(cmd.get("start_time"))
    )
    return f"Cancel {match.require_one()}"


def _delete_event(ctx: ActionContext, cmd: dict) -> str:
    return calendar_write.delete_event(
        cmd["title"], _parse_date(cmd["date"]), _parse_time(cmd.get("start_time"))
    )
```

And extend the registry:

```python
ACTIONS: dict[str, ActionSpec] = {
    "add_task": ActionSpec("immediate", _add_task),
    "complete_task": ActionSpec("immediate", _complete_task),
    "save_fact": ActionSpec("immediate", _save_fact),
    "create_event": ActionSpec("immediate", _create_event),
    "update_event": ActionSpec("confirm", _update_event, propose=_propose_update),
    "delete_event": ActionSpec("confirm", _delete_event, propose=_propose_delete),
}
```

(Note: `datetime.strptime` raises `ValueError` on malformed input — that satisfies the bad-datetime test with no extra code.)

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/actions.py tests/test_actions.py
git commit -m "feat: calendar create/update/delete actions with confirm policy (B1 task 3)"
```

---

### Task 4: Conversation history + pending proposals in `chat.py`

`handle_chat_message` gains an optional `history` parameter and returns pending proposals; `execute_pending` runs a confirmed proposal. The system prompt documents the calendar actions and the propose-don't-execute rule, and states today's date (the model needs it to resolve "tomorrow 3pm").

**Files:**
- Modify: `src/agentic_os/chat.py`
- Modify: `tests/test_chat.py` (append tests; existing tests unmodified)

**Interfaces:**
- Consumes: `ActionContext`, `get_spec`, `run_action` from Task 1/3; `CalendarWriteDenied` from Task 2; `ChatMessage` from providers.
- Produces (panel in Task 7 relies on these exact names):
  - `PendingAction(id: int, description: str, command: dict)` — dataclass in `chat.py`.
  - `ChatResult(reply: str, actions_taken: list[str], pending: list[PendingAction])` — `pending` defaults to `[]`.
  - `handle_chat_message(store, brain_root, chain, events, message, today, history: list[ChatMessage] | None = None) -> ChatResult`
  - `execute_pending(store: BrainStore, brain_root: Path, today: date, pending: PendingAction) -> str` — never raises; errors come back as `"error executing action: …"` / calendar-access strings.
  - `_ACCESS_MSG = "calendar write access needed — grant Full Calendar Access in System Settings → Privacy & Security"` (module constant, reused by tests).

- [ ] **Step 1: Append failing tests to `tests/test_chat.py`**

```python
from datetime import datetime

from agentic_os import calendar_write
from agentic_os.chat import PendingAction, execute_pending
from agentic_os.providers import ChatMessage


class _RecordingChain:
    def __init__(self, reply):
        self._reply = reply
        self.calls = []

    def complete(self, tier, system, messages):
        self.calls.append((tier, system, list(messages)))
        return self._reply


def test_history_is_threaded_into_provider_call(env):
    store = BrainStore(env)
    chain = _RecordingChain("sure")
    history = [
        ChatMessage(role="user", content="add dentist tomorrow"),
        ChatMessage(role="assistant", content="what time?"),
    ]
    handle_chat_message(store, env, chain, [], "3pm", TODAY, history=history)
    tier, system, messages = chain.calls[0]
    assert tier == "smart"
    assert [m.content for m in messages] == ["add dentist tomorrow", "what time?", "3pm"]
    assert messages[-1].role == "user"


def test_system_prompt_states_today(env):
    chain = _RecordingChain("hi")
    handle_chat_message(BrainStore(env), env, chain, [], "hello", TODAY)
    _, system, _ = chain.calls[0]
    assert "2026-07-04" in system


def test_no_history_still_works(env):
    chain = _RecordingChain("hi")
    result = handle_chat_message(BrainStore(env), env, chain, [], "hello", TODAY)
    assert result.reply == "hi"
    assert result.pending == []


def test_create_event_action_executes_immediately(env, monkeypatch):
    monkeypatch.setattr(calendar_write, "create_event", lambda *a, **k: "created: Dentist")
    reply = (
        'ok\n```actions\n[{"action": "create_event", "title": "Dentist", '
        '"start": "2026-07-09 15:00"}]\n```'
    )
    result = handle_chat_message(BrainStore(env), env, _RecordingChain(reply), [], "x", TODAY)
    assert result.actions_taken == ["created: Dentist"]
    assert result.pending == []


def test_update_event_action_becomes_pending_not_executed(env, monkeypatch):
    one = calendar_write.MatchResult(
        [("Standup", datetime(2026, 7, 7, 9, 30), "'Standup' 2026-07-07 09:30 (Work)", None)]
    )
    monkeypatch.setattr(calendar_write, "find_event", lambda *a, **k: one)
    executed = []
    monkeypatch.setattr(calendar_write, "update_event", lambda *a, **k: executed.append(1))
    reply = (
        'ok\n```actions\n[{"action": "update_event", "title": "standup", '
        '"date": "2026-07-07", "new_start": "2026-07-07 14:00"}]\n```'
    )
    result = handle_chat_message(BrainStore(env), env, _RecordingChain(reply), [], "x", TODAY)
    assert executed == []  # confirm policy: proposed, never executed inline
    assert len(result.pending) == 1
    assert result.pending[0].id == 1
    assert "'Standup' 2026-07-07 09:30 (Work)" in result.pending[0].description
    assert result.pending[0].command["action"] == "update_event"
    assert result.actions_taken == [f"proposed: {result.pending[0].description}"]


def test_ambiguous_match_surfaces_error_line(env, monkeypatch):
    two = calendar_write.MatchResult([
        ("A standup", datetime(2026, 7, 7, 9, 0), "'A standup' 09:00", None),
        ("B standup", datetime(2026, 7, 7, 10, 0), "'B standup' 10:00", None),
    ])
    monkeypatch.setattr(calendar_write, "find_event", lambda *a, **k: two)
    reply = (
        'ok\n```actions\n[{"action": "delete_event", "title": "standup", '
        '"date": "2026-07-07"}]\n```'
    )
    result = handle_chat_message(BrainStore(env), env, _RecordingChain(reply), [], "x", TODAY)
    assert result.pending == []
    assert len(result.actions_taken) == 1
    assert result.actions_taken[0].startswith("error executing action:")
    assert "2 events match" in result.actions_taken[0]


def test_calendar_write_denied_surfaces_friendly_line(env, monkeypatch):
    def raise_denied(*a, **k):
        raise calendar_write.CalendarWriteDenied()

    monkeypatch.setattr(calendar_write, "create_event", raise_denied)
    reply = (
        'ok\n```actions\n[{"action": "create_event", "title": "X", '
        '"start": "2026-07-09 15:00"}]\n```'
    )
    result = handle_chat_message(BrainStore(env), env, _RecordingChain(reply), [], "x", TODAY)
    assert result.actions_taken == [
        "calendar write access needed — grant Full Calendar Access in "
        "System Settings → Privacy & Security"
    ]


def test_one_bad_action_does_not_kill_the_rest(env, monkeypatch):
    monkeypatch.setattr(calendar_write, "create_event", lambda *a, **k: "created: Y")
    reply = (
        'ok\n```actions\n[{"action": "bogus"}, {"action": "create_event", '
        '"title": "Y", "start": "2026-07-09 15:00"}]\n```'
    )
    result = handle_chat_message(BrainStore(env), env, _RecordingChain(reply), [], "x", TODAY)
    assert result.actions_taken[0].startswith("error executing action:")
    assert result.actions_taken[1] == "created: Y"


def test_execute_pending_runs_the_command(env, monkeypatch):
    monkeypatch.setattr(calendar_write, "delete_event", lambda *a, **k: "deleted 'Dentist'")
    pending = PendingAction(
        id=1, description="Cancel 'Dentist'",
        command={"action": "delete_event", "title": "dentist", "date": "2026-07-09"},
    )
    assert execute_pending(BrainStore(env), env, TODAY, pending) == "deleted 'Dentist'"


def test_execute_pending_surfaces_errors_without_raising(env, monkeypatch):
    def raise_gone(*a, **k):
        raise ValueError("no matching event")

    monkeypatch.setattr(calendar_write, "delete_event", raise_gone)
    pending = PendingAction(
        id=1, description="Cancel 'Dentist'",
        command={"action": "delete_event", "title": "dentist", "date": "2026-07-09"},
    )
    result = execute_pending(BrainStore(env), env, TODAY, pending)
    assert result == "error executing action: no matching event"
```

- [ ] **Step 2: Run tests to verify the new ones fail**

Run: `.venv/bin/python -m pytest tests/test_chat.py -q`
Expected: new tests FAIL (`ImportError: cannot import name 'PendingAction'`); all pre-existing tests still pass.

- [ ] **Step 3: Rework `src/agentic_os/chat.py`**

Full new content (this replaces the file — existing behavior is preserved for old callers since `history` is optional):

```python
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .actions import ActionContext, get_spec, run_action
from .brain import BrainStore
from .calendar_types import CalendarEvent
from .calendar_write import CalendarWriteDenied
from .config import state_dir
from .context_pack import build_context_pack
from .gitops import maybe_commit
from .providers import ChatMessage
from .providers.chain import ProviderChain

_ACTIONS_RE = re.compile(r"```actions\s*\n(.*?)\n```", re.DOTALL)

_ACCESS_MSG = (
    "calendar write access needed — grant Full Calendar Access in "
    "System Settings → Privacy & Security"
)

_SYSTEM_TEMPLATE = """You are Suprasidh's personal assistant, chatting inside his always-on \
menu-bar app. Answer using the context below. Keep replies short. \
Today is {today} ({weekday}); all times are local.

If (and only if) the user wants to act, append a fenced block after your reply:
```actions
[{{"action": "add_task", "text": "task text !YYYY-MM-DD @client #tag"}}]
```
Supported commands:
- {{"action": "add_task", "text": "..."}} — text uses the same capture syntax as the CLI \
(!date, @client, #personal|#work|#freelance tags; no tag defaults to personal).
- {{"action": "complete_task", "category": "personal|work|freelance", "index": 1}} — index \
is the 1-based number shown for that category in the plate/list view.
- {{"action": "save_fact", "content": "the fact to remember"}}
- {{"action": "create_event", "title": "...", "start": "YYYY-MM-DD HH:MM", \
"end": "YYYY-MM-DD HH:MM", "calendar": "calendar name"}} — creates immediately; omit "end" \
for a 1-hour event; omit "calendar" unless the user names one.
- {{"action": "update_event", "title": "words from the existing title", \
"date": "YYYY-MM-DD", "start_time": "HH:MM", "new_title": "...", \
"new_start": "YYYY-MM-DD HH:MM", "new_end": "YYYY-MM-DD HH:MM"}} — moves/renames an \
existing event. Include only the new_* fields that change; include "start_time" only to \
disambiguate. This is PROPOSED to the user for confirmation, not executed.
- {{"action": "delete_event", "title": "...", "date": "YYYY-MM-DD", "start_time": "HH:MM"}} \
— cancels an existing event. Also proposed for confirmation, not executed.
Refer to existing events by titles from the context — never invent them. If the request \
is ambiguous, ask instead of acting. Omit the ```actions block entirely when no action \
is requested.

Context:
{context}
"""


@dataclass
class PendingAction:
    id: int
    description: str
    command: dict


@dataclass
class ChatResult:
    reply: str
    actions_taken: list[str] = field(default_factory=list)
    pending: list[PendingAction] = field(default_factory=list)


def handle_chat_message(
    store: BrainStore,
    brain_root: Path,
    chain: ProviderChain,
    events: list[CalendarEvent],
    message: str,
    today: date,
    history: list[ChatMessage] | None = None,
) -> ChatResult:
    context = build_context_pack(store, brain_root, events, today, message)
    system = _SYSTEM_TEMPLATE.format(
        context=context, today=today.isoformat(), weekday=today.strftime("%A")
    )
    messages = list(history or []) + [ChatMessage(role="user", content=message)]
    reply = chain.complete("smart", system, messages)

    match = _ACTIONS_RE.search(reply)
    if not match:
        return ChatResult(reply=reply.strip())

    visible_reply = (reply[: match.start()] + reply[match.end() :]).strip()
    ctx = ActionContext(store=store, brain_root=brain_root, today=today)
    actions_taken: list[str] = []
    pending: list[PendingAction] = []
    try:
        commands = json.loads(match.group(1))
        for cmd in commands:
            actions_taken.append(_dispatch(ctx, cmd, pending))
    except (KeyError, ValueError, TypeError, IndexError, json.JSONDecodeError) as exc:
        # malformed JSON / non-list payload — same catch-all as Phase 4
        actions_taken.append(f"error executing action: {exc}")

    if actions_taken:
        maybe_commit(
            brain_root, state_dir() / "last_commit", "agentd: chat actions",
            paths=("tasks", "memories"),
        )
    return ChatResult(reply=visible_reply, actions_taken=actions_taken, pending=pending)


def _dispatch(ctx: ActionContext, cmd: dict, pending: list[PendingAction]) -> str:
    """One command's outcome line. Errors are per-command: one bad action
    must not kill the rest of the batch."""
    try:
        spec = get_spec(cmd)
        if spec.execute == "confirm":
            description = spec.propose(ctx, cmd)
            pending.append(
                PendingAction(id=len(pending) + 1, description=description, command=cmd)
            )
            return f"proposed: {description}"
        return spec.handler(ctx, cmd)
    except CalendarWriteDenied:
        return _ACCESS_MSG
    except (KeyError, ValueError, TypeError, IndexError) as exc:
        return f"error executing action: {exc}"


def execute_pending(
    store: BrainStore, brain_root: Path, today: date, pending: PendingAction
) -> str:
    """Run a user-confirmed proposal. Never raises — matching is re-run at
    execute time, so the event may have changed since the proposal."""
    ctx = ActionContext(store=store, brain_root=brain_root, today=today)
    try:
        result = run_action(ctx, pending.command)
    except CalendarWriteDenied:
        return _ACCESS_MSG
    except (KeyError, ValueError, TypeError, IndexError) as exc:
        return f"error executing action: {exc}"
    maybe_commit(
        brain_root, state_dir() / "last_commit", "agentd: chat actions",
        paths=("tasks", "memories"),
    )
    return result
```

Note for the implementer: one pre-existing test asserts a single error line for a batch where the *first* action is bad — check `tests/test_chat.py` for how unknown-action batches were asserted before. With per-command error handling, a batch of two commands now yields two lines. If an existing test breaks because of this, that test's expectation may be updated ONLY for the multi-line case (the per-command isolation is deliberate, spec'd behavior) — do not weaken any other assertion.

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/chat.py tests/test_chat.py
git commit -m "feat: conversation history + pending confirm-policy proposals in chat (B1 task 4)"
```

---

### Task 5: Cross-session distillation (`distill.py`)

One cheap-tier call summarizing the finished conversation into `~/brain/memories/chat_log.md`. Best-effort: **every** failure is silent. No LLM call when no real exchange happened.

**Files:**
- Create: `src/agentic_os/distill.py`
- Create: `tests/test_distill.py`

**Interfaces:**
- Consumes: `ChatMessage`, a chain exposing `.complete(tier, system, messages) -> str`.
- Produces: `distill_conversation(chain, brain_root: Path, history: list[ChatMessage], today: date) -> None`.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_distill.py`:

```python
from datetime import date

from agentic_os.distill import distill_conversation
from agentic_os.providers import ChatMessage

TODAY = date(2026, 7, 6)

EXCHANGE = [
    ChatMessage(role="user", content="move standup to 2"),
    ChatMessage(role="assistant", content="proposed the move"),
]


class _FakeChain:
    def __init__(self, reply):
        self._reply = reply
        self.calls = []

    def complete(self, tier, system, messages):
        self.calls.append((tier, list(messages)))
        return self._reply


class _ExplodingChain:
    def complete(self, tier, system, messages):
        raise RuntimeError("provider down")


def test_distill_appends_under_day_header(tmp_path):
    chain = _FakeChain("- moved standup to 14:00")
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY)
    text = (tmp_path / "memories" / "chat_log.md").read_text()
    assert "## 2026-07-06" in text
    assert "- moved standup to 14:00" in text
    assert chain.calls[0][0] == "cheap"


def test_distill_reuses_existing_day_header(tmp_path):
    (tmp_path / "memories").mkdir(parents=True)
    (tmp_path / "memories" / "chat_log.md").write_text(
        "# Chat log\n\n## 2026-07-06\n- earlier convo\n"
    )
    distill_conversation(_FakeChain("- later convo"), tmp_path, EXCHANGE, TODAY)
    text = (tmp_path / "memories" / "chat_log.md").read_text()
    assert text.count("## 2026-07-06") == 1
    assert text.index("- earlier convo") < text.index("- later convo")


def test_no_llm_call_without_a_real_exchange(tmp_path):
    chain = _FakeChain("- should never appear")
    distill_conversation(chain, tmp_path, [], TODAY)
    distill_conversation(chain, tmp_path, [ChatMessage(role="user", content="hi")], TODAY)
    assert chain.calls == []
    assert not (tmp_path / "memories" / "chat_log.md").exists()


def test_every_failure_is_silent(tmp_path):
    distill_conversation(_ExplodingChain(), tmp_path, EXCHANGE, TODAY)  # must not raise
    assert not (tmp_path / "memories" / "chat_log.md").exists()


def test_empty_summary_writes_nothing(tmp_path):
    distill_conversation(_FakeChain("   \n"), tmp_path, EXCHANGE, TODAY)
    assert not (tmp_path / "memories" / "chat_log.md").exists()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_distill.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'agentic_os.distill'`

- [ ] **Step 3: Create `src/agentic_os/distill.py`**

```python
# src/agentic_os/distill.py
"""End-of-conversation distillation into the brain's chat log.

Best-effort by design: any failure (no provider, network, quota, disk) is
swallowed. Never called when no real exchange happened, so capture/board
stay zero-LLM. The context pack's existing brain grep covers retrieval —
there is no new read path."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from .providers import ChatMessage

_SYSTEM = (
    "Summarize this chat between Suprasidh and his assistant into 1-3 short "
    "bullet lines: decisions made, tasks/events touched, open threads. Output "
    "only the bullet lines, each starting with '- '."
)


def distill_conversation(
    chain, brain_root: Path, history: list[ChatMessage], today: date
) -> None:
    try:
        roles = {m.role for m in history}
        if not {"user", "assistant"} <= roles:
            return  # no real exchange — make no LLM call at all
        summary = chain.complete("cheap", _SYSTEM, list(history)).strip()
        if not summary:
            return
        path = brain_root / "memories" / "chat_log.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        existing = path.read_text() if path.exists() else "# Chat log\n"
        header = f"## {today.isoformat()}"
        if header not in existing:
            existing = existing.rstrip("\n") + f"\n\n{header}\n"
        path.write_text(existing.rstrip("\n") + "\n" + summary + "\n")
    except Exception:
        return  # best-effort: distillation must never surface an error
```

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/distill.py tests/test_distill.py
git commit -m "feat: cheap-tier conversation distillation into chat_log.md (B1 task 5)"
```

---

### Task 6: Proposal strip in the board renderer

`render_board` gains a `pending` parameter; each pending row renders a description + Confirm button whose JS posts `{action: "confirm_pending", id: N}` through the existing `board` message handler. The overlay's close button gets a class so the confirm buttons don't inherit its absolute positioning.

**Files:**
- Modify: `src/agentic_os/ui/board_render.py`
- Modify: `tests/test_board_render.py` (append tests)

**Interfaces:**
- Consumes: nothing new.
- Produces: `render_board(model, today, overlay: str | None = None, pending: list[tuple[int, str]] | None = None) -> str` — `pending` items are `(id, description)`. The overlay strip renders when `overlay is not None` **or** `pending` is non-empty.

- [ ] **Step 1: Append failing tests to `tests/test_board_render.py`**

(Reuse whatever minimal `BoardModel` fixture the existing tests build — look at the top of the file; there will be a helper or fixture producing an empty/simple model. Call it `model` below.)

```python
def test_pending_rows_render_with_confirm_buttons(model):
    html = render_board(model, TODAY, overlay="reply text",
                        pending=[(1, "Move 'standup' to 2026-07-07 14:00")])
    assert "Move &#x27;standup&#x27; to 2026-07-07 14:00" in html or \
           "Move 'standup' to 2026-07-07 14:00" in html_unescaped_check(html)
    assert 'data-id="1"' in html
    assert "confirmPending(this)" in html
    assert '"confirm_pending"' in html  # the JS posts this action name


def test_pending_descriptions_are_escaped(model):
    html = render_board(model, TODAY, overlay=None,
                        pending=[(1, "<script>alert(1)</script>")])
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_pending_without_overlay_text_still_shows_strip(model):
    html = render_board(model, TODAY, overlay=None, pending=[(2, "Cancel 'Dentist'")])
    assert 'id="overlay"' in html
    assert 'data-id="2"' in html


def test_no_overlay_and_no_pending_renders_no_strip(model):
    html = render_board(model, TODAY, overlay=None, pending=None)
    assert 'id="overlay"' not in html
```

**Implementer note:** the first test's `html_unescaped_check` is pseudocode — assert on the actual escaped form `html.escape` produces (`&#x27;` for `'`). Write the assertion against real output, e.g. `assert "Move" in html and "standup" in html and 'data-id="1"' in html`. Keep the escaping test exact as written.

- [ ] **Step 2: Run tests to verify the new ones fail**

Run: `.venv/bin/python -m pytest tests/test_board_render.py -q`
Expected: new tests FAIL — `render_board() got an unexpected keyword argument 'pending'`.

- [ ] **Step 3: Implement in `src/agentic_os/ui/board_render.py`**

Add to `_CSS` (after the `#overlay button` rule, replacing it):

```css
#overlay .close { position: absolute; top: 6px; right: 8px; border: none;
  background: none; color: inherit; font-size: 13px; cursor: pointer; }
.pending { display: flex; align-items: center; gap: 10px; margin-top: 7px;
  padding-top: 7px; border-top: 1px solid color-mix(in srgb, CanvasText 15%, transparent); }
.pending button { border: 1px solid #4a90d9; background: #4a90d9; color: white;
  border-radius: 6px; padding: 2px 12px; font-size: 12px; cursor: pointer; }
.pending button:disabled { opacity: .5; cursor: default; }
```

(Delete the old `#overlay button { position: absolute; ... }` rule — it would absolutely-position the confirm buttons too.)

Add to `_JS`:

```js
function confirmPending(el) {
  window.webkit.messageHandlers.board.postMessage({
    action: "confirm_pending",
    id: parseInt(el.dataset.id, 10)
  });
  el.disabled = true;
}
```

Add renderer + rework `render_board`:

```python
def _render_pending(pending: list[tuple[int, str]]) -> str:
    return "".join(
        f'<div class="pending"><span>{_esc(description)}</span>'
        f'<button data-id="{pid}" onclick="confirmPending(this)">Confirm</button></div>'
        for pid, description in pending
    )


def render_board(
    model: BoardModel,
    today: date,
    overlay: str | None = None,
    pending: list[tuple[int, str]] | None = None,
) -> str:
    pending = pending or []
    overlay_html = ""
    if overlay is not None or pending:
        body = _esc(overlay) if overlay is not None else ""
        overlay_html = (
            f'<div id="overlay">{body}{_render_pending(pending)}'
            '<button class="close" onclick="dismissOverlay()">&times;</button></div>'
        )
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><style>{_CSS}</style>
<script>{_JS}</script></head>
<body>
<div id="schedule" class="col">{_render_timeline(model)}</div>
<div id="tasks" class="col">{_render_tasks(model)}</div>
{overlay_html}
</body></html>"""
```

(The existing dismiss button gains `class="close"` — check any existing test asserting on the old markup and update it only if it asserts the exact button tag.)

- [ ] **Step 4: Run the full suite**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/ui/board_render.py tests/test_board_render.py
git commit -m "feat: proposal strip with confirm buttons in board renderer (B1 task 6)"
```

---

### Task 7: Panel wiring + smoke verification

Wire conversation state, confirm paths ("yes"/"ok" and button), and close-time distillation into `CapturePanel`. AppKit code has no pytest coverage by convention — this task ends with the manual smoke checklist and a scripted real-API check.

**Files:**
- Modify: `src/agentic_os/ui/panel.py`
- Modify: `docs/RAM_GATE.md` (append "B1 smart-chat smoke test" section)
- Create: `scripts/b1_real_api_check.py`

**Interfaces:**
- Consumes: `PendingAction`, `execute_pending`, `handle_chat_message(..., history=)` from Task 4; `distill_conversation` from Task 5; `render_board(..., pending=)` from Task 6; `ChatMessage` from providers.
- Produces: user-facing behavior only.

- [ ] **Step 1: Wire state into `setup_` and `toggle`**

In `setup_`, after the `_board_gen` block, add:

```python
        # Conversation state. Touched from worker threads and the main thread;
        # single-user + GIL makes plain lists safe here (same stance as the
        # rest of the panel's state).
        self.chat_history: list = []
        self.pending_actions: list = []
```

Rework `toggle`'s hide path (currently `orderOut_` + `return`):

```python
    def toggle(self) -> None:
        if self.panel.isVisible():
            history = self.chat_history
            self.chat_history = []
            self.pending_actions = []  # confirm must never fire against a stale conversation
            if history:
                threading.Thread(target=self._distill_, args=(history,), daemon=True).start()
            self.panel.orderOut_(None)
            return
        ...
```

Add the distill worker (alongside `_chat_`):

```python
    def _distill_(self, history) -> None:
        # Best-effort by design: never surface anything, never crash the app.
        try:
            from datetime import date

            from ..config import brain_root, load_env
            from ..distill import distill_conversation
            from ..providers.chain import ProviderChain
            from ..providers.config import provider_chain_config

            load_env()
            chain = ProviderChain(provider_chain_config())
            distill_conversation(chain, brain_root(), history, date.today())
        except Exception:
            pass
```

- [ ] **Step 2: Rework input dispatch for "yes"/"ok"**

In `controlTextDidEndEditing_`, insert a branch between the `/plate` and `?` branches:

```python
        if raw == "/plate":
            self.refreshBoard_(None)
        elif raw.lower() in ("yes", "ok") and self.pending_actions:
            if len(self.pending_actions) == 1:
                self._start_confirm(self.pending_actions[0].id)
            else:
                self._reload_with_overlay(
                    "multiple proposals pending — use the Confirm buttons"
                )
        elif raw.startswith("?"):
            ...
```

("yes"/"ok" with nothing pending falls through to the final `else` — plain capture — exactly like any other text.)

- [ ] **Step 3: Rework `_chat_` to thread history and collect pending**

```python
    def _chat_(self, question: str) -> None:
        from datetime import date

        from ..brain import BrainStore
        from ..chat import handle_chat_message
        from ..config import brain_root, load_env
        from ..providers import ChatMessage
        from ..providers.chain import ProviderChain
        from ..providers.config import provider_chain_config

        events, _ = self._fetch_events()
        history = list(self.chat_history)
        try:
            load_env()
            chain = ProviderChain(provider_chain_config())
            store = BrainStore(brain_root())
            result = handle_chat_message(
                store, brain_root(), chain, events, question, date.today(),
                history=history,
            )
            self.chat_history = history + [
                ChatMessage(role="user", content=question),
                ChatMessage(role="assistant", content=result.reply),
            ]
            self.pending_actions = result.pending
            text = result.reply
            if result.actions_taken:
                text += "\n\n" + "\n".join(result.actions_taken)
        except Exception as exc:  # provider/config failures surface; history preserved
            text = f"error: {exc}"
        self._rebuild_and_show(text)
```

- [ ] **Step 4: Pass pending rows into every board render**

In `_rebuild_and_show`, change the render call:

```python
            html = render_board(
                model, date.today(), overlay=overlay,
                pending=[(p.id, p.description) for p in self.pending_actions],
            )
```

- [ ] **Step 5: Restructure the script-message handler and add the confirm path**

Replace `userContentController_didReceiveScriptMessage_` (the ledger's noted restructure — `confirm_pending` carries `id`, not `category`/`index`):

```python
    def userContentController_didReceiveScriptMessage_(self, controller, message):
        body = message.body()
        try:
            action = body["action"]
        except (TypeError, KeyError):
            return
        if action == "complete_task":
            try:
                category = str(body["category"])
                index = int(body["index"])
            except (TypeError, KeyError, ValueError):
                return
            threading.Thread(
                target=self._complete_task_, args=(category, index), daemon=True
            ).start()
        elif action == "confirm_pending":
            try:
                pid = int(body["id"])
            except (TypeError, KeyError, ValueError):
                return
            self._start_confirm(pid)

    def _start_confirm(self, pid: int) -> None:
        matches = [p for p in self.pending_actions if p.id == pid]
        if not matches:
            return  # stale click after panel close/new chat replaced the proposals
        self.pending_actions = [p for p in self.pending_actions if p.id != pid]
        threading.Thread(
            target=self._execute_pending_, args=(matches[0],), daemon=True
        ).start()

    def _execute_pending_(self, pending) -> None:
        from datetime import date

        from ..brain import BrainStore
        from ..chat import execute_pending
        from ..config import brain_root

        try:
            message = execute_pending(
                BrainStore(brain_root()), brain_root(), date.today(), pending
            )
        except Exception as exc:  # belt and braces — execute_pending shouldn't raise
            message = f"error: {exc}"
        self._rebuild_and_show(message)
```

- [ ] **Step 6: Run the full suite + import check**

Run: `.venv/bin/python -m pytest -q` — all pass.
Run: `.venv/bin/python -c "from agentic_os.ui import panel; print('panel imports ok')"`
Expected: `panel imports ok`.

- [ ] **Step 7: Create `scripts/b1_real_api_check.py`** (Phase-4-style real-API behavior check; run manually, needs `.env` keys)

```python
"""Real-API behavior checks for B1. Run: .venv/bin/python scripts/b1_real_api_check.py
Verifies against the live provider chain that the model (1) emits valid
create_event JSON from casual phrasing, (2) PROPOSES (not executes) edits.
Costs a few smart-tier calls. Requires .env keys. No calendar writes happen:
calendar_write is stubbed out below."""
from datetime import date, datetime
from unittest.mock import patch

from agentic_os import calendar_write
from agentic_os.brain import BrainStore
from agentic_os.chat import handle_chat_message
from agentic_os.config import brain_root, load_env
from agentic_os.providers.chain import ProviderChain
from agentic_os.providers.config import provider_chain_config
from agentic_os.calendar_types import CalendarEvent

load_env()
chain = ProviderChain(provider_chain_config())
store = BrainStore(brain_root())
today = date.today()
events = [CalendarEvent("Team standup",
                        datetime.combine(today, datetime.min.time()).replace(hour=9, minute=30),
                        datetime.combine(today, datetime.min.time()).replace(hour=10),
                        "Work")]

one = calendar_write.MatchResult(
    [("Team standup", events[0].start, "'Team standup' (Work)", None)]
)
with patch.object(calendar_write, "create_event", return_value="created (stub)") as create, \
     patch.object(calendar_write, "find_event", return_value=one), \
     patch.object(calendar_write, "update_event", return_value="SHOULD NOT RUN") as update:

    print("== check 1: casual create phrasing emits valid create_event ==")
    r1 = handle_chat_message(store, brain_root(), chain, events,
                             "grab me a dentist slot tomorrow at 3pm", today)
    print("reply:", r1.reply)
    print("actions:", r1.actions_taken)
    assert create.called, "FAIL: model did not emit a create_event action"
    print("create_event called with:", create.call_args)

    print("\n== check 2: edit request is PROPOSED, never executed ==")
    r2 = handle_chat_message(store, brain_root(), chain, events,
                             "push my standup to 2pm", today)
    print("reply:", r2.reply)
    print("actions:", r2.actions_taken)
    print("pending:", [(p.id, p.description) for p in r2.pending])
    assert not update.called, "FAIL: update_event executed inline — confirm policy broken"
    assert r2.pending, "FAIL: no pending proposal produced"

print("\nALL REAL-API CHECKS PASSED")
```

Run: `.venv/bin/python scripts/b1_real_api_check.py`
Expected: both checks print and `ALL REAL-API CHECKS PASSED`. (Model behavior is probabilistic — if a check fails, re-run once; persistent failure means the system prompt needs tightening, stop and report.)

- [ ] **Step 8: Append the manual smoke checklist to `docs/RAM_GATE.md`**

```markdown
## B1 smart-chat smoke test (run before calling B1 done)

Setup: `DEFAULT_CALENDAR=<name>` set in `.env`. Run the real app (`agentd` or
`.venv/bin/python -m agentic_os.ui.app`). First calendar write triggers the
full-access TCC prompt — grant it.

- [ ] ⌥Space → `?create a test event tomorrow 3pm called B1 smoke` → overlay says
      created, board (tomorrow) would show it, event visible in Calendar.app.
- [ ] Follow-up in same panel session: `?actually make it 4pm` → proposal strip
      appears (NOT executed), description names the event and 16:00.
- [ ] Click Confirm → overlay shows updated; Calendar.app shows 16:00.
      (History check: "it" resolved via conversation memory.)
- [ ] `?cancel the B1 smoke event` → proposal; type `yes` → deleted from Calendar.app.
- [ ] `yes` with nothing pending → captured as a plain note (inbox), not an error.
- [ ] Close panel (⌥Space), reopen → chat has no memory of the conversation
      (fresh session), and within ~a minute `~/brain/memories/chat_log.md` gains
      1-3 bullets under today's header.
- [ ] Revoke Full Calendar Access in System Settings → `?create another test event
      tomorrow` → overlay shows the System Settings message; board still renders.
- [ ] RSS after this session: `ps -o rss= -p <pid>` still well under 200MB.
```

- [ ] **Step 9: Commit**

```bash
git add src/agentic_os/ui/panel.py scripts/b1_real_api_check.py docs/RAM_GATE.md
git commit -m "feat: panel conversation state, confirm paths, close-time distill (B1 task 7)"
```

---

## Self-review notes (done at plan time)

- Spec coverage: conversation memory (T4/T7), calendar CRUD (T2/T3), confirm-edits-only (T3/T4/T6/T7), DEFAULT_CALENDAR + per-event override (T2), cross-session distill (T5/T7), tier routing (T4 smart / T5 cheap), provider-agnostic plain text (no adapter changes anywhere), registry seam (T1), "yes" fall-through (T7), CalendarWriteDenied distinct + friendly (T2/T4), never-guess matching (T2), errors in actions_taken (T4), threading rules (T7 uses existing `_rebuild_and_show` marshaling; new threads are daemon workers like Phase 4's).
- Deviation from spec's literal `update_event(match, ...)` signature documented in header with rationale (no stale EKEvent across turns; proposal-time validation via `find_event` keeps ambiguity errors in `actions_taken`).
- Type consistency: `PendingAction` fields (`id`, `description`, `command`) used identically in T4, T6 (`(id, description)` tuples), T7. Candidate 4-tuple shape consistent between T2 and T3 tests.
- CLI (`agentic chat`) untouched: `history` is optional; proposals appear as `proposed: …` lines in `actions_taken`, which the CLI already prints — a proposal in the CLI dead-ends by design (no confirm loop there), acceptable and visible.
