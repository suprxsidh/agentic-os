"""The send is verified in WhatsApp's own message list; Return is pressed again if the text is missing."""
import subprocess

import pytest

from agentic_os import hands_whatsapp as wa

PAYLOAD = {"number": "+91 94444 55555", "text": "hello there", "name": "Suprasidh"}


class Fake:
    def __init__(self, front=True):
        self.calls, self.now, self.front = [], 0.0, front

    def run(self, argv, timeout=10):
        self.calls.append(list(argv))
        out = ""
        if argv[0] == "osascript" and "frontmost" in argv[2]:
            out = "WhatsApp\n" if self.front else "Finder\n"
        return subprocess.CompletedProcess(argv, 0, out, "")

    def sleep(self, s):
        self.now += s

    def clock(self):
        return self.now

    def presses(self):
        return sum(1 for c in self.calls if c[0] == "osascript" and "key code 36" in c[2])


@pytest.fixture
def fake(monkeypatch, tmp_path):
    f = Fake()
    monkeypatch.setattr(wa, "RUNNER", f.run)
    monkeypatch.setattr(wa, "SLEEP", f.sleep)
    monkeypatch.setattr(wa, "CLOCK", f.clock)
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    return f


def test_confirmed_on_first_press(fake, monkeypatch):
    monkeypatch.setattr(wa, "SENT_CHECK", lambda text, since: True)
    assert wa._send(PAYLOAD) == "Sent to Suprasidh"
    assert fake.presses() == 1


def test_missing_then_present_presses_again_once(fake, monkeypatch):
    answers = iter([False] * 7 + [True])  # first press: never seen within 3 s; second press: seen
    monkeypatch.setattr(wa, "SENT_CHECK", lambda text, since: next(answers))
    assert wa._send(PAYLOAD) == "Sent to Suprasidh"
    assert fake.presses() == 2


def test_never_seen_says_so_and_gives_up_after_three_presses(fake, monkeypatch):
    monkeypatch.setattr(wa, "SENT_CHECK", lambda text, since: False)
    out = wa._send(PAYLOAD)
    assert "did not send" in out and "press Return yourself" in out
    assert fake.presses() == wa.MAX_PRESSES


def test_check_unavailable_trusts_the_press(fake, monkeypatch):
    monkeypatch.setattr(wa, "SENT_CHECK", lambda text, since: None)
    assert wa._send(PAYLOAD) == "Sent to Suprasidh"
    assert fake.presses() == 1


def test_no_second_press_if_whatsapp_lost_focus(fake, monkeypatch):
    def lose_focus(text, since):
        fake.front = False
        return False
    monkeypatch.setattr(wa, "SENT_CHECK", lose_focus)
    out = wa._send(PAYLOAD)
    assert "did not send" in out and fake.presses() == 1  # never types Return into another app


def test_db_check_reads_nothing_when_file_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(wa, "WA_CHAT_DB", tmp_path / "nope.sqlite")
    assert wa._sent_in_db("x", 0) is None
