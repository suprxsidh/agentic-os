from datetime import date

import pytest

from agentic_os import nudges
from agentic_os.brain import BrainStore

TODAY = date(2026, 11, 28)
DEADLINE = date(2026, 12, 31)


@pytest.fixture
def brain(tmp_path):
    BrainStore(tmp_path).ensure_files()
    return tmp_path


def _add(brain, **kw):
    args = dict(text="Plan a workout gameplan", deadline=DEADLINE, today=TODAY,
                category="personal", fuzzy="by new yrs", effort="M",
                first_step="List 3 goals", extra_tags=["fitness"])
    args.update(kw)
    return nudges.add(brain, **args)


def _tasks(brain, cat="personal"):
    return (brain / "tasks" / f"{cat}.md").read_text()


def test_add_writes_line_and_row(brain):
    nid, row = _add(brain)
    assert len(nid) == 4
    line = [l for l in _tasks(brain).splitlines() if l.startswith("- [")][0]
    assert line == f"- [ ] Plan a workout gameplan !2026-12-31 #fitness #nudge-{nid}"
    stored = nudges.get(brain, nid)
    assert stored["deadline"] == "2026-12-31"
    assert stored["state"] == "active"
    assert stored["sent"] == []
    assert stored["file"] == "personal"


def test_menu_bar_reader_sees_line_unchanged(brain):
    nid, _ = _add(brain)
    items = BrainStore(brain).list("personal")
    assert len(items) == 1
    task = items[0][2]
    assert task.due == DEADLINE
    assert f"nudge-{nid}" in task.tags


def test_ids_are_unique(brain):
    ids = {_add(brain)[0] for _ in range(30)}
    assert len(ids) == 30


def test_add_rejects_bad_input(brain):
    with pytest.raises(ValueError):
        _add(brain, category="nope")
    with pytest.raises(ValueError):
        _add(brain, effort="XL")


def test_id_from_tags():
    assert nudges.id_from_tags(["fitness", "nudge-a3f9"]) == "a3f9"
    assert nudges.id_from_tags(["fitness", "nudge-"]) is None
    assert nudges.id_from_tags([]) is None


def test_load_all_tolerates_bad_file(brain):
    (brain / "kai").mkdir()
    (brain / "kai" / "nudges.json").write_text("[1, 2]")
    assert nudges.load_all(brain) == {}
    (brain / "kai" / "nudges.json").write_text("not json")
    assert nudges.load_all(brain) == {}


def test_settings_defaults_and_override(brain):
    assert nudges.load_settings(brain)["max_per_day"] == 2
    (brain / "kai").mkdir(exist_ok=True)
    (brain / "kai" / "nudge_settings.json").write_text('{"max_per_day": 1}')
    s = nudges.load_settings(brain)
    assert s["max_per_day"] == 1
    assert s["day_start"] == "09:00"
    (brain / "kai" / "nudge_settings.json").write_text("garbage")
    assert nudges.load_settings(brain)["max_per_day"] == 2


def test_sync_no_change(brain):
    _add(brain)
    assert nudges.sync(brain) == []


def test_sync_done_line(brain):
    nid, _ = _add(brain)
    p = brain / "tasks" / "personal.md"
    p.write_text(p.read_text().replace("- [ ]", "- [x]"))
    changes = nudges.sync(brain)
    assert [(c.id, c.kind) for c in changes] == [(nid, "done")]
    assert nudges.get(brain, nid)["state"] == "done"
    assert nudges.sync(brain) == []


def test_sync_deleted_line_drops(brain):
    nid, _ = _add(brain)
    (brain / "tasks" / "personal.md").write_text("# Personal tasks\n\n")
    assert [(c.id, c.kind) for c in nudges.sync(brain)] == [(nid, "dropped")]
    assert nudges.get(brain, nid)["state"] == "dropped"


def test_sync_untagged_line_drops(brain):
    nid, _ = _add(brain)
    p = brain / "tasks" / "personal.md"
    p.write_text(p.read_text().replace(f" #nudge-{nid}", ""))
    assert nudges.sync(brain)[0].kind == "dropped"


def test_sync_new_date_replans(brain):
    nid, _ = _add(brain)
    p = brain / "tasks" / "personal.md"
    p.write_text(p.read_text().replace("2026-12-31", "2027-01-15"))
    changes = nudges.sync(brain)
    assert [(c.kind, c.detail) for c in changes] == [("replan", "2027-01-15")]
    row = nudges.get(brain, nid)
    assert row["deadline"] == "2027-01-15"
    assert row["state"] == "active"


def test_sync_removed_date_drops(brain):
    nid, _ = _add(brain)
    p = brain / "tasks" / "personal.md"
    p.write_text(p.read_text().replace(" !2026-12-31", ""))
    assert nudges.sync(brain)[0].kind == "dropped"


def test_sync_follows_moved_line(brain):
    nid, _ = _add(brain)
    src = brain / "tasks" / "personal.md"
    line = [l for l in src.read_text().splitlines() if l.startswith("- [")][0]
    src.write_text("# Personal tasks\n\n")
    work = brain / "tasks" / "freelance.md"
    work.write_text(work.read_text() + line + "\n")
    changes = nudges.sync(brain)
    assert [c.kind for c in changes] == ["moved"]
    assert nudges.get(brain, nid)["file"] == "freelance"
    assert nudges.get(brain, nid)["state"] == "active"


def test_sync_ignores_inactive_rows(brain):
    nid, _ = _add(brain)
    nudges.mark_done(brain, nid)
    (brain / "tasks" / "personal.md").write_text("# Personal tasks\n\n")
    assert nudges.sync(brain) == []
    assert nudges.get(brain, nid)["state"] == "done"


def test_mark_done_ticks_line(brain):
    nid, _ = _add(brain)
    nudges.mark_done(brain, nid)
    assert "- [x] Plan a workout gameplan" in _tasks(brain)
    assert nudges.get(brain, nid)["state"] == "done"


def test_mark_dropped_rewrites_line(brain):
    nid, _ = _add(brain)
    nudges.mark_dropped(brain, nid, TODAY)
    assert f"- [x] DROPPED (2026-11-28, not needed) Plan a workout gameplan" in _tasks(brain)
    assert nudges.get(brain, nid)["state"] == "dropped"
    # a second drop does not stack the prefix
    nudges.mark_dropped(brain, nid, TODAY)
    assert _tasks(brain).count("DROPPED") == 1


def test_sync_reads_hand_dropped_line(brain):
    nid, _ = _add(brain)
    p = brain / "tasks" / "personal.md"
    p.write_text(p.read_text().replace(
        "- [ ] Plan", "- [x] DROPPED (2026-11-29, not needed) Plan"))
    assert nudges.sync(brain)[0].kind == "dropped"


def test_record_sent_and_answers_reset_ignored(brain):
    nid, _ = _add(brain)
    nudges.record_sent(brain, nid, date(2026, 12, 1), "c1")
    nudges.record_sent(brain, nid, date(2026, 12, 3), "c2")
    nudges.record_sent(brain, nid, date(2026, 12, 5), "c3")
    # c1 and c2 unanswered, c3 newest is not counted
    assert nudges.count_ignored(brain, nid) == 2
    nudges.answer_card(brain, nid, "c3", "snooze", date(2026, 12, 5))
    row = nudges.get(brain, nid)
    assert row["ignored_run"] == 0
    assert row["sent"][2]["answer"] == "snooze"


def test_count_ignored_stops_at_answered(brain):
    nid, _ = _add(brain)
    for i, c in enumerate(["c1", "c2", "c3"]):
        nudges.record_sent(brain, nid, date(2026, 12, 1 + i), c)
    nudges.answer_card(brain, nid, "c2", "snooze", date(2026, 12, 2))
    nudges.record_sent(brain, nid, date(2026, 12, 8), "c4")
    # newest c4 skipped; c3 unanswered; c2 answered -> run of 1
    assert nudges.count_ignored(brain, nid) == 1


def test_snooze_far_from_deadline_is_one_day(brain):
    nid, _ = _add(brain)
    row = nudges.snooze(brain, nid, date(2026, 12, 10))
    assert row["snooze_until"] == "2026-12-11"
    assert row["snooze_hours"] == 0


def test_snooze_near_deadline_is_three_hours_same_day(brain):
    nid, _ = _add(brain)
    row = nudges.snooze(brain, nid, date(2026, 12, 29))
    assert row["snooze_until"] == "2026-12-29"
    assert row["snooze_hours"] == 3


def test_snooze_never_past_deadline(brain):
    nid, _ = _add(brain)
    row = nudges.snooze(brain, nid, DEADLINE)
    assert row["snooze_until"] == "2026-12-31"


def test_answer_done_and_drop(brain):
    nid, _ = _add(brain)
    nudges.record_sent(brain, nid, date(2026, 12, 1), "c1")
    nudges.answer_card(brain, nid, "c1", "done", date(2026, 12, 1))
    assert nudges.get(brain, nid)["state"] == "done"
    nid2, _ = _add(brain, text="Other job")
    nudges.record_sent(brain, nid2, date(2026, 12, 1), "d1")
    nudges.answer_card(brain, nid2, "d1", "drop", date(2026, 12, 1))
    assert nudges.get(brain, nid2)["state"] == "dropped"
    assert "DROPPED (2026-12-01, not needed) Other job" in _tasks(brain)


def test_answer_rejects_unknown(brain):
    nid, _ = _add(brain)
    with pytest.raises(ValueError):
        nudges.answer_card(brain, nid, "c1", "later", TODAY)
    with pytest.raises(KeyError):
        nudges.answer_card(brain, "zzzz", "c1", "done", TODAY)


def test_active_lists_only_active(brain):
    a, _ = _add(brain)
    b, _ = _add(brain, text="Second")
    nudges.mark_done(brain, b)
    assert list(nudges.active(brain)) == [a]
