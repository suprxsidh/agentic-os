import json
from datetime import date, datetime, timedelta

import pytest

from agentic_os import cli, digest, inbox, meeting
from agentic_os.ui import scheduler

NIGHT = datetime(2026, 11, 12, 21, 0)
DAY = datetime(2026, 11, 12, 12, 0)
TODAY = date(2026, 11, 12)
OPTS = {"A": "merge", "B": "keep"}


@pytest.fixture
def brain(tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_LEDGER_DIR", str(tmp_path / "ledger"))
    monkeypatch.setenv("KAI_INBOX_DIR", str(tmp_path / "inbox"))
    monkeypatch.setenv("KAI_ROOM_LOG_DIR", str(tmp_path / "roomlog"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(cli, "brain_root", lambda: tmp_path)
    (tmp_path / "projects").mkdir()
    (tmp_path / "projects" / "deck.md").write_text("# deck\n**Status:** active\n")
    return tmp_path


def add_decide(brain, now=NIGHT):
    return inbox.add(brain, "deck", "decide", "Merge kai/loop-7f3c?", OPTS, default="B", now=now)


def add_doubt(brain, now=NIGHT):
    return inbox.add(brain, "deck", "doubt", "Which font?", {"A": "serif", "B": "sans"}, default="B", now=now)


def run_cli(capsys, *argv):
    code = cli.main(list(argv))
    return code, json.loads(capsys.readouterr().out)


# ---- CLI ----
def test_cli_list_empty_and_cards(brain, capsys):
    assert run_cli(capsys, "inbox", "list", "--json") == (0, [])
    i = add_decide(brain)
    code, out = run_cli(capsys, "inbox", "list", "--json")
    assert code == 0 and out == [inbox.render_card(inbox.get(brain, i))]


def test_cli_answer_shapes(brain, capsys):
    i = add_decide(brain)
    code, out = run_cli(capsys, "inbox", "answer", i, "A", "--via", "room")
    assert code == 0 and out == {"ok": True, "status": "answered", "message": "Merged. Good call."}
    code, out = run_cli(capsys, "inbox", "answer", i, "B", "--via", "room")
    assert code == 0 and out["ok"] is False and out["status"] == "already_answered"
    j = add_decide(brain)
    code, out = run_cli(capsys, "inbox", "answer", j, "Z", "--via", "room")
    assert code == 0 and out["ok"] is False and out["status"] == "bad_option"
    code, out = run_cli(capsys, "inbox", "answer", "zzzz", "A", "--via", "room")
    assert code == 0 and out["status"] == "unknown_id"
    assert set(out) == {"ok", "status", "message"}


def test_cli_later_snoozes_small_doubt(brain, capsys):
    i = add_doubt(brain)
    before = inbox.get(brain, i)["deadline"]
    code, out = run_cli(capsys, "inbox", "later", i)
    assert code == 0 and out["ok"] and set(out) == {"ok", "status", "message"}
    after = datetime.fromisoformat(inbox.get(brain, i)["deadline"])
    assert after > datetime.fromisoformat(before) or after > datetime.now() + timedelta(hours=23)
    assert run_cli(capsys, "inbox", "later", "nope")[1]["ok"] is False


def test_no_een_or_freelance_items(brain):
    (brain / "projects" / "videosearch.md").write_text("# EEN videosearch\n**Status:** work\n")
    with pytest.raises(inbox.Refused):
        inbox.add(brain, "videosearch", "decide", "q?", OPTS, default="A", now=NIGHT)
    assert meeting.inbox_cards(brain) == []


# ---- scheduler tick ----
def test_expiry_on_tick(brain):
    d = add_doubt(brain, now=NIGHT - timedelta(hours=30))
    sent = []
    scheduler._inbox_tick(brain, NIGHT, lambda t, b: sent.append((t, b)), lambda: False, lambda: True)
    got = inbox.get(brain, d)
    assert got["status"] == "answered" and got["answered_via"] == "system" and got["answer"] == "B"
    assert sent == []


def test_ping_batched_titled_and_capped(brain):
    add_decide(brain)
    inbox.add(brain, "deck", "test", "Try the 2-minute test", now=NIGHT)
    sent = []
    notify = lambda t, b: sent.append((t, b))
    ids = scheduler._inbox_tick(brain, NIGHT, notify, lambda: False, lambda: True)
    assert len(ids) == 2 and len(sent) == 1
    assert sent[0] == ("Kai: deck", "Two things need you: deck decide, deck test.")
    assert digest._link_for_title(sent[0][0]) == "kairoom://deck"
    # already announced: no repeat
    assert scheduler._inbox_tick(brain, NIGHT, notify, lambda: False, lambda: True) == []
    # three more nights' worth: cap at 3 a night
    for n in range(5):
        inbox.add(brain, "deck", "decide", f"q{n}?", OPTS, default="A", now=NIGHT)
        scheduler._inbox_tick(brain, NIGHT, notify, lambda: False, lambda: True)
    assert len(sent) == 3
    assert meeting.inbox_ping_text([{"project": "a", "kind": "x"}, {"project": "b", "kind": "y"}])[0] == "Kai: inbox"
    assert digest._link_for_title("Kai: inbox") == "kairoom://room"


def test_no_ping_outside_window_or_with_room_open(brain):
    add_decide(brain)
    sent = []
    notify = lambda t, b: sent.append(b)
    assert scheduler._inbox_tick(brain, DAY, notify, lambda: False, lambda: True) == []
    assert scheduler._inbox_tick(brain, NIGHT, notify, lambda: True, lambda: True) == []
    assert scheduler._inbox_tick(brain, NIGHT, notify, lambda: False, lambda: False) == []
    assert sent == []
    assert len(scheduler._inbox_tick(brain, NIGHT, notify, lambda: False, lambda: True)) == 1
