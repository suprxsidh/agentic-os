"""N6: smart-reminder cards on the phone: send, re-send, tap route, drop answer.
No relay, no real brain: `send` is stubbed and the brain is a tmp dir."""
from datetime import date, timedelta

import pytest

from agentic_os import nudge_send, nudges, phone_link
from agentic_os.brain import BrainStore

TODAY = date.today()


@pytest.fixture
def brain(tmp_path, monkeypatch):
    BrainStore(tmp_path).ensure_files()
    monkeypatch.setattr(phone_link, "brain_root", lambda: tmp_path)
    phone_link._PENDING_NUDGE.clear()
    return tmp_path


@pytest.fixture
def outbox(monkeypatch):
    out = []
    monkeypatch.setattr(phone_link, "send", lambda msg, ttl=None, **kw: out.append((msg, ttl)))
    return out


def _add(brain, deadline=None):
    return nudges.add(brain, text="Plan a workout gameplan", deadline=deadline or TODAY + timedelta(days=30),
                      today=TODAY, category="personal", fuzzy="by new yrs", effort="M",
                      first_step="List 3 goals")


def _row_id(added):
    return added[0]  # nudges.add returns (id, row)


def _sent_nudge(brain, outbox, kind="nudge"):
    """Add a nudge, send its card, record it as nudge_send does. Returns (nudge id, card id)."""
    nid = _row_id(_add(brain))
    card = phone_link.send_nudge_card(kind, nid, "List 3 goals (30 days left)")
    nudges.record_sent(brain, nid, TODAY, card)
    return nid, card


def test_send_card_shape_and_id(brain, outbox):
    nid = _row_id(_add(brain))
    card = phone_link.send_nudge_card("nudge", nid, "List 3 goals (30 days left)")
    assert card and phone_link._CARD_ID.match(card)
    msg, ttl = outbox[0]
    assert msg["confirm"] == {"kind": "nudge", "id": card, "to": "Reminder",
                              "text": "List 3 goals (30 days left)"}
    assert msg["quiet"] is False and ttl == phone_link.NUDGE_CARD_TTL_S


def test_overdue_kind_ok_and_unknown_kind_refused(brain, outbox):
    nid = _row_id(_add(brain))
    assert phone_link.send_nudge_card("nudge_overdue", nid, "x")
    assert phone_link.send_nudge_card("build_start", nid, "x") is None
    assert len(outbox) == 1


def test_send_failure_returns_none(brain, monkeypatch):
    def boom(*a, **k):
        raise phone_link.PhoneError("relay down")
    monkeypatch.setattr(phone_link, "send", boom)
    nid = _row_id(_add(brain))
    assert phone_link.send_nudge_card("nudge", nid, "x") is None


def test_send_due_uses_card_id(brain, outbox):
    nid = _row_id(_add(brain, deadline=TODAY))
    from datetime import datetime
    now = datetime(TODAY.year, TODAY.month, TODAY.day, 20, 0)
    sent = nudge_send.send_due(brain, now, None, send_card=phone_link.send_nudge_card)
    assert len(sent) == 1 and sent[0].card == outbox[0][0]["confirm"]["id"]
    assert phone_link.has_nudge_card(brain, sent[0].card)


def test_tap_yes_marks_done(brain, outbox):
    nid, card = _sent_nudge(brain, outbox)
    ok, line, *_ = phone_link.run_nudge_tap(card, "yes")
    assert ok and line == "Marked done."
    row = nudges.get(brain, nid)
    assert row["state"] == "done" and row["sent"][0]["answer"] == "done"


def test_tap_no_snoozes(brain, outbox):
    nid, card = _sent_nudge(brain, outbox)
    ok, line, *_ = phone_link.run_nudge_tap(card, "no")
    row = nudges.get(brain, nid)
    assert ok and row["state"] == "active" and row["snooze_until"] == (TODAY + timedelta(days=1)).isoformat()


def test_tap_drop_marks_dropped(brain, outbox):
    nid, card = _sent_nudge(brain, outbox)
    ok, line, *_ = phone_link.run_nudge_tap(card, "drop")
    assert ok and "Not needed" in line
    row = nudges.get(brain, nid)
    assert row["state"] == "dropped" and row["sent"][0]["answer"] == "drop"


def test_tap_resets_ignored_run(brain, outbox):
    nid, card = _sent_nudge(brain, outbox)
    nudges._update(brain, nid, lambda r: r.__setitem__("ignored_run", 2))
    phone_link.run_nudge_tap(card, "no")
    assert nudges.get(brain, nid)["ignored_run"] == 0


def test_second_tap_and_unknown_card_refused(brain, outbox):
    nid, card = _sent_nudge(brain, outbox)
    assert phone_link.run_nudge_tap(card, "yes")[0] is True
    again = phone_link.run_nudge_tap(card, "drop")
    assert again[0] is False and "old" in again[1]
    assert phone_link.run_nudge_tap("deadbeef", "yes")[0] is False


def test_has_nudge_card_false_for_unknown(brain):
    assert phone_link.has_nudge_card(brain, "deadbeef") is False


def test_resend_open_card_quiet_and_rebuilt(brain, outbox):
    nid, card = _sent_nudge(brain, outbox)
    outbox.clear()
    assert phone_link.resend_nudge_cards() == 1  # attaches kind and line, then re-sends
    msg, ttl = outbox[0]
    assert msg["quiet"] is True and msg["confirm"]["id"] == card
    assert msg["confirm"]["text"] == "List 3 goals (30 days left)"
    assert phone_link._PENDING_NUDGE == {}


def test_resend_skips_answered_old_and_inactive(brain, outbox):
    nid, card = _sent_nudge(brain, outbox)
    phone_link.resend_nudge_cards()
    outbox.clear()
    phone_link.run_nudge_tap(card, "no")  # answered
    assert phone_link.resend_nudge_cards() == 0

    nid2, card2 = _sent_nudge(brain, outbox)
    phone_link.resend_nudge_cards()
    outbox.clear()

    def age(row):
        for e in row["sent"]:
            if e["card"] == card2:
                e["date"] = (TODAY - timedelta(days=3)).isoformat()
    nudges._update(brain, nid2, age)
    assert phone_link.resend_nudge_cards() == 0  # too old for the relay hold

    nudges._update(brain, nid2, lambda r: [e.__setitem__("date", TODAY.isoformat()) for e in r["sent"]])
    nudges._update(brain, nid2, lambda r: r.__setitem__("state", "done"))
    assert phone_link.resend_nudge_cards() == 0


def test_resend_open_cards_includes_nudges(brain, outbox):
    _sent_nudge(brain, outbox)
    outbox.clear()
    assert phone_link.resend_open_cards() == 1
    assert outbox[0][0]["confirm"]["kind"] == "nudge"
