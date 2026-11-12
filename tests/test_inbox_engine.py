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


def route(brain, text):
    return meeting.kai_route(brain, text, None, TODAY)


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


# ---- text routing ----
def test_list_in_kai_voice(brain):
    assert "Nothing needs you" in route(brain, "whats pending")["note"]
    a, b = add_decide(brain), add_doubt(brain)
    note = route(brain, "whats pending")["note"]
    assert "2 things need you" in note and a in note and b in note
    assert route(brain, "inbox")["note"] == note


def test_reply_with_id_and_bare_letter(brain):
    a = add_decide(brain)
    add_doubt(brain)
    assert route(brain, f"{a} A")["note"] == "Merged. Good call."
    assert inbox.get(brain, a)["answer"] == "A"
    c = add_decide(brain)
    inbox.cancel(brain, inbox.pending(brain)[0]["id"])  # leaves exactly one pending
    assert len(inbox.pending(brain)) == 1
    assert route(brain, "B")["note"] == "Kept. Good call."


def test_bare_letter_ambiguous_does_not_answer(brain):
    add_decide(brain)
    add_decide(brain)
    route(brain, "A")
    assert len(inbox.pending(brain)) == 2


def test_later_and_show(brain):
    d = add_doubt(brain)
    assert "Later" in route(brain, "later")["note"]
    note = route(brain, "show me")["note"]
    assert d in note and "Which font?" in note
    assert route(brain, "show me")["inbox"][0]["id"] == d
    add_decide(brain)
    assert "Which one?" in route(brain, "later")["note"]


def test_ledger_ask_collision(brain):
    # an open "Save that?" ask: bare yes/no go to the ledger, and the inbox never eats them
    add_decide(brain)
    meeting.save_pending_set(brain, {"updates": [{"kind": "idea", "project": "deck"}]})
    assert meeting.inbox_route(brain, "yes", TODAY) is None
    assert meeting.inbox_route(brain, "no", TODAY) is None
    assert meeting.is_inbox_turn(brain, "yes") is False
    assert len(inbox.pending(brain)) == 1


def test_ledger_turn_skips_inbox_lines(brain):
    a = add_decide(brain)

    class Boom:
        def complete(self, *a, **k):
            raise AssertionError("model called")

    assert cli._ledger_turn(brain, "", f"{a} A", Boom(), TODAY, "room", None) is None


def test_first_message_hint_only_once_and_no_model(brain):
    add_decide(brain)
    add_doubt(brain)
    assert meeting.inbox_hint(brain) == "2 things need you."
    r = route(brain, "whats pending")
    assert r["note"].count("things need you") == 1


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
