"""hands.prewarm asks the broker for one ready process with the same key a real command uses."""
from agentic_os import hands
from agentic_os.providers import claude_warm


class Spy:
    def __init__(self):
        self.calls = []

    def warm(self, model, system, timeout=3.0):
        self.calls.append((model, system))
        return True


def _setup(monkeypatch, order="claude_cli"):
    spy = Spy()
    monkeypatch.setattr(claude_warm, "_shared", spy)
    monkeypatch.setenv("PROVIDER_ORDER", order)
    monkeypatch.delenv("CLAUDE_CLI_WARM", raising=False)
    monkeypatch.delenv("HANDS_STUB_REPLY", raising=False)
    monkeypatch.setattr(hands, "build_context", lambda: {"now": "x"})
    monkeypatch.setattr(hands, "build_system", lambda ctx: "RULES\nData: {\"now\": \"x\"}")
    return spy


def test_prewarm_uses_the_key_of_a_real_command(monkeypatch):
    spy = _setup(monkeypatch)
    assert hands.prewarm() is True
    system, _ = hands.split_data(hands.build_system({}), "")
    assert spy.calls == [("haiku", system)]


def test_prewarm_skips_when_warm_off_or_other_provider(monkeypatch):
    spy = _setup(monkeypatch)
    monkeypatch.setenv("CLAUDE_CLI_WARM", "0")
    assert hands.prewarm() is False
    monkeypatch.delenv("CLAUDE_CLI_WARM")
    monkeypatch.setenv("PROVIDER_ORDER", "gemini")
    assert hands.prewarm() is False
    assert spy.calls == []


def test_prewarm_never_raises(monkeypatch):
    _setup(monkeypatch)
    monkeypatch.setattr(hands, "build_context", lambda: 1 / 0)
    assert hands.prewarm() is False
