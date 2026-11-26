import json
from datetime import datetime, timedelta

import pytest

from agentic_os import call, cli, inbox

OPTS = {"A": "keep", "B": "rename"}
CREATED = datetime(2026, 11, 26, 8, 0)
NOON = datetime(2026, 11, 26, 14, 0)  # 6 h after CREATED


@pytest.fixture
def brain(tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_LEDGER_DIR", str(tmp_path / "ledger"))
    monkeypatch.setenv("KAI_INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setenv("KAI_CALL_DIR", str(tmp_path / "call"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "projects").mkdir()
    (tmp_path / "projects" / "deck.md").write_text("# deck\n**Status:** active\n")
    (tmp_path / "projects" / "videosearch.md").write_text("# EEN videosearch\n**Status:** work\n")
    return tmp_path


def free_env(**over):
    d = dict(room_open=lambda: False, mac_in_use=lambda: False, calendar_busy=lambda t: False)
    d.update(over)
    return call.Env(**d)


def big(brain, q="Keep the name?", now=CREATED):
    return inbox.add(brain, "deck", "decide", q, OPTS, default="A", now=now)


def small(brain, q, now=CREATED):
    return inbox.add(brain, "deck", "doubt", q, size="small", now=now)


def test_big_item_waits_two_hours(brain):
    big(brain)
    assert call.decide(brain, CREATED + timedelta(hours=1, minutes=59), free_env())["call"] is False
    out = call.decide(brain, CREATED + timedelta(hours=2), free_env())
    assert out["call"] is True and len(out["items"]) == 1


def test_nothing_call_worthy(brain):
    out = call.decide(brain, NOON, free_env())
    assert out == {"call": False, "reason": "nothing call-worthy", "items": []}


def test_small_doubts_need_three_over_24h(brain):
    for q in ("a?", "b?"):
        small(brain, q)
    later = CREATED + timedelta(hours=25)
    assert call.pick(brain, later) == []
    small(brain, "c?")
    assert len(call.pick(brain, later)) == 3
    assert call.pick(brain, CREATED + timedelta(hours=23)) == []


def test_build_doubt_rings_at_once_and_orders_first(brain):
    b = big(brain)
    d = inbox.add(brain, "deck", "doubt", "Which test file?", run="job1", now=NOON)
    got = call.pick(brain, NOON)
    assert [i["id"] for i in got] == [d, b]


def test_max_three_questions(brain):
    for n in range(5):
        big(brain, q=f"q{n}?")
    assert len(call.pick(brain, NOON)) == 3


def test_never_status_or_non_pending(brain):
    i = big(brain)
    inbox.answer(brain, i, "A", "room")
    assert call.pick(brain, NOON) == []


def test_een_item_never_picked(brain, monkeypatch):
    big(brain)
    monkeypatch.setattr(call.managers, "is_een", lambda root, p: True)
    assert call.pick(brain, NOON) == []


@pytest.mark.parametrize("hh,mm,quiet", [(0, 29, False), (0, 30, True), (3, 0, True),
                                          (7, 29, True), (7, 30, False)])
def test_quiet_hours_edges(brain, hh, mm, quiet):
    assert call.in_quiet_hours(datetime(2026, 11, 26, hh, mm)) is quiet


def test_fake_clock_one_am_no_ring(brain):
    big(brain, now=datetime(2026, 11, 25, 20, 0))
    out = call.decide(brain, datetime(2026, 11, 26, 1, 0), free_env())
    assert out["call"] is False and "quiet" in out["reason"]


def test_gap_and_daily_cap(brain):
    big(brain)
    call.record_call(brain, "answered", datetime(2026, 11, 26, 11, 0))
    assert "gap" in call.decide(brain, datetime(2026, 11, 26, 13, 59), free_env())["reason"]
    assert call.decide(brain, datetime(2026, 11, 26, 14, 0), free_env())["call"] is True
    call.record_call(brain, "answered", datetime(2026, 11, 26, 14, 0))
    out = call.decide(brain, datetime(2026, 11, 26, 20, 0), free_env())
    assert out["call"] is False and "2 calls" in out["reason"]
    # a new day resets the count
    assert call.decide(brain, datetime(2026, 11, 27, 9, 0), free_env())["call"] is True


def test_two_declines_end_the_day(brain):
    big(brain)
    call.record_call(brain, "declined", datetime(2026, 11, 26, 8, 0))
    call.record_call(brain, "missed", datetime(2026, 11, 26, 11, 30))
    out = call.decide(brain, datetime(2026, 11, 26, 15, 0), free_env())
    assert out["call"] is False


def test_decline_blocks_three_hours(brain):
    big(brain)
    call.record_call(brain, "declined", datetime(2026, 11, 26, 11, 0))
    assert call.decide(brain, datetime(2026, 11, 26, 13, 0), free_env())["call"] is False


@pytest.mark.parametrize("over,word", [
    ({"room_open": lambda: True}, "room"),
    ({"mac_in_use": lambda: True}, "Mac in use"),
    ({"calendar_busy": lambda t: True}, "calendar"),
])
def test_skip_rules(brain, over, word):
    big(brain)
    out = call.decide(brain, NOON, free_env(**over))
    assert out["call"] is False and word in out["reason"]


def test_failing_check_skips_the_call(brain):
    big(brain)

    def boom(t):
        raise RuntimeError("EventKit")

    out = call.decide(brain, NOON, free_env(calendar_busy=boom))
    assert out["call"] is False and "calendar" in out["reason"]


def test_corrupt_state_file_is_empty(brain, tmp_path):
    (tmp_path / "call").mkdir()
    for junk in ("null", '"x"', '{"calls": 5}', "not json"):
        (tmp_path / "call" / "calls.json").write_text(junk)
        assert call._calls(brain) == []


def test_cli_call_test_prints_json_and_writes_nothing(brain, tmp_path, monkeypatch, capsys):
    big(brain, now=datetime(2026, 11, 25, 20, 0))
    monkeypatch.setattr(cli, "brain_root", lambda: brain)
    assert cli.main(["call", "test", "--at", "2026-11-26T01:00:00"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["call"] is False and out["quiet_hours"] is True
    assert not (tmp_path / "call" / "calls.json").exists()
