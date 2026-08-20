from datetime import date

from agentic_os.brain import BrainStore
from agentic_os.context_pack import build_context_pack
from agentic_os.task_model import Task

TODAY = date(2026, 7, 4)


def test_context_pack_includes_plate_render(tmp_path):
    store = BrainStore(tmp_path)
    store.add(Task(text="renew license", due=TODAY), "personal")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="hello")
    assert "What's on your plate" in pack
    assert "renew license" in pack


def test_context_pack_greps_matching_brain_notes(tmp_path):
    store = BrainStore(tmp_path)
    (tmp_path / "notes.md").write_text("Remember: the wifi password is on the router sticker.\n")
    pack = build_context_pack(
        store, tmp_path, events=[], today=TODAY, message="what's the wifi password?"
    )
    assert "Relevant notes" in pack
    assert "wifi password" in pack


def test_context_pack_ignores_short_words_as_keywords(tmp_path):
    store = BrainStore(tmp_path)
    (tmp_path / "notes.md").write_text("a a a the the\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="a the")
    assert "Relevant notes" not in pack


def test_context_pack_caps_grep_hits(tmp_path):
    store = BrainStore(tmp_path)
    lines = "\n".join(f"lunchbox item {i}" for i in range(25))
    (tmp_path / "notes.md").write_text(lines + "\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="lunchbox")
    assert pack.count("lunchbox item") == 20


def test_context_pack_skips_git_directory(tmp_path):
    store = BrainStore(tmp_path)
    git_dir = tmp_path / ".git" / "refs"
    git_dir.mkdir(parents=True)
    (git_dir / "weird.md").write_text("lunchbox secret\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="lunchbox")
    assert "Relevant notes" not in pack


def test_context_pack_survives_malformed_utf8_note(tmp_path):
    store = BrainStore(tmp_path)
    (tmp_path / "notes.md").write_text("lunchbox item ok\n")
    (tmp_path / "bad.md").write_bytes(b"lunchbox garbled \xff\xfe bytes\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="lunchbox")
    assert "Relevant notes" in pack
    assert "lunchbox item ok" in pack


def test_context_pack_strips_punctuation_before_length_check(tmp_path):
    store = BrainStore(tmp_path)
    (tmp_path / "notes.md").write_text("yes this is on my mind\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="yes!")
    assert "Relevant notes" not in pack


def test_context_pack_upcoming_events_section(tmp_path):
    from datetime import datetime

    from agentic_os.calendar_types import CalendarEvent

    store = BrainStore(tmp_path)
    upcoming = [
        CalendarEvent("B1 smoke", datetime(2026, 7, 5, 15), datetime(2026, 7, 5, 16), "Personal"),
        CalendarEvent("Standup", datetime(2026, 7, 6, 9, 30), datetime(2026, 7, 6, 10), "Work"),
    ]
    pack = build_context_pack(
        store, tmp_path, events=[], today=TODAY, message="hello", upcoming=upcoming
    )
    assert "Upcoming events" in pack
    assert "2026-07-05 Sun 15:00-16:00 B1 smoke (Personal)" in pack
    assert "2026-07-06 Mon 09:30-10:00 Standup (Work)" in pack


def test_context_pack_no_upcoming_section_when_absent(tmp_path):
    store = BrainStore(tmp_path)
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="hello")
    assert "Upcoming events" not in pack
    pack2 = build_context_pack(
        store, tmp_path, events=[], today=TODAY, message="hello", upcoming=[]
    )
    assert "Upcoming events" not in pack2


def test_context_pack_lists_open_loops(tmp_path):
    from agentic_os.loops import Loop, write_loops

    write_loops(tmp_path, [
        Loop("proj-vyoma", "vyoma blocked on API schema", "open"),
        Loop("proj-blue-ocean", "blue ocean waiting for Q4", "open"),
        Loop("proj-done", "this was done", "done"),
    ])
    store = BrainStore(tmp_path)
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="hello")
    assert "Open loops" in pack
    assert "vyoma blocked" in pack
    assert "blue ocean" in pack
    assert "proj-done" not in pack


def test_context_pack_excludes_muted_loops_from_grep(tmp_path):
    from agentic_os.loops import Loop, write_loops

    write_loops(tmp_path, [
        Loop("proj-vyoma", "vyoma blocked on api schema details", "muted"),
    ])
    store = BrainStore(tmp_path)
    # Message contains keyword from the muted loop
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="vyoma")
    # Muted loop's text must not appear in "Relevant notes" section via grep
    # (kai/loops.md must be excluded from _grep_brain)
    assert "vyoma blocked on api schema details" not in pack


def _write_journal(brain_root, name, text):
    d = brain_root / "kai" / "journal"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(text)


def test_context_pack_includes_recent_journal(tmp_path):
    _write_journal(
        tmp_path, "2026-07-14.md", "# 2026-07-14 (Tuesday)\n- he said vyoma ships this week\n"
    )
    pack = build_context_pack(BrainStore(tmp_path), tmp_path, events=[], today=TODAY, message="hello there")
    assert "Recent journal" in pack
    assert "2026-07-14 (Tuesday)" in pack
    assert "he said vyoma ships this week" in pack


def test_context_pack_journal_keeps_only_newest_three_days(tmp_path):
    for day in ("2026-07-10", "2026-07-11", "2026-07-12", "2026-07-13"):
        _write_journal(tmp_path, f"{day}.md", f"# {day}\n- entry for {day}\n")
    pack = build_context_pack(BrainStore(tmp_path), tmp_path, events=[], today=TODAY, message="hello there")
    assert "entry for 2026-07-10" not in pack
    assert all(f"entry for {d}" in pack for d in ("2026-07-11", "2026-07-12", "2026-07-13"))


def test_context_pack_journal_char_cap_prefers_newest(tmp_path):
    _write_journal(tmp_path, "2026-07-12.md", "# 2026-07-12\n" + "- old filler line\n" * 200)
    _write_journal(tmp_path, "2026-07-13.md", "# 2026-07-13\n- newest important line\n")
    pack = build_context_pack(BrainStore(tmp_path), tmp_path, events=[], today=TODAY, message="hello there")
    assert "newest important line" in pack
    assert "old filler line" not in pack  # 200 lines blow the cap; whole old file dropped


def test_context_pack_grep_skips_journal_files(tmp_path):
    _write_journal(tmp_path, "2026-07-13.md", "# 2026-07-13\n- gravbox needs a demo\n")
    pack = build_context_pack(
        BrainStore(tmp_path), tmp_path, events=[], today=TODAY, message="tell me about gravbox"
    )
    # the journal line appears once (journal section), not again as a grep hit
    assert pack.count("gravbox needs a demo") == 1


def test_context_pack_grep_skips_session_files(tmp_path):
    from agentic_os.sessions import append_exchange

    append_exchange(tmp_path, TODAY, "what about gravbox?", "gravbox needs a demo")
    pack = build_context_pack(
        BrainStore(tmp_path), tmp_path, events=[], today=TODAY, message="tell me about gravbox"
    )
    assert "Relevant notes" not in pack


def test_context_pack_events_grouped_by_sphere_with_headers(tmp_path):
    from datetime import datetime

    from agentic_os.calendar_types import CalendarEvent

    store = BrainStore(tmp_path)
    upcoming = [
        CalendarEvent("Standup", datetime(2026, 7, 6, 9, 30), datetime(2026, 7, 6, 10), "Work"),
        CalendarEvent("GN5008", datetime(2026, 7, 7, 9), datetime(2026, 7, 7, 10), "University"),
        CalendarEvent("Dentist", datetime(2026, 7, 8, 15), datetime(2026, 7, 8, 16), "Personal"),
    ]
    pack = build_context_pack(
        store, tmp_path, events=[], today=TODAY, message="hello", upcoming=upcoming
    )
    assert "### Work" in pack
    assert "### University" in pack
    assert "### Personal" in pack
    # each event still appears in the exact same line format as before
    work_idx = pack.index("### Work")
    university_idx = pack.index("### University")
    personal_idx = pack.index("### Personal")
    assert work_idx < pack.index("Standup")
    assert university_idx < pack.index("GN5008") and pack.index("Standup") < university_idx
    assert personal_idx < pack.index("Dentist")


def test_context_pack_loops_grouped_by_sphere(tmp_path):
    from agentic_os.loops import Loop, write_loops

    write_loops(tmp_path, [
        Loop("proj-een", "een release blocked on QA", "open"),
        Loop("proj-vyoma", "vyoma waiting on API schema", "open"),
    ])
    store = BrainStore(tmp_path)
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="hello")
    assert "Open loops" in pack
    assert "### Work" in pack
    assert "### Personal" in pack
    assert "een release blocked" in pack
    assert "vyoma waiting" in pack


def test_context_pack_tasks_grouped_by_sphere(tmp_path):
    from agentic_os.task_model import Task

    store = BrainStore(tmp_path)
    store.add(Task(text="renew license", due=None), "personal")
    store.add(Task(text="ship report", due=None), "work")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="hello")
    assert "Tasks by sphere" in pack
    assert "### Work" in pack
    assert "### Personal" in pack
    assert "ship report" in pack
    assert "renew license" in pack


def test_context_pack_no_tasks_by_sphere_section_when_no_open_tasks(tmp_path):
    store = BrainStore(tmp_path)
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="hello")
    assert "Tasks by sphere" not in pack
