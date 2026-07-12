import json
from datetime import date

from agentic_os.distill import distill_conversation
from agentic_os.providers import ChatMessage

TODAY = date(2026, 7, 6)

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


def test_distill_appends_under_day_header(tmp_path):
    chain = _FakeChain("- moved standup to 14:00")
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    text = (tmp_path / "memories" / "chat_log.md").read_text()
    assert "## 2026-07-06" in text
    assert "- moved standup to 14:00" in text
    assert chain.calls[0][0] == "cheap"


def test_distill_reuses_existing_day_header(tmp_path):
    (tmp_path / "memories").mkdir(parents=True)
    (tmp_path / "memories" / "chat_log.md").write_text(
        "# Chat log\n\n## 2026-07-06\n- earlier convo\n"
    )
    distill_conversation(_FakeChain("- later convo"), tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    text = (tmp_path / "memories" / "chat_log.md").read_text()
    assert text.count("## 2026-07-06") == 1
    assert text.index("- earlier convo") < text.index("- later convo")


def test_no_llm_call_without_a_real_exchange(tmp_path):
    chain = _FakeChain("- should never appear")
    distill_conversation(chain, tmp_path, [], TODAY, tmp_path / "state")
    distill_conversation(chain, tmp_path, [ChatMessage(role="user", content="hi")], TODAY, tmp_path / "state")
    assert chain.calls == []
    assert not (tmp_path / "memories" / "chat_log.md").exists()


def test_every_failure_is_silent(tmp_path):
    distill_conversation(_ExplodingChain(), tmp_path, EXCHANGE, TODAY, tmp_path / "state")  # must not raise
    assert not (tmp_path / "memories" / "chat_log.md").exists()


def test_empty_summary_writes_nothing(tmp_path):
    distill_conversation(_FakeChain("   \n"), tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    assert not (tmp_path / "memories" / "chat_log.md").exists()


def test_distill_filters_out_non_bullet_lines(tmp_path):
    # the gateway sometimes ignores the system prompt and returns chatter
    # instead of bullets; only lines matching distill's own contract should
    # ever reach chat_log.md
    chain = _FakeChain(
        "Let me know what you'd like to do!\n"
        "- moved standup to 14:00\n"
        "To help you clarify, what calendar system are you using?\n"
        "- cancelled dentist appointment"
    )
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    text = (tmp_path / "memories" / "chat_log.md").read_text()
    assert "- moved standup to 14:00" in text
    assert "- cancelled dentist appointment" in text
    assert "Let me know" not in text
    assert "what calendar system" not in text


def test_distill_writes_nothing_when_no_lines_are_bullets(tmp_path):
    chain = _FakeChain(
        "To help you move or create this event, could you clarify:\n"
        "1. What calendar system are you using?"
    )
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, tmp_path / "state")
    assert not (tmp_path / "memories" / "chat_log.md").exists()


def _read_status(state_dir):
    return json.loads((state_dir / "distill_status.json").read_text())


def test_breadcrumb_records_written_outcome(tmp_path):
    state_dir = tmp_path / "state"
    distill_conversation(
        _FakeChain("- moved standup to 14:00"), tmp_path, EXCHANGE, TODAY, state_dir
    )
    status = _read_status(state_dir)
    assert status == {"date": "2026-07-06", "outcome": "written"}


def test_breadcrumb_records_no_exchange_outcome(tmp_path):
    state_dir = tmp_path / "state"
    distill_conversation(_FakeChain("- unused"), tmp_path, [], TODAY, state_dir)
    status = _read_status(state_dir)
    assert status == {"date": "2026-07-06", "outcome": "no_exchange"}


def test_breadcrumb_records_empty_outcome(tmp_path):
    state_dir = tmp_path / "state"
    distill_conversation(_FakeChain("   \n"), tmp_path, EXCHANGE, TODAY, state_dir)
    status = _read_status(state_dir)
    assert status == {"date": "2026-07-06", "outcome": "empty"}


def test_breadcrumb_records_no_bullets_outcome(tmp_path):
    state_dir = tmp_path / "state"
    chain = _FakeChain("Let me know what you'd like to do!")
    distill_conversation(chain, tmp_path, EXCHANGE, TODAY, state_dir)
    status = _read_status(state_dir)
    assert status == {"date": "2026-07-06", "outcome": "no_bullets"}


def test_breadcrumb_records_error_outcome(tmp_path):
    state_dir = tmp_path / "state"
    distill_conversation(_ExplodingChain(), tmp_path, EXCHANGE, TODAY, state_dir)
    status = _read_status(state_dir)
    assert status["date"] == "2026-07-06"
    assert status["outcome"].startswith("error: ")
    assert "provider down" in status["outcome"]
