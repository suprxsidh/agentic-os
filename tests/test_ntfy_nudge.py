"""N9: the smart-reminder buzz text is a fixed, allowlisted ntfy text."""
import pytest

from agentic_os import ntfy, nudge_send


@pytest.fixture(autouse=True)
def _state(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    monkeypatch.setattr(ntfy, "sign_body", lambda text, now=None: text)


@pytest.fixture
def posts(monkeypatch):
    sent = []

    class R:
        def raise_for_status(self):
            pass

    monkeypatch.setattr(ntfy.httpx, "post", lambda url, **kw: sent.append((url, kw)) or R())
    return sent


def test_nudge_text_is_fixed_and_known():
    assert ntfy.NUDGE_TEXT == "Kai has a reminder"
    assert ntfy.NUDGE_TEXT in ntfy.KNOWN_TEXTS


def test_nudge_send_and_ntfy_use_the_same_text():
    assert nudge_send.NUDGE_TEXT == ntfy.NUDGE_TEXT


def test_nudge_alert_is_posted(monkeypatch, posts):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    assert ntfy.alert(ntfy.NUDGE_TEXT, force=True) is True
    assert posts[0][1]["content"] == b"Kai has a reminder"


def test_other_text_is_still_refused(monkeypatch, posts):
    monkeypatch.setenv("NTFY_TOPIC", "abc")
    assert ntfy.alert("Kai has a reminder: buy milk", force=True) is False
    assert posts == []
