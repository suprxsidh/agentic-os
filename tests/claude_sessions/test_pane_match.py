"""Phone bugs 1 to 3: pane-to-session match by hook events, pane `last`, phone-safe text."""
import json
import os
import time

import pytest

from agentic_os import claude_sessions as cs
from agentic_os import claude_transcripts as ct

SID = "aaaa1111-bbbb-2222-cccc-333344445555"
IDLE = "Some reply line\n\n" + "─" * 20 + "\n❯ \n" + "─" * 20 + "\n  ⏵⏵ accept edits on (shift+tab)"


@pytest.fixture
def tr(tmp_path, monkeypatch):
    proj = tmp_path / "projects"
    (proj / "-x").mkdir(parents=True)
    events = tmp_path / "events.jsonl"
    monkeypatch.setattr(ct, "PROJECTS_DIR", proj)
    monkeypatch.setattr(ct, "EVENTS_PATH", events)
    p = proj / "-x" / f"{SID}.jsonl"
    rows = [{"type": "user", "sessionId": SID, "cwd": "/somewhere/else", "isSidechain": False,
             "message": {"role": "user", "content": "q"}},
            {"type": "assistant", "sessionId": SID, "cwd": "/somewhere/else", "isSidechain": False,
             "message": {"role": "assistant", "content": [{"type": "text", "text": "transcript answer"}]}}]
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    t = time.time() - 100
    os.utime(p, (t, t))
    events.write_text("")
    return events


def _event(events, pane, sid, ts=1):
    with open(events, "a") as f:
        f.write(json.dumps({"ts": ts, "session_id": sid, "pane_id": pane, "cwd": "/somewhere/else",
                            "event": "Stop", "text": "x"}) + "\n")


def test_event_match_shows_session_once_as_pane_row(fake, tr):
    fake.panes = {1: dict(fake.panes[1], screen=IDLE)}      # pane cwd differs from the transcript cwd
    _event(tr, "1", "old-session-xxxxxxxx", ts=1)
    _event(tr, "1", SID, ts=2)                               # newest event wins
    rows = cs.phone_sessions()
    assert [r["kind"] for r in rows] == ["pane"]
    assert rows[0]["session_id"] == SID and rows[0]["last"] == "transcript answer"


def test_no_event_and_no_cwd_match_keeps_both_rows(fake, tr):
    fake.panes = {1: dict(fake.panes[1], screen=IDLE)}
    rows = cs.phone_sessions()
    assert sorted(r["kind"] for r in rows) == ["pane", "transcript"]


def test_unmatched_pane_last_is_line_above_input_divider(fake, tr):
    fake.panes = {1: dict(fake.panes[1], screen=IDLE)}
    row = next(r for r in cs.phone_sessions() if r["kind"] == "pane")
    assert row["last"] == "Some reply line"
    fake.panes[1]["screen"] = "$ ls\nfoo   bar baz"            # no input box: empty, not a footer line
    row = next(r for r in cs.phone_sessions() if r["kind"] == "pane")
    assert row["last"] == ""


def test_phone_safe_maps_symbols():
    assert cs.phone_safe("⏵⏵ go") == ">> go"
    assert cs.phone_safe("▐▛██▜▌") == "######"
    assert cs.phone_safe("ok ✓ • café ── x") == "ok ✓ • café ── x"
    assert cs.phone_safe("a\U0001F600bc") == "abc"
    assert cs.phone_safe("✻ think") == "* think"


def test_tail_reply_text_is_phone_safe(fake, tr):
    fake.panes = {1: dict(fake.panes[1], screen="⏵⏵ hi\n" + CLAUDE)}
    r = cs.handle_phone_message({"type": "tail", "pane": 1, "n": 20})
    assert r["ok"] and r["lines"][0] == ">> hi"


CLAUDE = "Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\nEsc to cancel"


BOX = "─" * 20 + "\n❯ \n" + "─" * 20 + "\n  * medium · /effort\n  auto mode on (shift+tab)"
WELCOME = ("  ▐▛███▜▌   Claude Code v2.1.0\n ▝▜█████▛▘  Opus 4.5 · Claude Max\n   ▘▘ ▝▝    ~/agentic-os\n\n" + BOX)


def test_matched_pane_row_carries_transcript_title(fake, tr):
    fake.panes = {1: dict(fake.panes[1], screen=IDLE)}
    p = next(ct.PROJECTS_DIR.glob("*/*.jsonl"))
    with open(p, "a") as f:
        f.write(json.dumps({"type": "custom-title", "customTitle": "My rename", "sessionId": SID}) + "\n")
    _event(tr, "1", SID)
    row = next(r for r in cs.phone_sessions() if r["kind"] == "pane")
    assert row["session_id"] == SID and row["title"] == "My rename"


def test_welcome_screen_gives_empty_last(fake, tr):
    fake.panes = {1: dict(fake.panes[1], screen=WELCOME)}
    row = next(r for r in cs.phone_sessions() if r["kind"] == "pane")
    assert row["last"] == ""


def test_normal_answer_above_box_still_wins(fake, tr):
    fake.panes = {1: dict(fake.panes[1], screen="● Fixed the bug in parser.py\n\n" + BOX)}
    row = next(r for r in cs.phone_sessions() if r["kind"] == "pane")
    assert row["last"] == "* Fixed the bug in parser.py"  # phone_safe turns the bullet into *
