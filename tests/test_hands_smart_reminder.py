"""Smart reminders block N3: the `reminder` tool takes a fuzzy deadline.
Spec: docs/superpowers/specs/2026-11-28-smart-reminders-design.md (Capture).
"""
from datetime import datetime

import pytest

from agentic_os import hands, hands_mac as hm, nudges
from agentic_os.hands_store import ArgError

FAKE_NOW = datetime(2026, 11, 28, 10, 0, 0)


@pytest.fixture
def brain(tmp_path, monkeypatch):
    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(hm, "RUNNER", no_real)
    monkeypatch.setattr(hm, "NOW", lambda: FAKE_NOW)
    root = tmp_path / "brain"
    monkeypatch.setenv("AGENTIC_BRAIN", str(root))
    return root


def test_fuzzy_deadline_writes_tagged_task_and_row(brain):
    out = hm.reminder({"text": "Plan a workout gameplan", "deadline": "2026-12-31",
                       "effort": "M", "first_step": "list the exercises"})
    rows = nudges.load_all(brain)
    assert len(rows) == 1
    nid, row = next(iter(rows.items()))
    assert row["deadline"] == "2026-12-31"
    assert row["start"] == "2026-11-28"
    assert row["effort"] == "M"
    assert row["first_step"] == "list the exercises"
    assert row["state"] == "active"
    line = (brain / "tasks" / "personal.md").read_text().splitlines()[-1]
    assert line.startswith("- [ ] Plan a workout gameplan")
    assert "!2026-12-31" in line
    assert f"#nudge-{nid}" in line
    assert out.startswith("Saved. Deadline 31 Dec; first nudge ")


def test_reply_names_first_nudge_from_the_plan(brain):
    out = hm.reminder({"text": "x", "deadline": "2026-12-01", "effort": "S"})
    # d0 = 3: nudges where days left = 1 (Nov 30) and 0 (Dec 1)
    assert out == "Saved. Deadline 1 Dec; first nudge 30 Nov."


def test_effort_defaults_to_m(brain):
    hm.reminder({"text": "x", "deadline": "2026-12-31"})
    assert next(iter(nudges.load_all(brain).values()))["effort"] == "M"


def test_deadline_today_is_allowed(brain):
    out = hm.reminder({"text": "x", "deadline": "2026-11-28"})
    assert out == "Saved. Deadline 28 Nov; first nudge 28 Nov."


def test_past_deadline_is_refused_and_writes_nothing(brain):
    with pytest.raises(ArgError, match="deadline"):
        hm.reminder({"text": "x", "deadline": "2026-11-27"})
    assert nudges.load_all(brain) == {}
    assert not (brain / "tasks" / "personal.md").exists()


@pytest.mark.parametrize("bad", ["next week", "2026-13-01", "", "31/12/2026"])
def test_bad_deadline_is_refused(brain, bad):
    with pytest.raises(ArgError, match="ISO date"):
        hm.reminder({"text": "x", "deadline": bad})
    assert nudges.load_all(brain) == {}


def test_bad_effort_is_refused(brain):
    with pytest.raises(ArgError, match="effort"):
        hm.reminder({"text": "x", "deadline": "2026-12-31", "effort": "XL"})
    assert nudges.load_all(brain) == {}


def test_exact_time_within_24h_keeps_the_notification_path(brain, monkeypatch):
    calls = []
    monkeypatch.setattr(hm, "_notify_in", lambda msg, delay: calls.append((msg, delay)))
    out = hm.reminder({"text": "call mum", "when": "2026-11-28T10:30:00", "deadline": "2026-12-31"})
    assert calls == [("call mum", "30m")]
    assert out.startswith("reminder in 30 min")
    assert nudges.load_all(brain) == {}


def test_exact_time_beyond_24h_with_deadline_is_smart(brain):
    out = hm.reminder({"text": "x", "when": "2026-12-05T09:00:00", "deadline": "2026-12-31"})
    assert out.startswith("Saved. Deadline 31 Dec")
    assert len(nudges.load_all(brain)) == 1


def test_no_when_and_no_deadline_is_refused(brain):
    with pytest.raises(ArgError):
        hm.reminder({"text": "x"})


def test_plain_dated_reminder_still_makes_a_plain_task(brain):
    hm.reminder({"text": "renew passport", "when": "2026-12-05T09:00:00"})
    assert nudges.load_all(brain) == {}
    assert (brain / "tasks" / "personal.md").read_text().splitlines()[-1] == "- [ ] renew passport !2026-12-05"


# ---- schema in hands.py ----
def test_schema_accepts_new_fields_and_when_is_optional():
    args = {"text": "x", "deadline": "2026-12-31", "effort": "L", "first_step": "open the doc"}
    hands._check_args("reminder", args)


def test_schema_rejects_bad_effort_value():
    with pytest.raises(ArgError, match="effort"):
        hands._check_args("reminder", {"text": "x", "deadline": "2026-12-31", "effort": "huge"})


def test_schema_rejects_unknown_arg():
    with pytest.raises(ArgError, match="unexpected"):
        hands._check_args("reminder", {"text": "x", "deadline": "2026-12-31", "nag": "yes"})


def test_prompt_teaches_the_fuzzy_deadline_fields():
    for word in ("deadline", "effort", "first_step"):
        assert word in hands.RULES
