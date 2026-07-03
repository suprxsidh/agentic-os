from datetime import date

from agentic_os.parser import parse_capture

# 2026-07-01 is a Wednesday
WED = date(2026, 7, 1)


def test_plain_text_defaults_personal_no_due():
    task, cat = parse_capture("buy milk", today=WED)
    assert (task.text, cat, task.due) == ("buy milk", "personal", None)


def test_explicit_iso_due():
    task, _ = parse_capture("invoice Acme !2026-07-10", today=WED)
    assert task.due == date(2026, 7, 10)
    assert task.text == "invoice Acme"


def test_weekday_word():
    task, _ = parse_capture("pay rent by friday", today=WED)
    assert task.due == date(2026, 7, 3)
    assert task.text == "pay rent"


def test_weekday_today_means_next_week():
    task, _ = parse_capture("standup notes wednesday", today=WED)
    assert task.due == date(2026, 7, 8)


def test_today_and_tomorrow():
    t1, _ = parse_capture("call mom today", today=WED)
    t2, _ = parse_capture("call dad tomorrow", today=WED)
    assert t1.due == WED
    assert t2.due == date(2026, 7, 2)
    assert t1.text == "call mom"
    assert t2.text == "call dad"


def test_client_implies_freelance():
    task, cat = parse_capture("send draft @acme", today=WED)
    assert cat == "freelance"
    assert task.clients == ["acme"]
    assert task.text == "send draft"


def test_explicit_category_tag_wins_and_is_stripped():
    task, cat = parse_capture("expense report #work @acme", today=WED)
    assert cat == "work"
    assert task.tags == []
    assert task.clients == ["acme"]


def test_other_tags_kept():
    task, cat = parse_capture("read paper #reading", today=WED)
    assert cat == "personal"
    assert task.tags == ["reading"]


def test_bang_prefixed_relative_dates_strip_the_bang():
    task, _ = parse_capture("agentd smoke test !today #personal", today=WED)
    assert task.due == WED
    assert task.text == "agentd smoke test"

    task2, _ = parse_capture("call dad !tomorrow", today=WED)
    assert task2.due == date(2026, 7, 2)
    assert task2.text == "call dad"

    task3, _ = parse_capture("pay rent !friday", today=WED)
    assert task3.due == date(2026, 7, 3)
    assert task3.text == "pay rent"
