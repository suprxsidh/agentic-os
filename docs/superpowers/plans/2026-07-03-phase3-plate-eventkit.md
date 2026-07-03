# Phase 3: Plate View + EventKit Calendar Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build "what's on my plate" — a pure-code merge of overdue/due-today tasks, today's calendar events (via EventKit, all Google accounts added to Calendar.app), and each project's "Next 3 actions" — exposed as `agentic plate` on the CLI.

**Architecture:** Three new pure-Python modules (`calendar_types.py`, `projects_reader.py`, `plate.py`) hold all merge/format logic and are fully pytest-testable via dependency injection (calendar events are passed in, never fetched inside the pure logic). A fourth module (`calendar_source.py`) wraps EventKit via pyobjc to actually fetch today's events from macOS Calendar.app — like `ui/panel.py` in Phase 2, this file is AppKit/EventKit glue with no pytest coverage, verified only by the manual smoke checklist. `cli.py` gets a new `plate` subcommand that lazily imports `calendar_source` (so the core CLI stays dependency-free without the `ui` extra) through a single seam function that tests monkeypatch.

**Tech Stack:** Python 3.12+, pyobjc-framework-EventKit (new, under the existing `ui` extra alongside pyobjc-framework-Cocoa), pytest.

**Scope note:** This phase exposes plate view via the CLI only (`agentic plate`), matching Phase 1's "usable day one" precedent for capture/list. Wiring plate data into the `agentd` slide-down panel happens in Phase 4 alongside chat, per the spec's phase breakdown — no daemon/RSS changes in this phase.

## Global Constraints

- Calendar: multiple Google accounts (personal, work, college) — read via EventKit seeing every Calendar.app account with zero OAuth code. Read-only in v1. (spec, "Calendar")
- Plate view is pure code: merge EventKit events + due/overdue tasks + project next-actions. Zero LLM tokens. (spec, "Data flow")
- Core CLI has zero runtime deps; pyobjc only under `--extra ui`. (CLAUDE.md, "Conventions" / pyproject.toml)
- Brain (`~/brain/`) is the single source of truth; task line format `- [ ] text !YYYY-MM-DD @client #tag`; `projects/<name>.md` has a `## Next 3 actions` section (numbered list). (CLAUDE.md, `~/brain/README.md`)
- pytest for parser/brain-I/O/merge logic; manual smoke checklist for UI/EventKit. (CLAUDE.md, "Conventions")
- Never claim done without running the real app end-to-end. (CLAUDE.md, standing rule)
- Tests never touch the real brain: use `tmp_path`/`AGENTIC_BRAIN` env var, never `~/brain`. (existing test convention, `tests/test_cli.py`)

---

### Task 1: Project next-actions reader

**Files:**
- Create: `src/agentic_os/projects_reader.py`
- Test: `tests/test_projects_reader.py`

**Interfaces:**
- Consumes: nothing from other Phase 3 tasks (pure stdlib + `pathlib.Path`).
- Produces: `agentic_os.projects_reader.read_next_actions(brain_root: Path) -> list[tuple[str, list[str]]]` — one `(project_stem, [action_text, ...])` tuple per `projects/*.md` file that has a non-empty `## Next 3 actions` section, sorted by filename. Placeholder lines (exactly `(update from latest session)`) and empty numbered items (e.g. a bare `2.` with nothing after it) are skipped. Used by Task 2's `build_plate`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_projects_reader.py
from agentic_os.projects_reader import read_next_actions


def _write(tmp_path, name, body):
    projects = tmp_path / "projects"
    projects.mkdir(exist_ok=True)
    (projects / f"{name}.md").write_text(body)


def test_extracts_numbered_items_under_heading(tmp_path):
    _write(
        tmp_path,
        "agentic-os",
        "# Agentic OS\n\n## Current state\nsome text\n\n"
        "## Next 3 actions\n1. Merge the PR\n2. Start Phase 4\n3. Write docs\n",
    )
    assert read_next_actions(tmp_path) == [
        ("agentic-os", ["Merge the PR", "Start Phase 4", "Write docs"])
    ]


def test_skips_placeholder_and_empty_items(tmp_path):
    _write(
        tmp_path,
        "boardom",
        "## Next 3 actions\n1. (update from latest session)\n2.\n3.\n",
    )
    assert read_next_actions(tmp_path) == []


def test_stops_at_next_heading(tmp_path):
    _write(
        tmp_path,
        "kai-2",
        "## Next 3 actions\n1. Absorb Spotify\n\n## Standing constraints\n1. Not a next action\n",
    )
    assert read_next_actions(tmp_path) == [("kai-2", ["Absorb Spotify"])]


def test_multiple_projects_sorted_by_filename(tmp_path):
    _write(tmp_path, "zzz-project", "## Next 3 actions\n1. Z action\n")
    _write(tmp_path, "aaa-project", "## Next 3 actions\n1. A action\n")
    assert read_next_actions(tmp_path) == [
        ("aaa-project", ["A action"]),
        ("zzz-project", ["Z action"]),
    ]


def test_no_projects_dir_returns_empty(tmp_path):
    assert read_next_actions(tmp_path) == []


def test_project_with_no_next_actions_section_omitted(tmp_path):
    _write(tmp_path, "no-section", "# Title\n\nJust prose, no heading.\n")
    assert read_next_actions(tmp_path) == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_projects_reader.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.projects_reader'`

- [ ] **Step 3: Write the implementation**

```python
# src/agentic_os/projects_reader.py
from __future__ import annotations

import re
from pathlib import Path

_SECTION_RE = re.compile(r"^## Next 3 actions\s*$", re.M)
_HEADING_RE = re.compile(r"^#{1,6}\s", re.M)
_ITEM_RE = re.compile(r"^\d+\.\s*(.+)$")
_PLACEHOLDER = "(update from latest session)"


def _extract_next_actions(text: str) -> list[str]:
    m = _SECTION_RE.search(text)
    if not m:
        return []
    rest = text[m.end() :]
    next_heading = _HEADING_RE.search(rest)
    section = rest[: next_heading.start()] if next_heading else rest

    items = []
    for line in section.splitlines():
        im = _ITEM_RE.match(line.strip())
        if im and im.group(1).strip() and im.group(1).strip() != _PLACEHOLDER:
            items.append(im.group(1).strip())
    return items


def read_next_actions(brain_root: Path) -> list[tuple[str, list[str]]]:
    projects_dir = brain_root / "projects"
    if not projects_dir.exists():
        return []

    out = []
    for p in sorted(projects_dir.glob("*.md")):
        actions = _extract_next_actions(p.read_text())
        if actions:
            out.append((p.stem, actions))
    return out
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_projects_reader.py -v`
Expected: 6 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/projects_reader.py tests/test_projects_reader.py
git commit -m "feat: add project next-actions reader"
```

---

### Task 2: Calendar event type + plate merge/render logic

**Files:**
- Create: `src/agentic_os/calendar_types.py`
- Create: `src/agentic_os/plate.py`
- Test: `tests/test_plate.py`

**Interfaces:**
- Consumes: `agentic_os.projects_reader.read_next_actions` (Task 1); `agentic_os.brain.BrainStore` and `agentic_os.task_model.Task` (Phase 1, existing).
- Produces: `agentic_os.calendar_types.CalendarEvent` (dataclass: `title: str`, `start: datetime`, `end: datetime`, `calendar_name: str`); `agentic_os.plate.Plate` (dataclass: `overdue: list[tuple[str, int, Task]]`, `due_today: list[tuple[str, int, Task]]`, `events: list[CalendarEvent]`, `project_actions: list[tuple[str, list[str]]]`); `agentic_os.plate.build_plate(store: BrainStore, brain_root: Path, events: list[CalendarEvent], today: date) -> Plate`; `agentic_os.plate.render_plate(plate: Plate, today: date) -> str`. Used by Task 4's CLI wiring.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_plate.py
from datetime import date, datetime

from agentic_os.brain import BrainStore
from agentic_os.calendar_types import CalendarEvent
from agentic_os.plate import build_plate, render_plate
from agentic_os.task_model import Task

TODAY = date(2026, 7, 4)


def _store(tmp_path):
    return BrainStore(tmp_path)


def test_build_plate_splits_overdue_and_due_today(tmp_path):
    store = _store(tmp_path)
    store.add(Task(text="renew license", due=date(2026, 7, 1)), "personal")
    store.add(Task(text="standup notes", due=TODAY), "work")
    store.add(Task(text="someday task"), "personal")

    plate = build_plate(store, tmp_path, events=[], today=TODAY)

    assert [t.text for _, _, t in plate.overdue] == ["renew license"]
    assert [t.text for _, _, t in plate.due_today] == ["standup notes"]


def test_build_plate_sorts_events_by_start_time(tmp_path):
    store = _store(tmp_path)
    late = CalendarEvent(
        title="Dentist",
        start=datetime(2026, 7, 4, 14, 0),
        end=datetime(2026, 7, 4, 15, 0),
        calendar_name="Personal",
    )
    early = CalendarEvent(
        title="Standup",
        start=datetime(2026, 7, 4, 9, 0),
        end=datetime(2026, 7, 4, 9, 30),
        calendar_name="Work",
    )
    plate = build_plate(store, tmp_path, events=[late, early], today=TODAY)
    assert [e.title for e in plate.events] == ["Standup", "Dentist"]


def test_build_plate_includes_project_actions(tmp_path):
    projects = tmp_path / "projects"
    projects.mkdir()
    (projects / "agentic-os.md").write_text("## Next 3 actions\n1. Merge PR\n")
    store = _store(tmp_path)
    plate = build_plate(store, tmp_path, events=[], today=TODAY)
    assert plate.project_actions == [("agentic-os", ["Merge PR"])]


def test_render_plate_shows_none_for_empty_sections():
    from agentic_os.plate import Plate

    out = render_plate(Plate(overdue=[], due_today=[], events=[], project_actions=[]), TODAY)
    assert "2026-07-04" in out
    assert "(none)" in out


def test_render_plate_shows_populated_sections(tmp_path):
    store = _store(tmp_path)
    store.add(Task(text="renew license", due=date(2026, 7, 1)), "personal")
    event = CalendarEvent(
        title="Standup",
        start=datetime(2026, 7, 4, 9, 0),
        end=datetime(2026, 7, 4, 9, 30),
        calendar_name="Work",
    )
    plate = build_plate(store, tmp_path, events=[event], today=TODAY)
    out = render_plate(plate, TODAY)
    assert "renew license" in out
    assert "09:00" in out
    assert "Standup" in out
    assert "Work" in out
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_plate.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.calendar_types'`

- [ ] **Step 3: Write the implementation**

```python
# src/agentic_os/calendar_types.py
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class CalendarEvent:
    title: str
    start: datetime
    end: datetime
    calendar_name: str
```

```python
# src/agentic_os/plate.py
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .brain import BrainStore
from .calendar_types import CalendarEvent
from .projects_reader import read_next_actions
from .task_model import Task


@dataclass
class Plate:
    overdue: list[tuple[str, int, Task]]
    due_today: list[tuple[str, int, Task]]
    events: list[CalendarEvent]
    project_actions: list[tuple[str, list[str]]]


def build_plate(
    store: BrainStore, brain_root: Path, events: list[CalendarEvent], today: date
) -> Plate:
    open_tasks = store.list()
    overdue = [(c, i, t) for c, i, t in open_tasks if t.due and t.due < today]
    due_today = [(c, i, t) for c, i, t in open_tasks if t.due and t.due == today]
    sorted_events = sorted(events, key=lambda e: e.start)
    project_actions = read_next_actions(brain_root)
    return Plate(overdue, due_today, sorted_events, project_actions)


def _render_tasks(rows: list[tuple[str, int, Task]]) -> str:
    if not rows:
        return "  (none)\n"
    lines = []
    for cat, idx, t in rows:
        due = f"  !{t.due.isoformat()}" if t.due else ""
        lines.append(f"  [ ] {cat}:{idx}  {t.text}{due}\n")
    return "".join(lines)


def _render_events(events: list[CalendarEvent]) -> str:
    if not events:
        return "  (none)\n"
    lines = []
    for e in events:
        lines.append(
            f"  {e.start:%H:%M}-{e.end:%H:%M}  {e.title}  ({e.calendar_name})\n"
        )
    return "".join(lines)


def _render_project_actions(project_actions: list[tuple[str, list[str]]]) -> str:
    if not project_actions:
        return "  (none)\n"
    lines = []
    for name, actions in project_actions:
        lines.append(f"  {name}:\n")
        for i, action in enumerate(actions, start=1):
            lines.append(f"    {i}. {action}\n")
    return "".join(lines)


def render_plate(plate: Plate, today: date) -> str:
    parts = [f"=== What's on your plate ({today.isoformat()}) ===\n\n"]
    parts.append("Overdue:\n")
    parts.append(_render_tasks(plate.overdue))
    parts.append("\nDue today:\n")
    parts.append(_render_tasks(plate.due_today))
    parts.append("\nCalendar:\n")
    parts.append(_render_events(plate.events))
    parts.append("\nProject next actions:\n")
    parts.append(_render_project_actions(plate.project_actions))
    return "".join(parts)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_plate.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/calendar_types.py src/agentic_os/plate.py tests/test_plate.py
git commit -m "feat: add plate merge/render logic over tasks, calendar, project actions"
```

---

### Task 3: EventKit calendar source

**Files:**
- Create: `src/agentic_os/calendar_source.py`
- Modify: `pyproject.toml` (add `pyobjc-framework-EventKit` to the `ui` extra)

**Interfaces:**
- Consumes: `agentic_os.calendar_types.CalendarEvent` (Task 2).
- Produces: `agentic_os.calendar_source.fetch_todays_events(today: date, timeout: float = 30.0) -> list[CalendarEvent]`. Used by Task 4's CLI wiring. Requires the `ui` extra (`pyobjc-framework-EventKit`) to import; raises `ImportError` if not installed, which callers must catch (see Task 4).

No pytest here — this task is pure EventKit/pyobjc glue over already-tested logic (`CalendarEvent`), exactly like `ui/panel.py` in Phase 2. It is verified by the manual smoke checklist in Task 5, per this project's established convention (manual smoke checklist for UI/EventKit).

- [ ] **Step 1: Add the EventKit framework to the `ui` extra**

In `pyproject.toml`, change:

```toml
[project.optional-dependencies]
ui = ["pyobjc-framework-Cocoa>=10.0"]
```

to:

```toml
[project.optional-dependencies]
ui = ["pyobjc-framework-Cocoa>=10.0", "pyobjc-framework-EventKit>=10.0"]
```

- [ ] **Step 2: Sync the extra**

Run: `uv sync --extra ui`
Expected: `pyobjc-framework-eventkit` present in `.venv`

- [ ] **Step 3: Write `calendar_source.py`**

```python
# src/agentic_os/calendar_source.py
from __future__ import annotations

import threading
from datetime import date, datetime, timedelta

from EventKit import EKEntityTypeEvent, EKEventStore
from Foundation import NSDate

from .calendar_types import CalendarEvent


def _request_access(store: EKEventStore, timeout: float) -> bool:
    result = {"granted": False}
    done = threading.Event()

    def handler(granted, error):
        result["granted"] = bool(granted)
        done.set()

    store.requestAccessToEntityType_completion_(EKEntityTypeEvent, handler)
    done.wait(timeout=timeout)
    return result["granted"]


def fetch_todays_events(today: date, timeout: float = 30.0) -> list[CalendarEvent]:
    store = EKEventStore.alloc().init()
    if not _request_access(store, timeout):
        return []

    start = datetime.combine(today, datetime.min.time())
    end = start + timedelta(days=1)
    ns_start = NSDate.dateWithTimeIntervalSince1970_(start.timestamp())
    ns_end = NSDate.dateWithTimeIntervalSince1970_(end.timestamp())

    predicate = store.predicateForEventsWithStartDate_endDate_calendars_(
        ns_start, ns_end, None
    )
    ek_events = store.eventsMatchingPredicate_(predicate)

    return [
        CalendarEvent(
            title=e.title() or "(untitled)",
            start=datetime.fromtimestamp(e.startDate().timeIntervalSince1970()),
            end=datetime.fromtimestamp(e.endDate().timeIntervalSince1970()),
            calendar_name=e.calendar().title(),
        )
        for e in ek_events
    ]
```

- [ ] **Step 4: Sanity-import in a REPL (not pytest — this needs a real macOS session)**

Run: `uv run python -c "from agentic_os.calendar_source import fetch_todays_events; print('import ok')"`
Expected: `import ok` (no `ImportError`)

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/calendar_source.py pyproject.toml uv.lock
git commit -m "feat: add EventKit calendar source (all Calendar.app accounts, read-only)"
```

---

### Task 4: Wire `agentic plate` CLI command

**Files:**
- Modify: `src/agentic_os/cli.py`
- Test: `tests/test_cli.py` (add cases)

**Interfaces:**
- Consumes: `agentic_os.plate.build_plate`, `agentic_os.plate.render_plate` (Task 2); `agentic_os.calendar_source.fetch_todays_events` (Task 3, imported lazily).
- Produces: `agentic_os.cli._fetch_calendar_events(today: date) -> list[CalendarEvent]` — the seam tests monkeypatch to avoid touching real EventKit. `agentic` gains a `plate` subcommand with no arguments.

- [ ] **Step 1: Write the failing tests**

```python
# append to tests/test_cli.py
from datetime import datetime, time

from agentic_os import cli
from agentic_os.calendar_types import CalendarEvent


def test_plate_shows_overdue_due_today_and_events(env, capsys, monkeypatch):
    def _fake_events(today):
        return [
            CalendarEvent(
                title="Standup",
                start=datetime.combine(today, time(9, 0)),
                end=datetime.combine(today, time(9, 30)),
                calendar_name="Work",
            )
        ]

    monkeypatch.setattr(cli, "_fetch_calendar_events", _fake_events)
    cli.main(["add", "buy milk"])
    capsys.readouterr()
    assert cli.main(["plate"]) == 0
    out = capsys.readouterr().out
    assert "What's on your plate" in out
    assert "Standup" in out
    assert "Work" in out


def test_plate_falls_back_to_no_events_when_calendar_unavailable(env, capsys, monkeypatch):
    def _raise(today):
        raise ImportError("no pyobjc")

    monkeypatch.setattr(cli, "_fetch_calendar_events", _raise)
    assert cli.main(["plate"]) == 0
    out = capsys.readouterr().out
    assert "calendar unavailable" in out
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_cli.py -k plate -v`
Expected: FAIL with `argparse` error (`invalid choice: 'plate'`) since the subcommand doesn't exist yet

- [ ] **Step 3: Wire the command**

In `src/agentic_os/cli.py`, add imports and the seam function:

```python
from datetime import date

from .plate import build_plate, render_plate
```

Add near the top-level functions (after `_commit`):

```python
def _fetch_calendar_events(today):
    from .calendar_source import fetch_todays_events

    return fetch_todays_events(today)
```

Add the subparser registration (alongside the existing `sub.add_parser` calls):

```python
sub.add_parser("plate", help="show what's on your plate today")
```

Add the branch handling (alongside the existing `elif args.cmd == ...` chain):

```python
elif args.cmd == "plate":
    try:
        events = _fetch_calendar_events(date.today())
    except ImportError:
        print("calendar unavailable — install the ui extra: uv sync --extra ui")
        events = []
    plate = build_plate(store, brain_root(), events, date.today())
    print(render_plate(plate, date.today()))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_cli.py -v`
Expected: all `test_cli.py` tests pass, including the two new `plate` tests

- [ ] **Step 5: Run the full suite**

Run: `uv run pytest -q`
Expected: all tests pass (Phase 1 + 2 + 3 so far)

- [ ] **Step 6: Commit**

```bash
git add src/agentic_os/cli.py tests/test_cli.py
git commit -m "feat: wire agentic plate CLI command over EventKit + brain + project actions"
```

---

### Task 5: Manual smoke test, docs update

**Files:**
- Modify: `docs/RAM_GATE.md` (append a Phase 3 note — no RSS re-check needed, see below)
- Modify: `BUILD_PLAN.md` (mark Phase 3 done)

No new pytest — this is the "never claim done without running it end-to-end" verification the project's standing rule requires, plus the manual smoke checklist EventKit needs (real Calendar.app accounts, real permission prompt).

**Why no RSS re-check:** `agentic plate` is a one-shot CLI invocation that exits after printing — it never runs inside the long-lived `agentd` daemon in this phase (that wiring is Phase 4). There is no idle-RSS impact to measure.

- [ ] **Step 1: Confirm the `ui` extra is synced**

Run: `uv sync --extra ui`
Expected: `pyobjc-framework-eventkit` present in `.venv` (from Task 3)

- [ ] **Step 2: Confirm Calendar.app has all Google accounts added**

Open Calendar.app → Settings → Accounts. Confirm personal, work, and college Google accounts are all present (spec requires this — EventKit sees whatever Calendar.app has configured, zero OAuth code in this app).

- [ ] **Step 3: Manual smoke checklist (perform each, note pass/fail)**

1. Run `uv run agentic plate` for the first time. Expected: a macOS permission dialog appears asking for Calendar access — click Allow.
2. Run `uv run agentic plate` again. Expected: no permission dialog (already granted), output prints immediately.
3. Confirm today's real calendar events from **all three** Google accounts appear in the `Calendar:` section, sorted by start time, each labeled with its account/calendar name.
4. Add a real overdue task (`uv run agentic add "test overdue task !2026-07-01"`) and a due-today task (`uv run agentic add "test today task !today"`), then run `uv run agentic plate` — confirm both appear in the correct sections (`Overdue:` / `Due today:`).
5. Confirm at least one real project's `Next 3 actions` items appear under `Project next actions:` (check against `~/brain/projects/*.md` directly to confirm accuracy).
6. Clean up the two test tasks added in step 4 (`uv run agentic done personal <index>` for each, find indices via `uv run agentic list personal`).

If step 1's permission dialog never appears (e.g. already granted from a prior spike), check System Settings → Privacy & Security → Calendars directly to confirm `agentic`/Python has access, rather than assuming failure.

- [ ] **Step 4: Update `docs/RAM_GATE.md`**

Append a section:

```markdown
## Phase 3 EventKit smoke test

`agentic plate` manual smoke checklist (docs/superpowers/plans/2026-07-03-phase3-plate-eventkit.md, Task 5): <pass/fail per item>. All three Google Calendar accounts (personal, work, college) confirmed visible via EventKit with zero OAuth code, read-only.

No RSS re-check this phase — `agentic plate` is a one-shot CLI call, not part of the long-lived `agentd` daemon (that wiring is Phase 4).

**Verdict:** <GO/NO-GO based on results>.
```

- [ ] **Step 5: Update `BUILD_PLAN.md`**

Change the Phase 3 line from:

```
6. ⬜ Phase 3: plate view + EventKit (all Google accounts via Calendar.app)
```

to:

```
6. ✅ Phase 3: plate view (`agentic plate`) — overdue/due-today tasks + EventKit calendar (all 3 Google accounts, read-only) + project next-actions merged via `plate.build_plate`; no LLM calls (docs/RAM_GATE.md)
```

- [ ] **Step 6: Commit**

```bash
git add docs/RAM_GATE.md BUILD_PLAN.md
git commit -m "docs: record Phase 3 EventKit smoke test"
```
