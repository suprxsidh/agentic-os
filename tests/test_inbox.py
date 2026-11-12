from datetime import date, datetime, timedelta

import pytest

from agentic_os import inbox, managers, record

NIGHT = datetime(2026, 11, 12, 21, 0)
TODAY = date(2026, 11, 12)
OPTS = {"A": "merge", "B": "keep"}


@pytest.fixture
def brain(tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_LEDGER_DIR", str(tmp_path / "ledger"))
    monkeypatch.setenv("KAI_INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "projects").mkdir()
    (tmp_path / "projects" / "deck.md").write_text("# deck\n**Status:** active\n")
    (tmp_path / "projects" / "videosearch.md").write_text("# EEN videosearch\n**Status:** work\n")
    return tmp_path


def decide(brain, **kw):
    return inbox.add(brain, "deck", "decide", "Merge kai/loop-7f3c?", OPTS, default="B",
                     now=NIGHT, **kw)


def test_add_get_pending(brain):
    i = decide(brain, run="deck-7f3c")
    it = inbox.get(brain, i)
    assert it["status"] == "pending" and it["size"] == "big" and it["deadline"] is None
    assert it["run"] == "deck-7f3c" and it["options"] == OPTS and it["default"] == "B"
    assert [x["id"] for x in inbox.pending(brain)] == [i]


def test_answer_and_ledger(brain):
    i = decide(brain)
    r = inbox.answer(brain, i, "a", "room")
    assert r["ok"] and r["item"]["answer"] == "A" and r["item"]["answered_via"] == "room"
    assert inbox.pending(brain) == []
    row = record.read_ledger(brain)[-1]
    assert row["kind"] == "answer" and row["source"] == "room" and row["item"] == i
    assert "Merge kai/loop-7f3c?" in row["quote"] and "merge" in row["quote"]


def test_first_answer_wins(brain):
    i = decide(brain)
    assert inbox.answer(brain, i, "A", "phone")["ok"]
    r = inbox.answer(brain, i, "B", "room")
    assert not r["ok"] and r["status"] == "already_answered" and "already answered" in r["message"]
    assert inbox.get(brain, i)["answer"] == "A"
    assert len([x for x in record.read_ledger(brain) if x["kind"] == "answer"]) == 1


def test_bad_option_unknown_id_and_text_match(brain):
    i = decide(brain)
    assert inbox.answer(brain, i, "Z", "room")["status"] == "bad_option"
    assert inbox.answer(brain, "zzzz", "A", "room")["status"] == "unknown_id"
    assert inbox.answer(brain, i, "Keep", "room")["item"]["answer"] == "B"


def test_doubt_free_text_and_cancel(brain):
    i = inbox.add(brain, "deck", "doubt", "Dark or light?", now=NIGHT)
    r = inbox.answer(brain, i, "make it grey", "phone")
    assert r["ok"] and r["item"]["answer"] == "make it grey"
    j = decide(brain)
    assert inbox.cancel(brain, j)["status"] == "cancelled"
    assert inbox.answer(brain, j, "A", "room")["status"] == "cancelled"
    assert inbox.cancel(brain, j)["ok"] is False


def test_expiry_small_takes_default_big_waits(brain):
    s = inbox.add(brain, "deck", "doubt", "Dark or light?", {"A": "dark", "B": "light"},
                  default="A", now=NIGHT)
    s2 = inbox.add(brain, "deck", "doubt", "Name it?", now=NIGHT)  # no default
    b = decide(brain)
    assert inbox.get(brain, s)["deadline"] == "2026-11-13T21:00:00"
    assert inbox.expire_due(brain, NIGHT + timedelta(hours=23)) == []
    done = inbox.expire_due(brain, NIGHT + timedelta(hours=25))
    assert {d["id"] for d in done} == {s, s2}
    it = inbox.get(brain, s)
    assert it["status"] == "answered" and it["answer"] == "A" and it["answered_via"] == "system"
    assert inbox.get(brain, s2)["status"] == "expired"
    assert inbox.get(brain, b)["status"] == "pending"  # big never auto-answers
    inbox.expire_due(brain, NIGHT + timedelta(days=365))
    assert inbox.get(brain, b)["status"] == "pending"
    row = [r for r in record.read_ledger(brain) if r["kind"] == "answer"][0]
    assert row["source"] == "system" and "auto" in row["quote"]


def test_non_doubt_kinds_are_always_big(brain):
    for k in ("approve", "test", "decide"):
        i = inbox.add(brain, "deck", k, "ok?", {"A": "yes", "B": "no"}, default="A", size="small", now=NIGHT)
        assert inbox.get(brain, i)["size"] == "big"
    i = inbox.add(brain, "deck", "doubt", "big doubt", size="big", now=NIGHT)
    assert inbox.get(brain, i)["deadline"] is None


def test_text_form_and_parse_reply(brain):
    i = decide(brain)
    t = inbox.text_form(inbox.get(brain, i))
    assert t == f"deck {i}: Merge kai/loop-7f3c? A merge, B keep (default B)"
    long = dict(inbox.get(brain, i), question="x " * 400)
    lt = inbox.text_form(long)
    assert len(lt) <= 280 and lt.endswith("(default B)") and "..." in lt
    assert inbox.parse_reply(f"{i} A") == (i, "A")
    assert inbox.parse_reply(f"  {i.upper()}  make it grey ") == (i, "make it grey")
    assert inbox.parse_reply("hello") is None
    pid, ch = inbox.parse_reply(f"{i} b")
    assert inbox.answer(brain, pid, ch, "phone")["item"]["answer"] == "B"


def test_render_card(brain):
    c = inbox.render_card(inbox.get(brain, decide(brain)))
    assert [b["key"] for b in c["buttons"]] == ["A", "B"]
    assert [b["default"] for b in c["buttons"]] == [False, True]
    assert c["later"] and not c["free_text"] and c["project"] == "deck"


def test_een_and_freelance_rejected(brain):
    for proj in ("videosearch", "vyoma", "blue-ocean"):
        with pytest.raises(inbox.Refused):
            inbox.add(brain, proj, "approve", "ok?", {"A": "y"})
    assert inbox.pending(brain) == []


def test_undo_reopens_unless_loop_used(brain):
    i = decide(brain)
    inbox.answer(brain, i, "A", "room")
    out = record.undo(brain, TODAY)
    assert out.startswith("Undone") and i in out
    it = inbox.get(brain, i)
    assert it["status"] == "pending" and it["answer"] is None
    assert inbox.answer(brain, i, "B", "phone")["ok"]
    record.log_event(brain, "loop", "deck", "loop", "kai", branch="kai/loop-7f3c",
                     commits=3, cost=1.2, result="green", used=[i])
    loop_id = record.read_ledger(brain)[-1]["id"]
    out = record.undo(brain, TODAY, [r for r in record.read_ledger(brain)
                                      if r["kind"] == "answer" and not r.get("undone")][0]["id"])
    assert out.startswith("Not undone") and "kai/loop-7f3c" in out
    assert inbox.get(brain, i)["status"] == "answered"
    assert loop_id


def test_ping_cap_and_batching(brain):
    a, b = decide(brain), inbox.add(brain, "deck", "doubt", "q?", now=NIGHT)
    assert inbox.ping_budget(brain, NIGHT) == 3
    batch = inbox.batch_for_ping(brain, NIGHT)
    assert {x["id"] for x in batch} == {a, b}
    assert inbox.register_ping(brain, NIGHT, item_ids=[x["id"] for x in batch])
    assert inbox.batch_for_ping(brain, NIGHT) == []  # already announced
    c = inbox.add(brain, "deck", "test", "t?", {"A": "ok"}, now=NIGHT)
    assert [x["id"] for x in inbox.batch_for_ping(brain, NIGHT)] == [c]
    assert inbox.register_ping(brain, NIGHT) and inbox.register_ping(brain, NIGHT)
    assert inbox.ping_budget(brain, NIGHT) == 0
    assert not inbox.register_ping(brain, NIGHT)
    # after midnight is the same night; next evening resets
    assert inbox.ping_budget(brain, datetime(2026, 11, 13, 2, 0)) == 0
    assert inbox.ping_budget(brain, datetime(2026, 11, 13, 19, 0)) == 3


def test_ping_window_and_room_open(brain):
    assert inbox.ping_budget(brain, datetime(2026, 11, 12, 12, 0)) == 0
    assert not inbox.register_ping(brain, datetime(2026, 11, 12, 12, 0))
    assert not inbox.register_ping(brain, NIGHT, is_room_open=lambda: True)
    assert inbox.ping_budget(brain, NIGHT) == 3  # a refused ping costs nothing
    assert inbox.register_ping(brain, NIGHT, is_room_open=lambda: False)


def test_no_real_brain_writes(brain, tmp_path):
    decide(brain)
    assert str(inbox.inbox_path(brain)).startswith(str(tmp_path / "inbox"))
    assert str(record.ledger_path(brain)).startswith(str(tmp_path / "ledger"))
    assert not (brain / "kai").exists()
