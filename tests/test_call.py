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


# ---- live call (block B5) ---------------------------------------------------------
class FakeProc:
    def __init__(self):
        self.stopped = False

    def terminate(self):
        self.stopped = True


def open_call(brain, ids, now=NOON):
    procs = []

    def spawn(argv):
        procs.append((argv, FakeProc()))
        return procs[-1][1]

    info = call.start_session(brain, ids, now, spawner=spawn)
    return info["call"], procs


def calls_rows(brain, tmp_path):
    return json.loads((tmp_path / "call" / "calls.json").read_text())["calls"]


def test_start_keeps_mac_awake_and_end_releases_it(brain):
    i = big(brain)
    cid, procs = open_call(brain, [i])
    assert procs[0][0][:2] == ["/usr/bin/caffeinate", "-i"]
    assert call.turn(brain, cid, "keep", now=NOON)["end"] is True
    assert procs[0][1].stopped is True


def test_first_turn_asks_first_question_and_writes_nothing(brain, tmp_path):
    i = big(brain, q="Should the anime app keep its name?")
    cid, _ = open_call(brain, [i])
    out = call.turn(brain, cid, first=True, now=NOON)
    assert out == {"say": "Should the anime app keep its name?", "end": False, "call": cid}
    assert inbox.get(brain, i)["status"] == "pending"


def test_option_label_answers_item_and_says_bye(brain, tmp_path):
    i = big(brain)
    cid, _ = open_call(brain, [i])
    out = call.turn(brain, cid, "yes, keep it please", now=NOON, judge=lambda t: False)
    assert out["end"] is True and out["say"] == "Got it. That's all. Bye."
    it = inbox.get(brain, i)
    assert it["status"] == "answered" and it["answer"] == "A" and it["answered_via"] == "call"
    assert calls_rows(brain, tmp_path)[-1]["outcome"] == "answered"
    assert not (tmp_path / "call" / "call_session.json").exists()


def test_two_options_in_one_answer_asks_again(brain):
    i = big(brain)
    cid, _ = open_call(brain, [i])
    out = call.turn(brain, cid, "keep or rename, not sure", now=NOON, judge=lambda t: False)
    assert out["end"] is False and out["say"].startswith("Sorry, which one?")
    assert inbox.get(brain, i)["status"] == "pending"


def test_first_turn_without_id_adopts_open_session_and_returns_id(brain):
    i = big(brain, q="Keep the name?")
    cid, _ = open_call(brain, [i])
    out = call.turn(brain, "", first=True, now=NOON)
    assert out == {"say": "Keep the name?", "end": False, "call": cid}
    # only the first turn may omit the id
    assert call.turn(brain, "", "yes", now=NOON)["say"] == call.LOST


def test_second_question_follows_the_first(brain):
    a = big(brain, q="First?")
    b = big(brain, q="Second?")
    cid, _ = open_call(brain, [a, b])
    out = call.turn(brain, cid, "rename", now=NOON, judge=lambda t: False)
    assert out == {"say": "Got it. Second?", "end": False, "call": cid}


def test_end_call_judge_hangs_up_and_item_stays_open(brain, tmp_path):
    i = big(brain)
    cid, procs = open_call(brain, [i])
    out = call.turn(brain, cid, "I have to go now", now=NOON, judge=lambda t: True)
    assert out["end"] is True and out["say"] == call.BYE
    assert inbox.get(brain, i)["status"] == "pending"
    assert calls_rows(brain, tmp_path)[-1]["outcome"] == "ended"
    assert procs[0][1].stopped is True


def test_end_words_never_saved_as_a_doubt_answer(brain):
    i = small(brain, "Name for the app?")
    cid, _ = open_call(brain, [i])
    call.turn(brain, cid, "that is all thanks", now=NOON, judge=lambda t: True)
    assert inbox.get(brain, i)["status"] == "pending"


def test_free_text_answers_a_doubt(brain):
    i = small(brain, "Name for the app?")
    cid, _ = open_call(brain, [i])
    out = call.turn(brain, cid, "call it Otaku", now=NOON, judge=lambda t: False)
    assert out["end"] is True
    assert inbox.get(brain, i)["answer"] == "call it Otaku"


def test_silence_twice_ends(brain):
    i = big(brain)
    cid, _ = open_call(brain, [i])
    assert call.turn(brain, cid, "", now=NOON)["end"] is False
    out = call.turn(brain, cid, None, now=NOON)
    assert out["end"] is True and out["say"] == call.LATER


def test_five_minutes_end(brain):
    i = big(brain)
    cid, _ = open_call(brain, [i])
    out = call.turn(brain, cid, "keep", now=NOON + timedelta(minutes=6))
    assert out["end"] is True and out["say"].startswith("Time is up")
    assert inbox.get(brain, i)["status"] == "pending"


def test_unknown_call_id_says_lost(brain):
    out = call.turn(brain, "nope", "hello", now=NOON)
    assert out["end"] is True and out["say"] == call.LOST


def test_judge_crash_does_not_end_the_call(brain):
    i = big(brain)
    cid, _ = open_call(brain, [i])

    def boom(t):
        raise RuntimeError("model down")

    assert call.turn(brain, cid, "hmm", now=NOON, judge=boom)["end"] is False


def test_declined_outcome_blocks_three_hours_and_frees_awake(brain, tmp_path):
    i = big(brain)
    cid, procs = open_call(brain, [i])
    assert call.outcome(brain, cid, "declined", NOON) is True
    assert procs[0][1].stopped is True
    assert not (tmp_path / "call" / "call_session.json").exists()
    assert "gap" in call.decide(brain, NOON + timedelta(hours=1), free_env())["reason"]


def test_bad_outcome_word_refused(brain):
    assert call.outcome(brain, "x", "exploded", NOON) is False


def test_ring_sends_and_opens_session(brain):
    big(brain, now=datetime(2026, 11, 26, 8, 0))
    sent = []
    out = call.ring(brain, NOON, free_env(), sender=lambda: sent.append(1) or True, spawner=lambda a: FakeProc())
    assert out["call"] is True and out["call_id"] and sent == [1]
    assert call._load_session(brain)["id"] == out["call_id"]


def test_ring_failure_drops_session_and_awake(brain):
    big(brain, now=datetime(2026, 11, 26, 8, 0))
    proc = FakeProc()
    out = call.ring(brain, NOON, free_env(), sender=lambda: False, spawner=lambda a: proc)
    assert out["call"] is False and proc.stopped is True
    assert call._load_session(brain) is None


def test_ring_refused_by_rules_starts_nothing(brain):
    out = call.ring(brain, NOON, free_env(), sender=lambda: pytest.fail("rang"))
    assert out["call"] is False


def test_end_call_tool_in_hands_registry():
    from agentic_os import hands, hands_tools
    assert "end_call" in hands.REGISTRY
    assert hands.REGISTRY["end_call"][1]({}) == hands_tools.CALL_END_MARK


def test_call_log_text_has_no_words():
    from agentic_os import phone_link
    out = phone_link._loggable({"type": "call_reply", "say": "Should the anime app keep its name?", "end": False})
    assert "anime" not in json.dumps(out)
    out = phone_link._loggable({"type": "call_turn", "text": "secret name"})
    assert "secret" not in json.dumps(out)
