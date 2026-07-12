from agentic_os.canary import CanaryResult, run_canary
from agentic_os.providers import ChatMessage, ProviderError


class EchoAdapter:
    def complete(self, tier, system, messages):
        return messages[-1].content


class StaleAdapter:
    def complete(self, tier, system, messages):
        return "cached answer about calendars"


class EmptyAdapter:
    def complete(self, tier, system, messages):
        return ""


class ErrorAdapter:
    def complete(self, tier, system, messages):
        raise ProviderError("boom")


def test_echo_check_passes_when_nonce_returned():
    results = run_canary({"gemini": EchoAdapter()}, nonce="KIWI555")
    echo = next(r for r in results if r.check == "echo")
    assert echo.passed
    assert echo.provider == "gemini"


def test_echo_check_fails_on_stale_reply():
    results = run_canary({"gemini": StaleAdapter()}, nonce="KIWI555")
    echo = next(r for r in results if r.check == "echo")
    assert not echo.passed
    assert echo.provider == "gemini"


def test_plain_text_check_passes_when_text_present():
    results = run_canary({"gemini": EchoAdapter()}, nonce="KIWI555")
    plain = next(r for r in results if r.check == "plain_text")
    assert plain.passed
    assert plain.provider == "gemini"


def test_plain_text_check_fails_on_empty_reply():
    results = run_canary({"gemini": EmptyAdapter()}, nonce="KIWI555")
    plain = next(r for r in results if r.check == "plain_text")
    assert not plain.passed
    assert plain.provider == "gemini"


def test_error_check_records_provider_error():
    results = run_canary({"gemini": ErrorAdapter()}, nonce="KIWI555")
    echo = next(r for r in results if r.check == "echo")
    plain = next(r for r in results if r.check == "plain_text")
    assert not echo.passed
    assert "boom" in echo.detail
    assert not plain.passed
    assert "boom" in plain.detail


def test_all_pass_end_to_end():
    results = run_canary({"a": EchoAdapter(), "b": EchoAdapter()}, nonce="KIWI555")
    assert len(results) == 4  # 2 providers x 2 checks
    assert all(r.passed for r in results)
    # Verify provider/check pairing
    pairs = {(r.provider, r.check) for r in results}
    expected_pairs = {
        ("a", "echo"),
        ("a", "plain_text"),
        ("b", "echo"),
        ("b", "plain_text"),
    }
    assert pairs == expected_pairs
