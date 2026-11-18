"""Candidates are ordered by how often he writes to them; one clear favourite wins; stale confirms leave no orphans."""
import os
import subprocess
import sys
import time

import pytest

from agentic_os import hands, hands_whatsapp as wa

PH = [{"label": "mobile", "value": "+91 90000 00001"}]


def person(name):
    return {"name": name, "nickname": "", "phones": PH}


HRISHI, RISHI, RISHABH = person("Hrishikesh Khandeshe CH21"), person("Rishi me 22"), person("Rishikesh Rao")
ALL = [RISHI, RISHABH, HRISHI]


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: ALL)


def freq(monkeypatch, **counts):
    monkeypatch.setattr(wa, "FREQ_READER", lambda: {wa._squash(k.replace("_", " ")): v for k, v in counts.items()})


def test_rishi_also_finds_hrishikesh(monkeypatch):
    names = [c["name"] for c in wa._candidates(ALL, "Rishi")]
    assert "Hrishikesh Khandeshe CH21" in names and "Rishi me 22" in names


def test_one_clear_favourite_is_picked(monkeypatch):
    freq(monkeypatch, Hrishikesh_Khandeshe_CH21=2197, Rishi_me_22=0)
    assert wa.whatsapp_send({"contact": "Rishi", "text": "hi"}) == "Send to Hrishikesh Khandeshe CH21: hi?"


def test_close_call_asks_in_frequency_order(monkeypatch):
    freq(monkeypatch, Hrishikesh_Khandeshe_CH21=300, Rishikesh_Rao=200, Rishi_me_22=5)
    with pytest.raises(wa.HandsError) as err:
        wa.whatsapp_send({"contact": "Rishi", "text": "hi"})
    msg = str(err.value)
    assert msg.index("Hrishikesh") < msg.index("Rishikesh") < msg.index("Rishi me 22")


def test_no_history_still_asks_instead_of_guessing(monkeypatch):
    freq(monkeypatch)
    with pytest.raises(wa.HandsError):
        wa.whatsapp_send({"contact": "Rishi", "text": "hi"})


def test_closest_names_are_in_frequency_order(monkeypatch):
    freq(monkeypatch, Rishikesh_Rao=900, Rishi_me_22=3)
    near = wa.closest_names(ALL, "Rishi")
    assert near.index("Rishikesh Rao") < near.index("Rishi me 22")


def test_exact_full_name_never_widens(monkeypatch):
    assert [c["name"] for c in wa._candidates(ALL, "Rishi me 22")] == ["Rishi me 22"]


def test_front_app_comes_back_even_when_the_notification_was_front(monkeypatch, tmp_path):
    calls, state, t = [], {"opened": False}, [0.0]

    def run(argv, timeout=10):
        calls.append(list(argv))
        out = ""
        if argv[0] == "open":
            state["opened"] = True
        if argv[0] == "osascript" and "frontmost" in argv[2]:
            out = "WhatsApp\n" if state["opened"] else "NotificationCenter\n"
        return subprocess.CompletedProcess(argv, 0, out, "")
    monkeypatch.setattr(wa, "RUNNER", run)
    monkeypatch.setattr(wa, "SLEEP", lambda s: t.__setitem__(0, t[0] + s))  # time must move, or a wait never ends
    monkeypatch.setattr(wa, "CLOCK", lambda: t[0])
    monkeypatch.setattr(wa, "SENT_CHECK", lambda text, since: True)
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "log.jsonl"))
    wa._front_file().parent.mkdir(parents=True, exist_ok=True)
    wa._front_file().write_text(f"{time.time()}\nArc\n")
    wa._send({"number": "+91 94444 55555", "text": "hi", "name": "X"})
    assert len(calls) < 40  # a runaway loop would grow this without end
    assert 'tell application "Arc" to activate' in calls[-1][2]


def test_stale_waiter_and_its_notifier_are_both_stopped(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_WAITER_FILE", str(tmp_path / "w.pid"))
    a = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"])
    b = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"])
    try:
        (tmp_path / "w.pid").write_text(f"{a.pid}\n{b.pid}")
        hands._become_the_only_waiter()
        for _ in range(30):
            if a.poll() is not None and b.poll() is not None:
                break
            time.sleep(0.1)
        assert a.poll() is not None and b.poll() is not None
        assert (tmp_path / "w.pid").read_text() == str(os.getpid())
    finally:
        a.kill()
        b.kill()
