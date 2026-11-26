"""An unanswered hands question that passes its TTL moves to the Kai inbox with its text."""
import pytest

from agentic_os import hands_store, inbox


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.delenv("KAI_INBOX_DIR", raising=False)
    return tmp_path / "brain"


def test_expired_question_goes_to_inbox(env):
    hands_store.set_pending("Which Ravi?", now=1000.0)
    assert hands_store.take_pending_full(now=1000.0 + 121) is None
    items = inbox.pending(env)
    assert len(items) == 1
    assert items[0]["question"] == "Which Ravi?"
    assert items[0]["project"] == hands_store.INBOX_PROJECT
    assert items[0]["size"] == "big"  # never auto-answered at a deadline


def test_fresh_question_stays_out_of_inbox(env):
    hands_store.set_pending("Which Ravi?", now=1000.0)
    assert hands_store.take_pending_full(now=1060.0) == ("Which Ravi?", 1000.0)
    assert inbox.pending(env) == []


def test_expire_pending_sweep_clears_file_once(env, tmp_path):
    hands_store.set_pending("Send it?", now=1000.0)
    assert hands_store.expire_pending(now=1050.0) is None  # still fresh
    iid = hands_store.expire_pending(now=1200.0)
    assert iid and inbox.get(env, iid)["question"] == "Send it?"
    assert not (tmp_path / "pending.json").exists()
    assert hands_store.expire_pending(now=1300.0) is None  # no duplicate
    assert len(inbox.pending(env)) == 1


def test_new_question_replaces_stale_one_and_saves_it(env):
    hands_store.set_pending("Old question?", now=1000.0)
    hands_store.set_pending("New question?", now=2000.0)
    assert [i["question"] for i in inbox.pending(env)] == ["Old question?"]
    assert hands_store.take_pending(now=2010.0) == "New question?"


def test_overwriting_fresh_question_does_not_queue_it(env):
    hands_store.set_pending("First?", now=1000.0)
    hands_store.set_pending("Second?", now=1010.0)
    assert inbox.pending(env) == []


def test_answered_question_with_payload_left_is_not_queued(env):
    hands_store.set_pending("Which?", now=1000.0, payload={"a": 1})
    assert hands_store.take_pending_full(now=1010.0) == ("Which?", 1000.0)
    assert hands_store.take_pending_payload(now=5000.0) is None
    assert hands_store.expire_pending(now=5000.0) is None
    assert inbox.pending(env) == []


def test_long_ttl_question_is_not_expired_at_120s(env):
    hands_store.set_pending("Start build?", now=1000.0, payload={"ttl": 600})
    assert hands_store.expire_pending(now=1300.0) is None
    assert inbox.pending(env) == []


def test_inbox_failure_does_not_break_the_turn(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(inbox, "add", boom)
    hands_store.set_pending("Q?", now=1000.0)
    assert hands_store.take_pending_full(now=2000.0) is None
