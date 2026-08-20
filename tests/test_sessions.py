from datetime import date, datetime

from agentic_os.sessions import (
    append_exchange,
    consume_late_reply,
    has_content,
    load_today_tail,
    purge_old_sessions,
    read_exchanges,
)

DAY = date(2026, 8, 20)


def test_append_and_read_roundtrip(tmp_path):
    append_exchange(tmp_path, DAY, "hello", "hi there", when=datetime(2026, 8, 20, 14, 0))
    exchanges = read_exchanges(tmp_path, DAY)
    assert len(exchanges) == 1
    assert exchanges[0]["question"] == "hello"
    assert exchanges[0]["answer"] == "hi there"
    assert exchanges[0]["late"] is False


def test_read_exchanges_missing_file_returns_empty(tmp_path):
    assert read_exchanges(tmp_path, DAY) == []
    assert has_content(tmp_path, DAY) is False


def test_multiple_exchanges_preserve_order_and_multiline_content(tmp_path):
    append_exchange(tmp_path, DAY, "q1", "a1\nline two")
    append_exchange(tmp_path, DAY, "q2", "a2")
    exchanges = read_exchanges(tmp_path, DAY)
    assert [e["question"] for e in exchanges] == ["q1", "q2"]
    assert exchanges[0]["answer"] == "a1\nline two"
    assert has_content(tmp_path, DAY) is True


def test_load_today_tail_bounds_and_alternates_roles(tmp_path):
    for i in range(25):
        append_exchange(tmp_path, DAY, f"q{i}", f"a{i}")
    history = load_today_tail(tmp_path, DAY, max_exchanges=20)
    assert len(history) == 40  # 20 exchanges * 2 messages
    assert history[0].role == "user"
    assert history[0].content == "q5"  # oldest 5 dropped
    assert history[1].role == "assistant"
    assert history[-1].content == "a24"


def test_load_today_tail_empty_when_no_session(tmp_path):
    assert load_today_tail(tmp_path, DAY) == []


def test_consume_late_reply_returns_and_marks_consumed(tmp_path):
    append_exchange(tmp_path, DAY, "q1", "a1")
    append_exchange(tmp_path, DAY, "q2", "a2", late=True)
    reply = consume_late_reply(tmp_path, DAY)
    assert reply == "a2"
    # consuming again must not resurface it
    assert consume_late_reply(tmp_path, DAY) is None
    # but the exchange itself must still be readable as normal history
    exchanges = read_exchanges(tmp_path, DAY)
    assert exchanges[-1]["question"] == "q2"
    assert exchanges[-1]["answer"] == "a2"


def test_consume_late_reply_none_when_no_late_exchange(tmp_path):
    append_exchange(tmp_path, DAY, "q1", "a1")
    assert consume_late_reply(tmp_path, DAY) is None


def test_purge_old_sessions_deletes_only_stale_files(tmp_path):
    sessions = tmp_path / "kai" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "2026-08-10.md").write_text("old")
    (sessions / "2026-08-19.md").write_text("recent")
    (sessions / "2026-08-20.md").write_text("today")
    (sessions / "not-a-date.md").write_text("garbage name")
    deleted = purge_old_sessions(tmp_path, DAY, keep_days=7)
    assert deleted == 1
    remaining = {p.name for p in sessions.glob("*.md")}
    assert remaining == {"2026-08-19.md", "2026-08-20.md", "not-a-date.md"}


def test_purge_old_sessions_missing_dir_is_a_noop(tmp_path):
    assert purge_old_sessions(tmp_path, DAY) == 0
