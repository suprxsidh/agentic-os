"""Dropped-intent audit 2026-11-26, items 1, 5, 6, 8, 10. Written from the item text, not from the code.

1 mac_control volume: relative "direction plus steps", like brightness.
5 transport volume: same form; a missing value is a clear error; schema accepts "up".
6 timer: seconds accepted; any rounding is said in the result.
8 next_event: "and N more" when events are hidden.
10 reminder: over 24 h the clock time is kept or the result says it was dropped.
"""
import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from agentic_os import hands, hands_brain as hb, hands_mac as hm, hands_tools as ht
from agentic_os.calendar_types import CalendarEvent
from agentic_os.hands_store import HandsError

NOW = datetime(2026, 11, 18, 10, 0, 0)
S = ["/fake/sonora"]


class Fake:
    def __init__(self):
        self.calls, self.volume_reads, self.osa_out = [], [], ""

    def __call__(self, argv, timeout=10):
        self.calls.append(list(argv))
        out = ""
        if argv[:1] == S and argv[1:] == ["volume"]:
            out = self.volume_reads.pop(0) if self.volume_reads else ""
        if argv[:1] == ["osascript"]:
            out = self.osa_out
        return subprocess.CompletedProcess(argv, 0, out, "")


@pytest.fixture
def fake(tmp_path, monkeypatch):
    f = Fake()
    monkeypatch.setattr(hm, "RUNNER", f)
    monkeypatch.setattr(ht, "RUNNER", f)
    monkeypatch.setattr(hm, "NOW", lambda: NOW)
    monkeypatch.setenv("HANDS_SONORA_BIN", "/fake/sonora")
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    return f


def osa_scripts(f):
    return [c[2] for c in f.calls if c[0] == "osascript"]


# ---- 1: mac_control volume ----
@pytest.mark.parametrize("value,steps,delta", [("up", None, "+ (10)"), ("up", 2, "+ (20)"),
                                               ("down", 3, "+ (-30)"), ("up", 10, "+ (100)")])
def test_mac_volume_relative_steps(fake, value, steps, delta):
    out = hm.mac_control({"action": "volume", "value": value, "steps": steps})
    (script,) = osa_scripts(fake)
    assert delta in script
    assert value in out


def test_mac_volume_steps_count_matters(fake):
    hm.mac_control({"action": "volume", "value": "up", "steps": 2})
    hm.mac_control({"action": "volume", "value": "up"})
    a, b = osa_scripts(fake)
    assert a != b


@pytest.mark.parametrize("bad", ["up 0", "up 11", "down 99", "up two", "louder", "up 2 3", "up 2"])
def test_mac_volume_bad_relative_rejected_before_any_command(fake, bad):
    with pytest.raises(HandsError):
        hm.mac_control({"action": "volume", "value": bad})
    assert fake.calls == []


def test_mac_volume_reports_before_after_and_limit(fake):
    fake.osa_out = "50,70"
    assert "50 to 70" in hm.mac_control({"action": "volume", "value": "up", "steps": 2})
    fake.osa_out = "90,100"
    out = hm.mac_control({"action": "volume", "value": "up", "steps": 3})
    assert "100" in out and "stopped" in out  # the clamp is said, not silent
    fake.osa_out = "10,0"
    assert "stopped" in hm.mac_control({"action": "volume", "value": "down", "steps": 5})


def test_mac_volume_absolute_still_works(fake):
    hm.mac_control({"action": "volume", "value": "35"})
    (script,) = osa_scripts(fake)
    assert "set volume output volume 35\n" in script


def test_rules_and_schema_describe_volume_steps():
    text = hands.RULES
    assert "up or down" in text and "steps field" in text
    assert "seconds" in text  # item 6 wording


# ---- 5: transport volume ----
def test_transport_volume_up_sonora_running(fake):
    fake.volume_reads = ["40", "60"]
    out = ht.transport({"action": "volume", "value": "up", "steps": 2})
    assert S + ["volume", "+20"] in fake.calls
    assert "40 to 60" in out


def test_transport_volume_down_default_one_step(fake):
    fake.volume_reads = ["40", "30"]
    ht.transport({"action": "volume", "value": "down"})
    assert S + ["volume", "-10"] in fake.calls


def test_transport_volume_limit_is_said(fake):
    fake.volume_reads = ["95", "100"]
    assert "stopped" in ht.transport({"action": "volume", "value": "up"})


def test_transport_volume_relative_sonora_closed_uses_mac_not_sonora(fake, monkeypatch):
    monkeypatch.setattr(ht, "sonora_running", lambda *a, **k: False)
    out = ht.transport({"action": "volume", "value": "up"})
    assert osa_scripts(fake) and "+ (10)" in osa_scripts(fake)[0]
    assert not [c for c in fake.calls if c[0] == S[0] and "volume" in c]
    assert "Mac volume" in out


@pytest.mark.parametrize("sonora_up", [True, False])
def test_transport_volume_missing_value_is_an_error_and_runs_nothing(fake, monkeypatch, sonora_up):
    monkeypatch.setattr(ht, "sonora_running", lambda *a, **k: sonora_up)
    with pytest.raises(HandsError, match="volume needs a value"):
        ht.transport({"action": "volume"})
    assert fake.calls == []


@pytest.mark.parametrize("bad", ["40", "louder", "up 0", "up 11", "sideways"])
def test_transport_volume_bad_text_rejected(fake, bad):
    with pytest.raises(HandsError):
        ht.transport({"action": "volume", "value": bad})
    assert fake.calls == []


def test_transport_next_rejects_text_count(fake):
    with pytest.raises(HandsError):
        ht.transport({"action": "next", "value": "up"})


def _reply(step):
    return json.dumps({"steps": [dict(step, covers="x")], "say": "", "actions_heard": 1, "filler": []})


def test_reply_check_accepts_up_and_rejects_missing_or_bad(fake):
    ok = hands.parse_reply(_reply({"tool": "transport", "args": {"action": "volume", "value": "up"}}))
    assert ok["steps"][0]["args"]["value"] == "up"
    hands.parse_reply(_reply({"tool": "transport", "args": {"action": "volume", "value": 30}}))
    for args in ({"action": "volume"}, {"action": "volume", "value": "40"}, {"action": "volume", "value": True}):
        with pytest.raises(HandsError):
            hands.parse_reply(_reply({"tool": "transport", "args": args}))


def test_system_prompt_builds_with_union_type():
    assert "int or str" in hands.build_system({})


# ---- 6: timer ----
@pytest.mark.parametrize("args,delay", [({"seconds": 30}, "30s"), ({"minutes": 5}, "5m"),
                                        ({"minutes": 2, "seconds": 30}, "150s"), ({"seconds": 120}, "2m"),
                                        ({"seconds": 90, "label": "tea"}, "90s")])
def test_timer_delay_is_exact(fake, args, delay):
    hm.timer(args)
    (call,) = fake.calls
    assert call[call.index("-in") + 1] == delay


def test_timer_result_states_seconds(fake):
    assert "30 s" in hm.timer({"seconds": 30})
    out = hm.timer({"minutes": 2, "seconds": 30})
    assert "2 min" in out and "30 s" in out


def test_timer_needs_some_duration_and_checks_range(fake):
    for bad in ({}, {"seconds": 0}, {"seconds": -5}, {"minutes": 0}, {"seconds": 36001}, {"seconds": True}):
        with pytest.raises(HandsError):
            hm.timer(bad)
    assert fake.calls == []


def test_timer_schema_accepts_seconds_only():
    hands.parse_reply(_reply({"tool": "timer", "args": {"seconds": 30}}))


# ---- 8: next_event ----
def _events(n):
    return [CalendarEvent(title=f"E{i}", start=NOW + timedelta(hours=i + 1),
                          end=NOW + timedelta(hours=i + 2), calendar_name="Home") for i in range(n)]


@pytest.fixture
def cal(monkeypatch):
    holder = {"ev": []}
    monkeypatch.setattr(hb, "CALENDAR_READER", lambda d, days: list(holder["ev"]))
    monkeypatch.setattr(hb, "NOW", lambda: NOW)
    return holder


@pytest.mark.parametrize("n,more", [(4, 1), (5, 2), (9, 6)])
def test_next_event_says_how_many_more(cal, n, more):
    cal["ev"] = _events(n)
    out = hb.next_event({"days": 3}).splitlines()
    assert out[-1] == f"and {more} more"
    assert len(out) == 4


@pytest.mark.parametrize("n", [1, 2, 3])
def test_next_event_no_more_line_when_all_shown(cal, n):
    cal["ev"] = _events(n)
    out = hb.next_event({"days": 3})
    assert "more" not in out and len(out.splitlines()) == n


# ---- 10: reminder over 24 h ----
def test_reminder_far_keeps_or_says_time(fake, tmp_path):
    out = hm.reminder({"text": "renew passport", "when": "2026-11-25T09:30:00"})
    tasks = (tmp_path / "brain" / "tasks" / "personal.md").read_text()
    assert "09:30" in out or "09:30" in tasks  # time kept, or the result says so
    assert "not kept" in out.lower() or "09:30" in tasks
    assert "2026-11-25" in out


def test_reminder_far_midnight_loses_nothing(fake):
    out = hm.reminder({"text": "x", "when": "2026-11-25T00:00:00"})
    assert "not kept" not in out.lower()


def test_reminder_within_day_says_rounding(fake):
    out = hm.reminder({"text": "x", "when": "2026-11-18T10:00:30"})
    assert "rounded" in out
    out2 = hm.reminder({"text": "x", "when": "2026-11-18T10:30:00"})
    assert "rounded" not in out2
