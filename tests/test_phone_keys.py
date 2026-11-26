"""Phone `key` message: named Claude Code shortcuts typed into a WezTerm pane.
WezTerm is stubbed. No real pane is touched."""
import json
from pathlib import Path

import pytest

from agentic_os import claude_sessions as cs

APPROVAL = "Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\nEsc to cancel"
IDLE = "╭──────────────╮\n│ >            │\n╰──────────────╯\n  ? for shortcuts"
TRANSCRIPT = "Showing detailed transcript · ctrl+o to toggle"
APP = "file://mac.local/Users/x/coding-projects/app"
WORK = "file://mac.local" + str(Path.home()).replace(" ", "%20") + "/Intern%20Projects/Blue%20Ocean"

EXPECTED = {
    "enter": ["\r"], "esc": ["\x1b"], "esc_esc": ["\x1b", "\x1b"], "tab": ["\t"],
    "shift_tab": ["\x1b[Z"], "up": ["\x1b[A"], "down": ["\x1b[B"], "right": ["\x1b[C"], "left": ["\x1b[D"],
    "ctrl_c": ["\x03"], "ctrl_d": ["\x04"], "ctrl_l": ["\x0c"], "ctrl_r": ["\x12"], "ctrl_o": ["\x0f"],
    "ctrl_b": ["\x02"], "ctrl_t": ["\x14"], "ctrl_g": ["\x07"], "ctrl_j": ["\n"],
    "send_now": ["\x18\x13"], "alt_p": ["\x1bp"], "alt_t": ["\x1bt"],
}


@pytest.fixture
def pane(monkeypatch, tmp_path):
    state = {"screen": IDLE, "cwd": APP, "calls": []}

    def wez(*args, input_text=None):
        state["calls"].append(args)
        if args[0] == "list":
            return json.dumps([{"pane_id": 1, "title": "t", "cwd": state["cwd"], "tty_name": "/dev/ttys001"}])
        if args[0] == "get-text":
            return state["screen"]
        return ""

    monkeypatch.setattr(cs, "_wezterm", wez)
    monkeypatch.setattr(cs, "_foreground_commands", lambda tty: ["claude"])
    monkeypatch.setattr(cs, "_process_table", lambda: [])
    monkeypatch.setattr(cs, "KEY_GAP_S", 0)
    monkeypatch.setenv("PHONE_LOG_PATH", str(tmp_path / "log.jsonl"))
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    state["log"] = tmp_path / "log.jsonl"
    state["sent"] = lambda: [c for c in state["calls"] if c[0] == "send-text"]
    return state


def test_allowlist_is_exactly_the_expected_names():
    assert set(cs.PHONE_KEYS) == set(EXPECTED)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_exact_bytes_and_never_as_text(pane, name):
    out = cs.handle_phone_message({"type": "key", "pane": 1, "key": name})
    assert out["ok"] is True and out["type"] == "key_reply"
    sent = pane["sent"]()
    assert [c[-1] for c in sent] == EXPECTED[name]
    for c in sent:
        assert "--no-paste" in c and "--pane-id" in c and c[c.index("--pane-id") + 1] == "1"


@pytest.mark.parametrize("bad", ["", "Enter", "ctrl_z", "rm", "ctrl_c\r", "1", "text", None, 5])
def test_unknown_name_refused(pane, bad):
    out = cs.handle_phone_message({"type": "key", "pane": 1, "key": bad})
    assert out["ok"] is False
    assert pane["sent"]() == []


def test_text_field_refused(pane):
    out = cs.handle_phone_message({"type": "key", "pane": 1, "key": "enter", "text": "hi"})
    assert out["ok"] is False and pane["sent"]() == []
    out = cs.handle_phone_message({"type": "key", "pane": 1, "text": "hi"})
    assert out["ok"] is False and pane["sent"]() == []


def test_read_only_pane_refused(pane):
    out = cs.handle_phone_message({"type": "key", "pane": -4242, "key": "esc"})
    assert out["ok"] is False and ("read-only" in out["text"] or "session not found" in out["text"])
    out = cs.handle_phone_message({"type": "key", "session": "abc", "key": "esc"})
    # an unknown session is now told apart from a read-only one; both refuse
    assert out["ok"] is False and ("read-only" in out["text"] or "session not found" in out["text"])
    assert pane["sent"]() == []
    assert pane["sent"]() == []


def test_work_pane_refused(pane):
    pane["cwd"] = WORK
    out = cs.handle_phone_message({"type": "key", "pane": 1, "key": "esc"})
    assert out["ok"] is False and "work" in out["text"]
    assert pane["sent"]() == []


def test_bad_pane_ids_refused(pane):
    for p in (None, "1", True, 99):
        assert cs.handle_phone_message({"type": "key", "pane": p, "key": "esc"})["ok"] is False
    assert pane["sent"]() == []


def test_enter_like_keys_refused_on_approval_menu(pane):
    pane["screen"] = APPROVAL
    for name in ("enter", "ctrl_j", "send_now"):
        assert cs.handle_phone_message({"type": "key", "pane": 1, "key": name})["ok"] is False
    assert pane["sent"]() == []
    for name in ("esc", "down", "up", "ctrl_c"):   # moving or cancelling is safe
        assert cs.handle_phone_message({"type": "key", "pane": 1, "key": name})["ok"] is True


def test_works_without_a_prompt_so_he_can_leave_the_transcript_view(pane):
    pane["screen"] = TRANSCRIPT
    assert cs.handle_phone_message({"type": "key", "pane": 1, "key": "esc"})["ok"] is True


def test_log_has_name_only(pane):
    cs.handle_phone_message({"type": "key", "pane": 1, "key": "ctrl_c"})
    lines = [json.loads(x) for x in pane["log"].read_text().splitlines()]
    ev = [e for e in lines if e.get("kind") == "claude_key"]
    assert len(ev) == 1 and ev[0]["key"] == "ctrl_c" and ev[0]["ok"] is True
    assert "screen" not in ev[0] and "text" not in ev[0]
