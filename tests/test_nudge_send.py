from datetime import date, datetime

import pytest

from agentic_os import nudge_plan, nudge_send, nudges
from agentic_os.brain import BrainStore

START = date(2026, 11, 28)
DEADLINE = date(2026, 12, 31)


@pytest.fixture
def brain(tmp_path):
    BrainStore(tmp_path).ensure_files()
    return tmp_path


def _add(brain, **kw):
    args = dict(text="Plan a workout gameplan", deadline=DEADLINE, today=START,
                category="personal", fuzzy="by new yrs", effort="M",
                first_step="List 3 goals")
    args.update(kw)
    return nudges.add(brain, **args)


def _at(day, hour=18, minute=0):
    return datetime(day.year, day.month, day.day, hour, minute)


class Chain:
    def __init__(self, reply="Write down three goals", fail=False):
        self.reply, self.fail, self.calls = reply, fail, 0

    def complete(self, tier, system, messages):
        self.calls += 1
        if self.fail:
            raise RuntimeError("down")
        return self.reply


def _first_plan_day(effort="M"):
    return nudge_plan.plan(START, DEADLINE, effort)[0]


# --- pick -------------------------------------------------------------------

def test_pick_empty_before_first_plan_date(brain):
    _add(brain)
    assert nudge_send.pick(brain, _at(START)) == []


def test_pick_due_on_plan_date(brain):
    nid, _ = _add(brain)
    got = nudge_send.pick(brain, _at(_first_plan_day()))
    assert [p.id for p in got] == [nid]
    assert got[0].kind == "nudge"


def test_pick_outside_allowed_hours(brain):
    _add(brain)
    d = _first_plan_day()
    assert nudge_send.pick(brain, _at(d, 7)) == []
    assert nudge_send.pick(brain, _at(d, 23, 45)) == []


def test_pick_inside_quiet_window_waits(brain):
    _add(brain)
    # find a plan day that falls Mon-Fri
    d = next(x for x in nudge_plan.plan(START, DEADLINE, "M") if x.weekday() < 5)
    assert nudge_send.pick(brain, _at(d, 12)) == []
    assert len(nudge_send.pick(brain, _at(d, 17))) == 1


def test_pick_one_per_task_per_day(brain):
    nid, _ = _add(brain)
    d = _first_plan_day()
    nudges.record_sent(brain, nid, d, "c1")
    assert nudge_send.pick(brain, _at(d)) == []


def test_pick_snoozed_task_skipped(brain):
    nid, _ = _add(brain)
    d = _first_plan_day()
    nudges._update(brain, nid, lambda r: r.__setitem__("snooze_until", "2026-12-30"))
    assert nudge_send.pick(brain, _at(d)) == []


def test_pick_missed_nudges_merge_into_one(brain):
    nid, _ = _add(brain)
    later = nudge_plan.plan(START, DEADLINE, "M")[3]
    got = nudge_send.pick(brain, _at(later))
    assert [p.id for p in got] == [nid]


def test_pick_caps_two_a_day_nearest_deadline_first(brain):
    a, _ = _add(brain, deadline=date(2026, 12, 20), text="a")
    b, _ = _add(brain, deadline=date(2026, 12, 10), text="b")
    c, _ = _add(brain, deadline=date(2026, 12, 15), text="c")
    got = nudge_send.pick(brain, _at(date(2026, 12, 9)))
    assert [p.id for p in got] == [b, c]
    assert a not in [p.id for p in got]


def test_pick_cap_counts_cards_already_sent_today(brain):
    a, _ = _add(brain, deadline=date(2026, 12, 20), text="a")
    b, _ = _add(brain, deadline=date(2026, 12, 10), text="b")
    c, _ = _add(brain, deadline=date(2026, 12, 15), text="c")
    day = date(2026, 12, 9)
    nudges.record_sent(brain, b, day, "x1")
    got = nudge_send.pick(brain, _at(day))
    assert len(got) == 1
    assert got[0].id == c


def test_pick_overdue_gets_overdue_kind_once(brain):
    nid, _ = _add(brain, deadline=date(2026, 12, 5))
    after = date(2026, 12, 7)
    got = nudge_send.pick(brain, _at(after))
    assert got[0].kind == "nudge_overdue"
    assert got[0].days_left == -2
    nudges.record_sent(brain, nid, after, "o1")
    assert nudge_send.pick(brain, _at(date(2026, 12, 8))) == []


def test_pick_ignores_done_tasks(brain):
    nid, _ = _add(brain)
    nudges.mark_done(brain, nid)
    assert nudge_send.pick(brain, _at(_first_plan_day())) == []


# --- write_line -------------------------------------------------------------

def _pick_one(brain):
    return nudge_send.pick(brain, _at(_first_plan_day()))[0]


def test_write_line_uses_model_and_adds_days_left(brain):
    _add(brain)
    p = _pick_one(brain)
    line = nudge_send.write_line(p, Chain("Write down three goals"))
    assert line.startswith("Write down three goals (")
    assert line.endswith("days left)")


def test_write_line_model_failure_uses_first_step(brain):
    _add(brain)
    line = nudge_send.write_line(_pick_one(brain), Chain(fail=True))
    assert line.startswith("List 3 goals (")


def test_write_line_empty_reply_uses_first_step(brain):
    _add(brain)
    line = nudge_send.write_line(_pick_one(brain), Chain(reply="  \n "))
    assert line.startswith("List 3 goals (")


def test_write_line_caps_length(brain):
    _add(brain)
    line = nudge_send.write_line(_pick_one(brain), Chain("x" * 500))
    body = line.rsplit(" (", 1)[0]
    assert len(body) == nudge_send.MAX_LINE_CHARS


def test_write_line_private_never_calls_model(brain):
    _add(brain, category="work")
    chain = Chain()
    line = nudge_send.write_line(_pick_one(brain), chain, private=True)
    assert chain.calls == 0
    assert line.startswith("List 3 goals")


def test_write_line_overdue_says_late(brain):
    _add(brain, deadline=date(2026, 12, 5))
    p = nudge_send.pick(brain, _at(date(2026, 12, 7)))[0]
    assert nudge_send.write_line(p, None).endswith("(2 days late)")


def test_write_line_deadline_day(brain):
    _add(brain)
    p = nudge_send.pick(brain, _at(DEADLINE))[0]
    assert nudge_send.write_line(p, None).endswith("(due today)")


# --- banner -----------------------------------------------------------------

def test_banner_only_when_present():
    shown = []
    assert nudge_send.banner("hi", present=False, notify=lambda t, b: shown.append(b)) is False
    assert shown == []
    assert nudge_send.banner("hi", present=True, notify=lambda t, b: shown.append(b)) is True
    assert shown == ["hi"]


def test_banner_failure_returns_false():
    def boom(t, b):
        raise OSError("x")
    assert nudge_send.banner("hi", present=True, notify=boom) is False


# --- buzz -------------------------------------------------------------------

def _ignored(brain, nid, n):
    nudges._update(brain, nid, lambda r: r.__setitem__("ignored_run", n))


def test_buzz_needs_two_ignored(brain):
    nid, _ = _add(brain)
    sent = []
    _ignored(brain, nid, 1)
    assert nudge_send.buzz(brain, nid, START, lambda t: sent.append(t) or True) is False
    assert sent == []
    _ignored(brain, nid, 2)
    assert nudge_send.buzz(brain, nid, START, lambda t: sent.append(t) or True) is True
    assert sent == ["Kai has a reminder"]


def test_buzz_once_a_day(brain):
    a, _ = _add(brain, text="a")
    b, _ = _add(brain, text="b")
    _ignored(brain, a, 3)
    _ignored(brain, b, 3)
    sent = []
    assert nudge_send.buzz(brain, a, START, lambda t: sent.append(t) or True)
    assert not nudge_send.buzz(brain, b, START, lambda t: sent.append(t) or True)
    assert nudge_send.buzz(brain, b, date(2026, 11, 29), lambda t: sent.append(t) or True)
    assert len(sent) == 2


def test_buzz_failed_alert_does_not_stamp(brain):
    nid, _ = _add(brain)
    _ignored(brain, nid, 2)
    assert nudge_send.buzz(brain, nid, START, lambda t: False) is False
    assert nudge_send.buzz(brain, nid, START, lambda t: True) is True


def test_buzz_text_is_fixed_and_has_no_task_words(brain):
    nid, _ = _add(brain, text="secret plan")
    _ignored(brain, nid, 2)
    sent = []
    nudge_send.buzz(brain, nid, START, lambda t: sent.append(t) or True)
    assert "secret" not in sent[0]


# --- send_due ---------------------------------------------------------------

def test_send_due_records_card_banner_and_chain(brain):
    nid, _ = _add(brain)
    d = _first_plan_day()
    cards, banners = [], []
    out = nudge_send.send_due(
        brain, _at(d), Chain(),
        send_card=lambda kind, i, line: cards.append((kind, i, line)) or "card-1",
        notify=lambda t, b: banners.append(b),
        present=lambda: True,
    )
    assert len(out) == 1 and out[0].card == "card-1" and out[0].banner
    assert cards[0][:2] == ("nudge", nid)
    assert banners == [out[0].line]
    assert nudges.get(brain, nid)["sent"] == [
        {"date": d.isoformat(), "card": "card-1", "answer": None}
    ]


def test_send_due_second_call_same_day_sends_nothing(brain):
    _add(brain)
    now = _at(_first_plan_day())
    assert len(nudge_send.send_due(brain, now, Chain())) == 1
    assert nudge_send.send_due(brain, now, Chain()) == []


def test_send_due_no_banner_when_away(brain):
    _add(brain)
    banners = []
    out = nudge_send.send_due(
        brain, _at(_first_plan_day()), Chain(),
        notify=lambda t, b: banners.append(b), present=lambda: False,
    )
    assert out[0].banner is False and banners == []


def test_send_due_buzzes_after_two_ignored(brain):
    nid, _ = _add(brain)
    days = nudge_plan.plan(START, DEADLINE, "M")
    nudges.record_sent(brain, nid, days[0], "c0")
    nudges.record_sent(brain, nid, days[1], "c1")
    alerts = []
    out = nudge_send.send_due(
        brain, _at(days[2]), Chain(),
        alert=lambda t: alerts.append(t) or True,
    )
    assert out[0].buzzed is True
    assert alerts == ["Kai has a reminder"]
    assert nudges.get(brain, nid)["ignored_run"] == 2


def test_send_due_tap_resets_so_no_buzz(brain):
    nid, _ = _add(brain)
    days = nudge_plan.plan(START, DEADLINE, "M")
    nudges.record_sent(brain, nid, days[0], "c0")
    nudges.answer_card(brain, nid, "c0", "snooze", days[0])
    nudges._update(brain, nid, lambda r: r.__setitem__("snooze_until", None))
    alerts = []
    out = nudge_send.send_due(brain, _at(days[1]), Chain(), alert=lambda t: alerts.append(t) or True)
    assert out and alerts == []


def test_send_due_one_failure_does_not_block_others(brain):
    a, _ = _add(brain, deadline=date(2026, 12, 10), text="a")
    b, _ = _add(brain, deadline=date(2026, 12, 15), text="b")

    def card(kind, i, line):
        if i == a:
            raise RuntimeError("relay down")
        return "ok"

    out = nudge_send.send_due(brain, _at(date(2026, 12, 9)), Chain(), send_card=card)
    assert [s.id for s in out] == [b]
    assert nudges.get(brain, a)["sent"] == []


def test_send_due_work_task_skips_model(brain):
    _add(brain, category="work")
    chain = Chain()
    out = nudge_send.send_due(brain, _at(_first_plan_day()), chain)
    assert chain.calls == 0
    assert out[0].line.startswith("List 3 goals")
