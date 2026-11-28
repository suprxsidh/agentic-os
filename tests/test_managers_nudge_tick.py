"""N5: managers.tick calls the smart-reminder sender."""
from datetime import date, datetime

import pytest

from agentic_os import managers, nudge_plan, nudge_send, nudges
from agentic_os.brain import BrainStore

START = date(2026, 11, 28)
DEADLINE = date(2026, 12, 31)


class Chain:
    def __init__(self):
        self.calls = 0

    def complete(self, tier, system, messages):
        self.calls += 1
        return "Write down three goals"


@pytest.fixture
def brain(tmp_path, monkeypatch):
    BrainStore(tmp_path).ensure_files()
    alerts = []
    monkeypatch.setattr(managers, "_nudge_alert", lambda text: alerts.append(text) or True)
    return tmp_path


def _add(brain):
    return nudges.add(brain, text="Plan a workout gameplan", deadline=DEADLINE, today=START,
                      category="personal", fuzzy="by new yrs", effort="M",
                      first_step="List 3 goals")[0]


def _due_time():
    d = nudge_plan.plan(START, DEADLINE, "M")[0]
    return datetime(d.year, d.month, d.day, 18, 0)


class Notes:
    def __init__(self):
        self.sent = []

    def __call__(self, title, body):
        self.sent.append((title, body))


def _tick(brain, now, chain, notes, present=True, send_card=None):
    return managers.tick(brain, now, lambda: chain, notes, lambda: "other",
                         present_fn=lambda: present, nudge_send_card=send_card)


def test_tick_sends_due_nudge_and_records_it(brain):
    nid = _add(brain)
    cards = []
    notes = Notes()
    now = _due_time()
    _tick(brain, now, Chain(), notes, send_card=lambda k, i, line: cards.append((k, i)) or "c1")
    assert cards == [("nudge", nid)]
    assert nudges.get(brain, nid)["sent"][0]["card"] == "c1"
    assert any("goals" in body.lower() for _t, body in notes.sent)


def test_tick_no_nudges_makes_no_model_call(brain):
    chain = Chain()
    _tick(brain, _due_time(), chain, Notes())
    assert chain.calls == 0


def test_tick_not_present_sends_card_but_no_banner(brain):
    nid = _add(brain)
    cards = []
    notes = Notes()
    _tick(brain, _due_time(), Chain(), notes, present=False,
          send_card=lambda k, i, line: cards.append(i) or "c2")
    assert cards == [nid]
    assert notes.sent == []


def test_tick_second_tick_same_day_does_not_resend(brain):
    _add(brain)
    cards = []
    send = lambda k, i, line: cards.append(i) or "c3"  # noqa: E731
    now = _due_time()
    _tick(brain, now, Chain(), Notes(), send_card=send)
    _tick(brain, now.replace(minute=5), Chain(), Notes(), send_card=send)
    assert len(cards) == 1


def test_tick_nudge_failure_does_not_block_managers(brain, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(nudge_send, "send_due", boom)
    assert _tick(brain, _due_time(), Chain(), Notes()) == []
