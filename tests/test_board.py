from datetime import date, datetime

from agentic_os.board import BoardModel, TimelineEntry, build_board
from agentic_os.brain import BrainStore
from agentic_os.calendar_types import CalendarEvent

TODAY = date(2026, 7, 6)


def _dt(h, m=0):
    return datetime(2026, 7, 6, h, m)


def _event(title, start_h, end_h, cal="Work"):
    return CalendarEvent(
        title=title, start=_dt(start_h), end=_dt(end_h), calendar_name=cal
    )


def _store(tmp_path):
    store = BrainStore(tmp_path / "brain")
    store.ensure_files()
    return store


def test_empty_day_is_one_free_block_over_default_span(tmp_path):
    model = build_board(_store(tmp_path), tmp_path / "brain", [], TODAY)
    assert model.span_start == _dt(8)
    assert model.span_end == _dt(20)
    assert [e.kind for e in model.timeline] == ["free"]
    assert model.timeline[0].start == _dt(8)
    assert model.timeline[0].end == _dt(20)


def test_events_produce_gaps_before_between_after(tmp_path):
    events = [_event("standup", 9, 10), _event("review", 15, 16)]
    model = build_board(_store(tmp_path), tmp_path / "brain", events, TODAY)
    kinds = [(e.kind, e.start.hour, e.end.hour) for e in model.timeline]
    assert kinds == [
        ("free", 8, 9),
        ("event", 9, 10),
        ("free", 10, 15),
        ("event", 15, 16),
        ("free", 16, 20),
    ]


def test_back_to_back_events_have_no_zero_length_gap(tmp_path):
    events = [_event("a", 9, 10), _event("b", 10, 11)]
    model = build_board(_store(tmp_path), tmp_path / "brain", events, TODAY)
    kinds = [e.kind for e in model.timeline]
    assert kinds == ["free", "event", "event", "free"]


def test_overlapping_events_both_listed_gap_resumes_after_latest_end(tmp_path):
    events = [_event("long", 9, 12), _event("inside", 10, 11)]
    model = build_board(_store(tmp_path), tmp_path / "brain", events, TODAY)
    kinds = [(e.kind, e.start.hour, e.end.hour) for e in model.timeline]
    assert kinds == [
        ("free", 8, 9),
        ("event", 9, 12),
        ("event", 10, 11),
        ("free", 12, 20),
    ]


def test_event_outside_span_stretches_span(tmp_path):
    events = [_event("early", 7, 8), _event("late", 20, 22)]
    model = build_board(_store(tmp_path), tmp_path / "brain", events, TODAY)
    assert model.span_start == _dt(7)
    assert model.span_end == _dt(22)
    assert model.timeline[0].kind == "event"
    assert model.timeline[-1].kind == "event"


def test_events_sorted_by_start(tmp_path):
    events = [_event("later", 14, 15), _event("earlier", 9, 10)]
    model = build_board(_store(tmp_path), tmp_path / "brain", events, TODAY)
    event_titles = [e.title for e in model.timeline if e.kind == "event"]
    assert event_titles == ["earlier", "later"]


def test_task_groups_split_overdue_and_due_today(tmp_path):
    store = _store(tmp_path)
    from agentic_os.task_model import Task

    store.add(Task(text="old thing", due=date(2026, 7, 1)), "work")
    store.add(Task(text="today thing", due=TODAY), "personal")
    store.add(Task(text="future thing", due=date(2026, 8, 1)), "personal")
    model = build_board(store, tmp_path / "brain", [], TODAY)
    assert [t.text for _, _, t in model.overdue] == ["old thing"]
    assert [t.text for _, _, t in model.due_today] == ["today thing"]


def test_calendar_error_flag_passthrough(tmp_path):
    model = build_board(
        _store(tmp_path), tmp_path / "brain", [], TODAY, calendar_error=True
    )
    assert model.calendar_error is True


def test_upcoming_bucket_next_seven_days_sorted(tmp_path):
    store = _store(tmp_path)
    from agentic_os.task_model import Task

    store.add(Task(text="later in week", due=date(2026, 7, 10)), "work")
    store.add(Task(text="tomorrow thing", due=date(2026, 7, 7)), "personal")
    store.add(Task(text="beyond window", due=date(2026, 8, 1)), "personal")
    store.add(Task(text="undated thing", due=None), "work")
    store.add(Task(text="today thing", due=TODAY), "personal")
    model = build_board(store, tmp_path / "brain", [], TODAY)
    assert [t.text for _, _, t in model.upcoming] == ["tomorrow thing", "later in week"]


def test_project_actions_carry_display_title(tmp_path):
    projects = tmp_path / "brain" / "projects"
    projects.mkdir(parents=True)
    (projects / "agentic-os.md").write_text(
        "# 🚀 Agentic OS\n\n## Next 3 actions\n1. Merge the PR\n"
    )
    model = build_board(_store(tmp_path), tmp_path / "brain", [], TODAY)
    assert model.project_actions == [("agentic-os", "🚀 Agentic OS", ["Merge the PR"])]


def test_hidden_project_excluded_from_project_actions_but_kept_in_roster(tmp_path):
    projects = tmp_path / "brain" / "projects"
    projects.mkdir(parents=True)
    (projects / "agentic-os.md").write_text("# Agentic OS\n\n## Next 3 actions\n1. Ship it\n")
    (projects / "boardom.md").write_text("# Boardom\n\n## Next 3 actions\n1. Revive it\n")
    model = build_board(
        _store(tmp_path), tmp_path / "brain", [], TODAY,
        hidden_projects=frozenset({"boardom"}),
    )
    assert [stem for stem, _t, _a in model.project_actions] == ["agentic-os"]
    assert sorted(model.all_projects) == [
        ("agentic-os", "Agentic OS", False),
        ("boardom", "Boardom", True),
    ]


def test_week_strip_labels_and_counts_next_seven_days(tmp_path):
    from agentic_os.calendar_types import CalendarEvent

    week_events = [
        _event("standup", 9, 10),  # today
        CalendarEvent(
            title="dentist", start=datetime(2026, 7, 7, 14), end=datetime(2026, 7, 7, 15),
            calendar_name="Personal",
        ),
    ]
    model = build_board(
        _store(tmp_path), tmp_path / "brain", [], TODAY, week_events=week_events,
    )
    assert [(w.label, w.event_count) for w in model.week] == [
        ("Today", 1), ("Tmrw", 1), ("Wed", 0), ("Thu", 0),
        ("Fri", 0), ("Sat", 0), ("Sun", 0),
    ]
    assert model.week[0].date == TODAY


def test_week_strip_empty_when_no_range_fetched(tmp_path):
    model = build_board(_store(tmp_path), tmp_path / "brain", [], TODAY)
    assert [w.event_count for w in model.week] == [0] * 7
    assert model.tomorrow_peek == "free all day"


def test_tomorrow_peek_single_event(tmp_path):
    from agentic_os.calendar_types import CalendarEvent

    week_events = [
        CalendarEvent(
            title="1:1 with manager", start=datetime(2026, 7, 7, 11), end=datetime(2026, 7, 7, 11, 30),
            calendar_name="Work",
        ),
    ]
    model = build_board(_store(tmp_path), tmp_path / "brain", [], TODAY, week_events=week_events)
    assert model.tomorrow_peek == "1 event — 1:1 with manager at 11:00"


def test_tomorrow_peek_multiple_events_names_first(tmp_path):
    from agentic_os.calendar_types import CalendarEvent

    week_events = [
        CalendarEvent(
            title="second", start=datetime(2026, 7, 7, 15), end=datetime(2026, 7, 7, 16),
            calendar_name="Work",
        ),
        CalendarEvent(
            title="first", start=datetime(2026, 7, 7, 9), end=datetime(2026, 7, 7, 10),
            calendar_name="Work",
        ),
    ]
    model = build_board(_store(tmp_path), tmp_path / "brain", [], TODAY, week_events=week_events)
    assert model.tomorrow_peek == "2 events — first: first at 09:00"


def test_week_error_flag_passthrough(tmp_path):
    model = build_board(_store(tmp_path), tmp_path / "brain", [], TODAY, week_error=True)
    assert model.week_error is True
