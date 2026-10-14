import json
from datetime import date

from agentic_os.distill import distill_conversation
from agentic_os.providers import ChatMessage

TODAY = date(2026, 7, 6)  # a Monday
JOURNAL = "kai/journal/2026-07-06.md"

EXCHANGE = [
    ChatMessage(role="user", content="move standup to 2"),
    ChatMessage(role="assistant", content="proposed the move"),
]


class _FakeChain:
    def __init__(self, reply):
        self._reply = reply
        self.calls = []

    def complete(self, tier, system, messages):
        self.calls.append((tier, list(messages)))
        return self._reply


class _ExplodingChain:
    def complete(self, tier, system, messages):
        raise RuntimeError("provider down")


class _SequenceChain:
    """Returns one reply per call, in order — for testing the retry path."""

    def __init__(self, replies):
        self._replies = list(replies)
        self.calls = []

    def complete(self, tier, system, messages):
        self.calls.append((tier, list(messages)))
        return self._replies[len(self.calls) - 1]


def test_distill_writes_journal_file_with_weekday_header(tmp_path):
    chain = _FakeChain("- he moved standup to 14:00")
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    text = (tmp_path / JOURNAL).read_text()
    assert text.startswith("# 2026-07-06 (Monday)\n")
    assert "- he moved standup to 14:00" in text
    assert chain.calls[0][0] == "cheap"


def test_distill_appends_to_same_day_without_duplicate_header(tmp_path):
    p = tmp_path / JOURNAL
    p.parent.mkdir(parents=True)
    p.write_text("# 2026-07-06 (Monday)\n\n- earlier convo\n")
    distill_conversation(_FakeChain("- later convo"), tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    text = p.read_text()
    assert text.count("# 2026-07-06") == 1
    assert text.index("- earlier convo") < text.index("- later convo")


def test_distill_no_longer_touches_chat_log(tmp_path):
    distill_conversation(
        _FakeChain("- he moved standup"), tmp_path, EXCHANGE, TODAY, tmp_path / "state"
    )
    assert not (tmp_path / "memories" / "chat_log.md").exists()


def test_no_llm_call_without_a_real_exchange(tmp_path):
    chain = _FakeChain("- should never appear")
    distill_conversation(chain, tmp_path, [], TODAY, tmp_path / "state")
    distill_conversation(
        chain, tmp_path, [ChatMessage(role="user", content="hi")], TODAY, tmp_path / "state"
    )
    assert chain.calls == []
    assert not (tmp_path / "kai").exists()


def test_every_failure_is_silent(tmp_path):
    distill_conversation(_ExplodingChain(), tmp_path, EXCHANGE, TODAY, tmp_path / "state")  # must not raise
    assert not (tmp_path / "kai").exists()


def test_empty_summary_writes_nothing(tmp_path):
    distill_conversation(_FakeChain("   \n"), tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    assert not (tmp_path / JOURNAL).exists()


def test_distill_filters_out_non_bullet_lines(tmp_path):
    # the gateway sometimes ignores the system prompt and returns chatter
    # instead of bullets; only lines matching distill's own contract should
    # ever reach the journal
    chain = _FakeChain(
        "Let me know what you'd like to do!\n"
        "- he moved standup to 14:00\n"
        "To help you clarify, what calendar system are you using?\n"
        "- he cancelled the dentist appointment"
    )
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    text = (tmp_path / JOURNAL).read_text()
    assert "- he moved standup to 14:00" in text
    assert "- he cancelled the dentist appointment" in text
    assert "Let me know" not in text
    assert "what calendar system" not in text


def test_distill_writes_nothing_when_no_lines_are_bullets(tmp_path):
    chain = _FakeChain(
        "To help you move or create this event, could you clarify:\n"
        "1. What calendar system are you using?"
    )
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    assert not (tmp_path / JOURNAL).exists()


def test_distill_commits_kai_paths(tmp_path, monkeypatch):
    committed = {}

    def fake_commit(root, state_file, message, paths=("tasks",)):
        committed.update(root=root, message=message, paths=paths)
        return True

    monkeypatch.setattr("agentic_os.distill.maybe_commit", fake_commit)
    distill_conversation(
        _FakeChain("- he moved standup"), tmp_path, EXCHANGE, TODAY, tmp_path / "state"
    )
    assert committed["paths"] == ("kai",)
    assert committed["message"].startswith("agentd:")


def test_distill_survives_commit_failure(tmp_path, monkeypatch):
    def exploding_commit(*a, **k):
        raise RuntimeError("git broke")

    monkeypatch.setattr("agentic_os.distill.maybe_commit", exploding_commit)
    distill_conversation(
        _FakeChain("- he moved standup"), tmp_path, EXCHANGE, TODAY, tmp_path / "state"
    )
    # journal written despite commit failure; breadcrumb still "written"
    assert (tmp_path / JOURNAL).exists()
    assert _read_status(tmp_path / "state")["outcome"] == "written"


def _read_status(state_dir):
    return json.loads((state_dir / "distill_status.json").read_text())


def test_breadcrumb_records_written_outcome(tmp_path):
    state_dir = tmp_path / "state"
    distill_conversation(_FakeChain("- he moved standup"), tmp_path, EXCHANGE, TODAY, state_dir)
    assert _read_status(state_dir) == {"date": "2026-07-06", "outcome": "written"}


def test_breadcrumb_records_no_exchange_outcome(tmp_path):
    state_dir = tmp_path / "state"
    distill_conversation(_FakeChain("- unused"), tmp_path, [], TODAY, state_dir)
    assert _read_status(state_dir) == {"date": "2026-07-06", "outcome": "no_exchange"}


def test_breadcrumb_records_empty_outcome(tmp_path):
    state_dir = tmp_path / "state"
    distill_conversation(_FakeChain("   \n"), tmp_path, EXCHANGE, TODAY, state_dir)
    assert _read_status(state_dir) == {"date": "2026-07-06", "outcome": "empty"}


def test_breadcrumb_records_no_bullets_outcome(tmp_path):
    state_dir = tmp_path / "state"
    chain = _FakeChain("Let me know what you'd like to do!")
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, state_dir)
    assert _read_status(state_dir) == {"date": "2026-07-06", "outcome": "no_bullets"}


def test_distill_skips_journal_write_for_trivial_exchange_sentinel(tmp_path):
    # regression: haiku ignores "output only bullet lines" on thin exchanges
    # (a greeting, "thanks") and asks a clarifying question instead, which
    # used to land as an indistinguishable-from-buggy "no_bullets" outcome
    # (reproduced live 2026-07-15). The system prompt now asks the model to
    # emit an explicit sentinel for trivial exchanges instead of guessing.
    state_dir = tmp_path / "state"
    chain = _FakeChain("SKIP: nothing substantive")
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, state_dir)
    assert not (tmp_path / JOURNAL).exists()
    assert _read_status(state_dir) == {"date": "2026-07-06", "outcome": "skipped"}


def test_distill_retries_once_after_noncompliant_reply_then_writes_bullets(tmp_path):
    # live repro (2026-07-15) showed haiku sometimes ignores the sentinel
    # instruction on the first try and asks for "the real transcript"
    # instead — but complies once told, in a follow-up turn, that the
    # transcript it already has is the complete one. One bounded retry.
    chain = _SequenceChain([
        "Could you share the full transcript between Suprasidh and Kai?",
        "- he moved standup to 14:00",
    ])
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    assert "- he moved standup to 14:00" in (tmp_path / JOURNAL).read_text()
    assert len(chain.calls) == 2


def test_distill_retries_once_then_gets_skip_sentinel(tmp_path):
    state_dir = tmp_path / "state"
    chain = _SequenceChain([
        "I need the actual transcript content to summarize.",
        "SKIP: nothing substantive",
    ])
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, state_dir)
    assert not (tmp_path / JOURNAL).exists()
    assert _read_status(state_dir) == {"date": "2026-07-06", "outcome": "skipped"}
    assert len(chain.calls) == 2


def test_distill_gives_up_after_one_retry_still_noncompliant(tmp_path):
    # bounded retry, not a loop — must not hammer the provider indefinitely
    state_dir = tmp_path / "state"
    chain = _SequenceChain([
        "Could you share more context?",
        "I still need more context to help with that, sorry.",
    ])
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, state_dir)
    assert not (tmp_path / JOURNAL).exists()
    assert _read_status(state_dir) == {"date": "2026-07-06", "outcome": "no_bullets"}
    assert len(chain.calls) == 2


def test_breadcrumb_records_error_outcome(tmp_path):
    state_dir = tmp_path / "state"
    distill_conversation(_ExplodingChain(), tmp_path, EXCHANGE, TODAY, state_dir)
    status = _read_status(state_dir)
    assert status["date"] == "2026-07-06"
    assert status["outcome"].startswith("error: ")


def test_distill_sends_transcript_as_single_user_message(tmp_path):
    # regression: history passed as real turns made models continue the
    # roleplay instead of distilling (reproduced live on gemini 2026-07-15)
    chain = _FakeChain("- did a thing\n")
    distill_conversation(chain, tmp_path, EXCHANGE, date(2026, 7, 15), tmp_path)
    tier, messages = chain.calls[0]
    assert len(messages) == 1
    assert messages[0].role == "user"
    assert "TRANSCRIPT" in messages[0].content
    assert "Suprasidh:" in messages[0].content
    assert "Kai:" in messages[0].content


# --- repeat suppression + proof a new entry is written ---------------------

def test_new_day_writes_new_journal_entry_end_to_end(tmp_path):
    day = date(2026, 10, 14)
    chain = _FakeChain("- he chose to keep the work key as primary")
    distill_conversation(chain, tmp_path, EXCHANGE, day, tmp_path / "state")
    text = (tmp_path / "kai/journal/2026-10-14.md").read_text()
    assert text.startswith("# 2026-10-14 (Wednesday)\n")
    assert "- he chose to keep the work key as primary" in text
    assert _read_status(tmp_path / "state")["outcome"] == "written"


def test_reworded_repeat_of_logged_fact_is_not_appended(tmp_path):
    first = "- He completed the Nothing Headphone spatial audio PoC follow-up and decided not to continue it."
    reword = "- He completed follow-up on Nothing Headphone spatial audio PoC and decided not to continue it."
    distill_conversation(_FakeChain(first), tmp_path, EXCHANGE, TODAY, tmp_path / "s")
    chain = _FakeChain(reword + "\n- he booked a dentist visit for Friday")
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, tmp_path / "s")
    text = (tmp_path / JOURNAL).read_text()
    assert text.count("Nothing Headphone") == 1
    assert "dentist visit" in text
    assert "ALREADY LOGGED TODAY" in chain.calls[0][1][0].content


def test_all_repeats_write_nothing_and_record_skipped(tmp_path):
    line = "- he moved standup to 14:00"
    distill_conversation(_FakeChain(line), tmp_path, EXCHANGE, TODAY, tmp_path / "s")
    before = (tmp_path / JOURNAL).read_text()
    distill_conversation(_FakeChain(line), tmp_path, EXCHANGE, TODAY, tmp_path / "s")
    assert (tmp_path / JOURNAL).read_text() == before
    assert _read_status(tmp_path / "s")["outcome"] == "skipped"
