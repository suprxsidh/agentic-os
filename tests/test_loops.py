from datetime import date

import pytest

from agentic_os.loops import (
    Loop, mark_surfaced, mute_loop, pick_for_brief, read_loops, sync_open_loops, write_loops,
)


def test_roundtrip(tmp_path):
    loops = [
        Loop("proj-vyoma", "vyoma blocked on API schema", surfaced=date(2026, 7, 10), count=2),
        Loop("creds-rotation", "rotate creds", status="muted"),
        Loop("board-smoke", "finish board smoke", status="done"),
    ]
    write_loops(tmp_path, loops)
    assert read_loops(tmp_path) == loops


def test_read_missing_file_is_empty(tmp_path):
    assert read_loops(tmp_path) == []


def test_read_tolerates_hand_added_line(tmp_path):
    (tmp_path / "kai").mkdir(parents=True)
    (tmp_path / "kai" / "loops.md").write_text("- [ ] call the bank | key=call-bank\n")
    loops = read_loops(tmp_path)
    assert loops == [Loop("call-bank", "call the bank")]


def test_sync_upserts_but_never_resurrects(tmp_path):
    write_loops(tmp_path, [Loop("a", "old text"), Loop("b", "muted thing", status="muted")])
    sync_open_loops(tmp_path, [("a", "new text"), ("b", "muted thing"), ("c", "brand new")])
    loops = {l.key: l for l in read_loops(tmp_path)}
    assert loops["a"].text == "new text"
    assert loops["b"].status == "muted"
    assert loops["c"].status == "open"


def test_mute_by_fragment(tmp_path):
    write_loops(tmp_path, [Loop("proj-vyoma", "vyoma blocked on API schema")])
    assert mute_loop(tmp_path, "vyoma") == "vyoma blocked on API schema"
    assert read_loops(tmp_path)[0].status == "muted"


def test_mute_by_key_only(tmp_path):
    write_loops(tmp_path, [Loop("creds-rotation", "rotate creds")])
    assert mute_loop(tmp_path, "creds-rotation") == "rotate creds"
    assert read_loops(tmp_path)[0].status == "muted"


def test_mute_ambiguous_or_missing_raises(tmp_path):
    write_loops(tmp_path, [Loop("a", "vyoma api"), Loop("b", "vyoma docs")])
    with pytest.raises(ValueError):
        mute_loop(tmp_path, "vyoma")
    with pytest.raises(ValueError):
        mute_loop(tmp_path, "nonexistent")


def test_rotation_prefers_never_and_least_recently_surfaced(tmp_path):
    loops = [
        Loop("fresh", "never surfaced"),
        Loop("old", "surfaced long ago", surfaced=date(2026, 7, 1)),
        Loop("recent", "surfaced yesterday", surfaced=date(2026, 7, 11)),
        Loop("muted", "should never appear", status="muted"),
    ]
    picked = pick_for_brief(loops, scores={"recent": 99.0}, k=2)
    assert [l.key for l in picked] == ["fresh", "old"]  # recency of surfacing beats score


def test_rotation_score_breaks_ties(tmp_path):
    loops = [Loop("lo", "low score"), Loop("hi", "high score")]
    picked = pick_for_brief(loops, scores={"hi": 5.0, "lo": 1.0}, k=1)
    assert picked[0].key == "hi"


def test_mark_surfaced(tmp_path):
    write_loops(tmp_path, [Loop("a", "thing", count=1)])
    mark_surfaced(tmp_path, ["a"], date(2026, 7, 12))
    loop = read_loops(tmp_path)[0]
    assert loop.surfaced == date(2026, 7, 12) and loop.count == 2


def test_until_roundtrips(tmp_path):
    loops = [Loop("a", "has deadline", until=date(2026, 7, 31), count=1, surfaced=date(2026, 7, 1))]
    write_loops(tmp_path, loops)
    assert read_loops(tmp_path) == loops


def test_expire_closes_only_open_loops_past_deadline(tmp_path):
    from agentic_os.loops import expire_loops
    write_loops(tmp_path, [
        Loop("past", "old", until=date(2026, 7, 31)),
        Loop("today", "due today", until=date(2026, 10, 14)),
        Loop("future", "later", until=date(2026, 12, 1)),
        Loop("none", "no deadline"),
        Loop("muted-past", "muted", status="muted", until=date(2026, 7, 31)),
    ])
    assert expire_loops(tmp_path, date(2026, 10, 14)) == ["past"]
    by = {l.key: l.status for l in read_loops(tmp_path)}
    assert by == {"past": "done", "today": "open", "future": "open", "none": "open", "muted-past": "muted"}


def test_expired_loop_is_not_picked_for_brief(tmp_path):
    from agentic_os.loops import expire_loops
    write_loops(tmp_path, [Loop("past", "old", until=date(2026, 7, 31)), Loop("ok", "fine")])
    expire_loops(tmp_path, date(2026, 10, 14))
    assert [l.key for l in pick_for_brief(read_loops(tmp_path), {})] == ["ok"]


def test_expire_without_loops_file_is_noop(tmp_path):
    from agentic_os.loops import expire_loops
    assert expire_loops(tmp_path, date(2026, 10, 14)) == []
