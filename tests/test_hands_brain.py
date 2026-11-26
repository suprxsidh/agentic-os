"""Tests for Kai hands v3 block 2: plate, add_task, next_event, add_event.
Spec: docs/superpowers/specs/2026-11-18-kai-hands-v3-design.md

INTERFACE CONTRACT (the coder implements exactly this)

New module src/agentic_os/hands_brain.py. It must NOT import hands.py (brain, task_model, config,
hands_store, calendar_source, calendar_write are fine; import EventKit-backed modules lazily or
at top, but tests never call the real ones). Every handler takes one dict and returns a banner str.
Failures raise hands_store.HandsError.

Injection points (module attributes, tests replace them):
  CALENDAR_READER(start_date: date, days: int) -> list[CalendarEvent]
      default: calendar_source.fetch_events_range. May raise CalendarAccessDenied.
  EVENT_CREATOR(title: str, start: datetime, end: datetime) -> str
      default: calendar_write.create_event. May raise CalendarWriteDenied. Called positionally, once.
  NOW() -> datetime        naive local wall time.
Tasks: brain.BrainStore(brain_root()) where brain_root() follows env AGENTIC_BRAIN.

Calendar denied (CalendarAccessDenied or CalendarWriteDenied) -> message "Calendar access is off for Kai".
  plate: does not raise; its "Events:" line holds that message and the tasks still show.
  next_event, add_event: raise HandsError with that message.

plate(args: {}) -> str  two lines:
  "Tasks: <a>; <b>; ..."   up to 5 open tasks (not done) that are overdue first, then due today,
                           in file order inside each group (BrainStore.list order: personal, work,
                           freelance). Tasks without a due date or due later are left out. Only the
                           task text, no date. "Tasks: none" when empty.
  "Events: HH:MM Title; ..." up to 5 events of today (CALENDAR_READER(NOW().date(), 1)), sorted by start.
                           Only events with end > NOW(): finished ones drop, one in progress stays.
                           "Events: none" when empty.

add_task(args: {"text": str, "category": str, "due": str (optional "YYYY-MM-DD")}) -> str
  category must be exactly one of personal, work, freelance. text non-empty after strip, no control
  characters/newlines. due, if given, must parse with date.fromisoformat (past dates are fine).
  Any failure raises HandsError and writes nothing. Success appends exactly one line
  to_line(Task(text=text.strip(), due=due)) + "\n" to brain_root()/tasks/<category>.md via BrainStore
  (existing bytes untouched; missing files are created like BrainStore.ensure_files). Return starts
  with "Added:" and contains the text.

next_event(args: {"days": int}) -> str
  days 1..7 (bool rejected) else HandsError, reader not called. Reader called once with
  (NOW().date(), days). Keep events with start >= NOW(), sort by start, take 3. One line per event,
  joined by "\n", each f"{start:%a %H:%M} {title}". None: "No events in the next <days> days".

add_event(args: {"title": str, "start": str ISO naive date-time, "minutes": int}) -> str
  start must parse and be > NOW(); minutes 1..1440 (bool rejected); title non-empty, no control
  characters. EVENT_CREATOR(title.strip(), start, start + timedelta(minutes=minutes)) once.
  Return starts with "Added:" and contains the title. Any failure: creator not called.

Logs: no row in HANDS_LOG may hold task text, titles or event names (these handlers write none).

hands.py (edit, block 4): REGISTRY gains
  "plate": ({}, hands_brain.plate)
  "add_task": ({"text": (str, True), "category": (str, True), "due": (str, False)}, hands_brain.add_task)
  "next_event": ({"days": (int, True)}, hands_brain.next_event)
  "add_event": ({"title": (str, True), "start": (str, True), "minutes": (int, True)}, hands_brain.add_event)
"""
import ast
import json
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from agentic_os import hands, hands_tools
from agentic_os import hands_brain as hb
from agentic_os.brain import BrainStore
from agentic_os.calendar_source import CalendarAccessDenied
from agentic_os.calendar_types import CalendarEvent
from agentic_os.calendar_write import CalendarWriteDenied
from agentic_os.hands_store import HandsError
from agentic_os.task_model import Task, to_line

FAKE_NOW = datetime(2026, 11, 18, 10, 0, 0)
TODAY = date(2026, 11, 18)


def ev(title, h, m=0, day=18, cal="Home"):
    s = datetime(2026, 11, day, h, m)
    return CalendarEvent(title=title, start=s, end=s + timedelta(hours=1), calendar_name=cal)


@pytest.fixture(autouse=True)
def no_real_tools(monkeypatch):
    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(hb, "CALENDAR_READER", no_real)
    monkeypatch.setattr(hb, "EVENT_CREATOR", no_real)
    monkeypatch.setattr(hands_tools, "RUNNER", no_real)
    monkeypatch.setattr(subprocess, "run", no_real)
    monkeypatch.setattr(subprocess, "Popen", no_real)
    monkeypatch.setattr(hb, "NOW", lambda: FAKE_NOW)


def test_guard_blocks_real_calendar():
    with pytest.raises(AssertionError, match="real tool call"):
        hb.CALENDAR_READER(TODAY, 1)
    with pytest.raises(AssertionError, match="real tool call"):
        hb.EVENT_CREATOR("x", FAKE_NOW, FAKE_NOW)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    return tmp_path


class Cal:
    """Fake CALENDAR_READER and EVENT_CREATOR."""

    def __init__(self, events=None):
        self.events, self.reads, self.created, self.exc = events or [], [], [], None

    def read(self, start_date, days):
        self.reads.append((start_date, days))
        if self.exc:
            raise self.exc
        return list(self.events)

    def create(self, title, start, end):
        if self.exc:
            raise self.exc
        self.created.append((title, start, end))
        return f"created: {title}"


@pytest.fixture
def cal(env, monkeypatch):
    c = Cal()
    monkeypatch.setattr(hb, "CALENDAR_READER", c.read)
    monkeypatch.setattr(hb, "EVENT_CREATOR", c.create)
    return c


def tfile(env, cat="personal") -> Path:
    return env / "brain" / "tasks" / f"{cat}.md"


def seed(env, personal="", work="", freelance=""):
    BrainStore(env / "brain").ensure_files()
    for cat, body in (("personal", personal), ("work", work), ("freelance", freelance)):
        if body:
            p = tfile(env, cat)
            p.write_text(p.read_text() + body)


def test_module_does_not_import_hands():
    tree = ast.parse(Path(hb.__file__).read_text())
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            assert not (n.level >= 1 and n.module == "hands")
            assert not (n.module is None and any(a.name == "hands" for a in n.names))
            assert n.module != "agentic_os.hands"
        if isinstance(n, ast.Import):
            assert all(a.name != "agentic_os.hands" for a in n.names)


# ---- plate ----
def test_plate_lists_overdue_then_due_today_then_events(env, cal):
    seed(env,
         personal="- [ ] pay rent !2026-11-17\n- [ ] call dentist !2026-11-18\n- [ ] later thing !2026-12-01\n"
                  "- [ ] no date thing\n- [x] finished !2026-11-17\n",
         work="- [ ] send report !2026-11-10\n")
    cal.events = [ev("Review", 15), ev("Standup", 9, 30)]
    out = hb.plate({})
    assert out.splitlines() == ["Tasks: pay rent; send report; call dentist",
                                "Events: 09:30 Standup; 15:00 Review"]
    assert cal.reads == [(TODAY, 1)]


def test_plate_keeps_only_top_5_tasks_and_events(env, cal):
    seed(env, personal="".join(f"- [ ] task{i} !2026-11-1{i}\n" for i in range(1, 8)))
    cal.events = [ev(f"Meet{i}", 11 + i) for i in range(7)]
    lines = hb.plate({}).splitlines()
    assert lines[0] == "Tasks: task1; task2; task3; task4; task5"
    assert lines[1] == "Events: 11:00 Meet0; 12:00 Meet1; 13:00 Meet2; 14:00 Meet3; 15:00 Meet4"


def test_plate_drops_events_that_already_ended(env, cal):
    # FAKE_NOW is 10:00; ev() events last 1 hour
    cal.events = [ev("Gym", 7), ev("Call", 9), ev("Standup", 9, 30), ev("Review", 15)]
    assert hb.plate({}).splitlines()[1] == "Events: 09:30 Standup; 15:00 Review"


def test_plate_all_events_ended(env, cal):
    cal.events = [ev("Gym", 7), ev("Call", 8)]
    assert hb.plate({}).splitlines()[1] == "Events: none"


def test_plate_empty(env, cal):
    assert hb.plate({}).splitlines() == ["Tasks: none", "Events: none"]


def test_plate_calendar_denied_still_shows_tasks(env, cal):
    seed(env, personal="- [ ] pay rent !2026-11-17\n")
    cal.exc = CalendarAccessDenied()
    lines = hb.plate({}).splitlines()
    assert lines[0] == "Tasks: pay rent"
    assert lines[1] == "Events: Calendar access is off for Kai"


# ---- add_task ----
@pytest.mark.parametrize("cat", ["personal", "work", "freelance"])
def test_add_task_appends_one_line_in_brain_format(env, cat):
    seed(env, **{cat: "- [ ] existing !2026-12-01\n- [x] done one\n"})
    before = tfile(env, cat).read_text()
    out = hb.add_task({"text": "buy milk", "category": cat, "due": "2026-11-20"})
    after = tfile(env, cat).read_text()
    assert after == before + to_line(Task(text="buy milk", due=date(2026, 11, 20))) + "\n"
    assert after.splitlines()[-1] == "- [ ] buy milk !2026-11-20"
    assert after.startswith(before)
    assert out.startswith("Added:") and "buy milk" in out


def test_add_task_without_due_has_no_date(env):
    hb.add_task({"text": "water plants", "category": "personal"})
    assert tfile(env).read_text().splitlines()[-1] == "- [ ] water plants"


def test_add_task_line_round_trips_through_brain(env):
    hb.add_task({"text": "ship it", "category": "work", "due": "2026-11-30"})
    rows = BrainStore(env / "brain").list("work")
    assert [(c, t.text, t.due, t.done) for c, _, t in rows] == [("work", "ship it", date(2026, 11, 30), False)]


def test_add_task_strips_text(env):
    hb.add_task({"text": "  spaced out  ", "category": "personal"})
    assert tfile(env).read_text().splitlines()[-1] == "- [ ] spaced out"


def test_add_task_never_touches_other_category_files(env):
    seed(env, work="- [ ] w1\n", freelance="- [ ] f1\n")
    w, f = tfile(env, "work").read_text(), tfile(env, "freelance").read_text()
    hb.add_task({"text": "mine", "category": "personal"})
    assert (tfile(env, "work").read_text(), tfile(env, "freelance").read_text()) == (w, f)


def test_add_task_on_file_without_trailing_newline_keeps_old_lines(env):
    seed(env)
    tfile(env).write_text("# Personal tasks\n\n- [ ] old no newline")
    hb.add_task({"text": "new", "category": "personal"})
    assert tfile(env).read_text().splitlines() == ["# Personal tasks", "", "- [ ] old no newline", "- [ ] new"]


def test_add_task_creates_missing_files(env):
    hb.add_task({"text": "first", "category": "freelance"})
    assert tfile(env, "freelance").read_text() == "# Freelance tasks\n\n- [ ] first\n"


@pytest.mark.parametrize("cat", ["finance", "", "Personal", "../../evil", "personal.md", "all", "WORK"])
def test_add_task_rejects_bad_category(env, tmp_path, cat):
    with pytest.raises(HandsError):
        hb.add_task({"text": "x", "category": cat})
    assert not (env / "brain").exists() or not any(
        "x" == l[6:] for p in (env / "brain" / "tasks").glob("*.md") for l in p.read_text().splitlines())
    assert not (tmp_path / "evil.md").exists()


@pytest.mark.parametrize("due", ["tomorrow", "2026-13-01", "11/20/2026", "2026-11-20T10:00", "", "2026-2-3x"])
def test_add_task_rejects_bad_due_and_writes_nothing(env, due):
    seed(env)
    before = tfile(env).read_text()
    with pytest.raises(HandsError):
        hb.add_task({"text": "x", "category": "personal", "due": due})
    assert tfile(env).read_text() == before


@pytest.mark.parametrize("text", ["", "   ", "line one\nline two", "tab\there"])
def test_add_task_rejects_bad_text(env, text):
    seed(env)
    before = tfile(env).read_text()
    with pytest.raises(HandsError):
        hb.add_task({"text": text, "category": "personal"})
    assert tfile(env).read_text() == before


def test_add_task_accepts_past_due(env):
    hb.add_task({"text": "late", "category": "personal", "due": "2020-01-01"})
    assert tfile(env).read_text().splitlines()[-1] == "- [ ] late !2020-01-01"


# ---- next_event ----
def test_next_event_returns_next_three_sorted_after_now(env, cal):
    cal.events = [ev("Later", 16), ev("Past", 8), ev("Soon", 11), ev("Tomorrow", 9, day=19), ev("Evening", 19)]
    out = hb.next_event({"days": 3})
    assert out.splitlines() == ["Wed 11:00 Soon", "Wed 16:00 Later", "Wed 19:00 Evening",
                                "and 1 more"]  # the 4th event is counted, not shown
    assert cal.reads == [(TODAY, 3)]
    assert "Past" not in out and "Tomorrow" not in out


def test_next_event_fewer_than_three(env, cal):
    cal.events = [ev("Only", 12)]
    assert hb.next_event({"days": 1}).splitlines() == ["Wed 12:00 Only"]


def test_next_event_none(env, cal):
    assert hb.next_event({"days": 7}) == "No events in the next 7 days"


@pytest.mark.parametrize("days", [1, 7])
def test_next_event_days_bounds_ok(env, cal, days):
    hb.next_event({"days": days})
    assert cal.reads == [(TODAY, days)]


@pytest.mark.parametrize("days", [0, 8, -1, 30, True])
def test_next_event_rejects_days_out_of_range(env, cal, days):
    with pytest.raises(HandsError):
        hb.next_event({"days": days})
    assert cal.reads == []


@pytest.mark.parametrize("exc", [CalendarAccessDenied(), CalendarWriteDenied()])
def test_next_event_calendar_denied(env, cal, exc):
    cal.exc = exc
    with pytest.raises(HandsError, match="Calendar access is off for Kai"):
        hb.next_event({"days": 2})


# ---- add_event ----
def test_add_event_creates_once_with_end_from_minutes(env, cal):
    out = hb.add_event({"title": "  Dentist ", "start": "2026-11-20T15:30:00", "minutes": 45})
    assert cal.created == [("Dentist", datetime(2026, 11, 20, 15, 30), datetime(2026, 11, 20, 16, 15))]
    assert out.startswith("Added:") and "Dentist" in out


@pytest.mark.parametrize("minutes", [1, 1440])
def test_add_event_minutes_bounds_ok(env, cal, minutes):
    hb.add_event({"title": "x", "start": "2026-11-20T15:00:00", "minutes": minutes})
    assert cal.created[0][2] - cal.created[0][1] == timedelta(minutes=minutes)


@pytest.mark.parametrize("minutes", [0, -5, 1441, 100000, True])
def test_add_event_minutes_out_of_range(env, cal, minutes):
    with pytest.raises(HandsError):
        hb.add_event({"title": "x", "start": "2026-11-20T15:00:00", "minutes": minutes})
    assert cal.created == []


@pytest.mark.parametrize("start", ["2026-11-18T10:00:00", "2026-11-18T09:59:59", "2025-01-01T09:00:00",
                                   "tomorrow", "", "2026-13-40T10:00:00"])
def test_add_event_refuses_past_equal_or_bad_start(env, cal, start):
    with pytest.raises(HandsError):
        hb.add_event({"title": "x", "start": start, "minutes": 30})
    assert cal.created == []


@pytest.mark.parametrize("title", ["", "   ", "a\nb"])
def test_add_event_rejects_bad_title(env, cal, title):
    with pytest.raises(HandsError):
        hb.add_event({"title": title, "start": "2026-11-20T15:00:00", "minutes": 30})
    assert cal.created == []


@pytest.mark.parametrize("exc", [CalendarAccessDenied(), CalendarWriteDenied()])
def test_add_event_calendar_denied(env, cal, exc):
    cal.exc = exc
    with pytest.raises(HandsError, match="Calendar access is off for Kai"):
        hb.add_event({"title": "x", "start": "2026-11-20T15:00:00", "minutes": 30})


# ---- logs ----
def test_no_log_row_holds_task_or_event_text(env, cal):
    cal.events = [ev("SECRETEVENT", 12)]
    hb.add_task({"text": "SECRETTASK", "category": "personal"})
    hb.plate({})
    hb.next_event({"days": 1})
    hb.add_event({"title": "SECRETTITLE", "start": "2026-11-20T15:00:00", "minutes": 30})
    log = env / "hands_log.jsonl"
    if log.exists():
        assert "SECRET" not in log.read_text()


# ---- registry ----
def test_registry_has_new_tools_with_schemas():
    want = {
        "plate": {},
        "add_task": {"text": (str, True), "category": (str, True), "due": (str, False)},
        "next_event": {"days": (int, True)},
        "add_event": {"title": (str, True), "start": (str, True), "minutes": (int, True)},
    }
    for name, schema in want.items():
        assert hands.REGISTRY[name][0] == schema
        assert callable(hands.REGISTRY[name][1])


def test_parse_reply_accepts_new_brain_steps():
    steps = [{"tool": "plate", "args": {}},
             {"tool": "add_task", "args": {"text": "x", "category": "work"}},
             {"tool": "next_event", "args": {"days": 2}},
             {"tool": "add_event", "args": {"title": "x", "start": "2026-12-01T09:00:00", "minutes": 30}}]
    out = hands.parse_reply(json.dumps({"steps": steps, "say": "", "actions_heard": 4}))
    assert [s["tool"] for s in out["steps"]] == ["plate", "add_task", "next_event", "add_event"]


def test_plate_shortens_long_tasks(env, cal):
    seed(env, personal=f"- [ ] {'long ' * 60}!2026-11-17\n")
    first = hb.plate({}).splitlines()[0]
    assert len(first) < 90 and first.endswith("…")


def test_note_to_kai_appends_one_dated_line(env, cal):
    assert hb.note_to_kai({"text": "microphone sensitivity needs to go up"}) == "Noted for Kai"
    hb.note_to_kai({"text": "second   note"})
    lines = (env / "brain" / "kai" / "notes_to_kai.md").read_text().splitlines()
    assert len(lines) == 2 and lines[0].startswith("- ") and lines[1].endswith("second note")


def test_note_to_kai_rejects_empty_and_control_characters(env):
    for bad in ("", "   ", "a\x07b", None):
        with pytest.raises(HandsError):
            hb.note_to_kai({"text": bad})
