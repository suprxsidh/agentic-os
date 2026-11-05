# Kai meeting room Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A laptop window where Suprasidh talks to all managers, one manager, or Kai, and managers show asks and deadlines.

**Architecture:** Python engine (`meeting.py`, new `agentic managers` JSON verbs) over the phase 2 manager files. A native SwiftUI window shells out to those verbs and reads no other state. `agentd` only opens the window.

**Tech Stack:** Python and pytest (engine), SwiftUI and SwiftPM (window, same pattern as `~/coding-projects/oswald-bar`).

**Spec:** `docs/superpowers/specs/2026-11-05-kai-meeting-room-design.md`

## Global Constraints

- `agentd` idle RSS 200 MB or less. Live chat cap 100,000 tokens a day, apart from the 200,000 for reminders.
- EEN projects never reach a model: `managers.is_een(brain_root, project)` is true means fixed text.
- At most 6 seats at once. Emoji are placeholders in the `character` field.
- Laptop only. Replies and reads use files in `~/brain/kai/managers/`; tests use a temp dir.
- Subprocess calls as arg lists. State reads catch `TypeError`. After touching `ui/`, run `.venv/bin/python -c "import agentic_os.ui.app"`.
- Phase 2 baseline: 695 passed, 3 skipped.

## Review Focus

1. "Everyone" while an EEN manager is seated: fixed text, zero model calls.
2. "Everyone" with 43 managers: only 6 seat, only those call a model.
3. Live cap hit mid-broadcast: the rest answer "out of budget today", no crash.
4. Kai finds no fitting project: she says so and seats none.
5. Provider failure or empty reply: a fixed line shows, never a blank bubble.

---

### Task 1: Manager fields

**Files:** Modify `src/agentic_os/managers.py` (`Manager`, `_KEYS`, `render`, `parse`); test `tests/test_managers.py`.
**Produces:** `Manager.character: str`, `.personality: str`, `.ask: str`, `.green_light: str` (`""`, `"yes"`, `"stop"`), `.deadlines: list[str]` (lines `YYYY-MM-DD text`). `default_character(project: str) -> str` picks an emoji by stable hash.

- [ ] Write `test_new_fields_round_trip` and `test_old_file_without_new_fields_loads`. Run: fail.
- [ ] Add the fields, parse and render them. Run `pytest -q tests/test_managers.py`: pass.
- [ ] Commit `feat(meeting): manager fields`.

### Task 2: Asks, deadlines, green light

**Files:** Modify `managers.py`; test `tests/test_managers.py`.
**Produces:** `set_ask(brain_root, project, text)`, `clear_ask(brain_root, project)`, `add_deadline(brain_root, project, due: date, text)`, `green(brain_root, project, word: Literal["yes","stop"], today) -> str`. `tick` now calls `set_ask` with each reminder text; `reply` and `green` clear it; `green stop` sets band `blocked`.

- [ ] Tests: `test_tick_sets_ask`, `test_green_clears_ask`, `test_green_stop_blocks`, `test_deadline_sorted`. Run: fail.
- [ ] Implement. Run: pass. Commit `feat(meeting): asks, deadlines, green light`.

### Task 3: Live chat engine

**Files:** Create `src/agentic_os/meeting.py`; test `tests/test_meeting.py`; modify `managers.py` usage log (add `live=` count, old lines still parse).
**Produces:** `LIVE_DAILY_CAP = 100_000`; `seat(brain_root, today, called: list[str], picked: list[str]) -> list[str]` (asking managers first, max 6); `say(brain_root, project, text, chain, today) -> str`; `broadcast(brain_root, text, chain, today) -> dict[str, str]`; `kai_route(brain_root, text, chain, today) -> dict` with keys `picked`, `answers`, `ranked`, `note`.
**Consumes:** `make_reminder`-style provider call, `is_een`, `_plan_head` (first 40 lines of `BUILD_PLAN.md`). A manager prompt holds its file, its brain note and that head, plus its `personality`.

- [ ] Write one test per Review Focus line (1 to 5) with a fake chain. Run: fail.
- [ ] Implement. Run `pytest -q tests/test_meeting.py`: pass. Commit `feat(meeting): live chat engine`.

### Task 4: JSON verbs

**Files:** Modify `src/agentic_os/cli.py` (`_managers_cmd`, parser near line 216); test `tests/test_cli_managers.py`.
**Produces:** `agentic managers list --json`, `say <project> <text>`, `broadcast <text>`, `kai <text>`, `green <project> yes|stop`, `deadline <project> <YYYY-MM-DD> <text>`. Each prints one JSON object. Errors print `{"error": "..."}` and exit 1.

- [ ] Test `test_list_json_shape` (keys: `project, band, character, personality, ask, green_light, deadlines, seated`). Run: fail.
- [ ] Implement. Run full `pytest -q`: baseline plus new tests pass. Commit `feat(meeting): CLI verbs`.

### Task 5: Window package and engine bridge

**Files:** Create `meeting-room/Package.swift`, `Sources/MeetingRoom/Engine.swift`, `Models.swift`; test `Tests/MeetingRoomTests/EngineTests.swift`.
**Produces:** `struct Manager: Decodable`; `protocol Engine { func list() async throws -> [Manager]; func say(_:_:) ...; func broadcast(_:) ...; func kai(_:) ... }`; `ProcessEngine` runs `agentic managers ...` as an arg list.

- [ ] Write `testDecodesListFixture` with a JSON fixture. Run `swift test`: fail. Implement. Pass. Commit.

### Task 6: Table and ask strip

**Files:** Create `TableView.swift`, `AskStrip.swift`, `RoomView.swift`.
Seats show emoji, name, speech bubble. Stale managers show 💤. The strip lists managers with an `ask`, oldest first, plus deadlines.

- [ ] Write `testSeatCapIsSix` on the view model. Implement. Run the app on the real brain and take a screenshot to `~/brain/kai/shots/`. Commit.

### Task 7: Input bar and modes

**Files:** Create `InputBar.swift`, `RoomViewModel.swift`; test `Tests/.../ViewModelTests.swift`.
Three modes: Everyone, Kai, One-on-one (pick a seat). A stub `Engine` tests each mode.

- [ ] Tests `testEveryoneCallsBroadcast`, `testKaiSeatsPickedManagers`, `testOneOnOneCallsSay`. Implement. Pass. Commit.

### Task 8: Menu bar swap

**Files:** Modify `src/agentic_os/ui/app.py:57,80` (`togglePanel_` opens the meeting room app with `open -a`; ⌥Space does the same). Panel code stays.

- [ ] Import check passes. Restart `agentd`; click the menu-bar icon; the window opens. Commit.

### Task 9: Live check and docs

- [ ] Ask "any games to polish?" through Kai; show the screenshot and the usage line (`live=`). RSS stays at or under 200 MB.
- [ ] Add 150 words or less to `CLAUDE.md` and a `BUILD_PLAN.md` entry. Add `.superpowers/` to `.gitignore`. Commit.
