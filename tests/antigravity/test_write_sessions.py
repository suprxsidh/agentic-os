"""Typing into Antigravity terminals: matching, guards, phone messages. Written from the spec."""
import json

import pytest

from agentic_os import claude_sessions as cs
CWD = "/Users/x/coding-projects/app"


def logs(ext):
    return [json.loads(x) for x in ext.log.read_text().splitlines()] if ext.log.exists() else []


def row():
    rows = [r for r in cs.list_sessions() if r["pane_id"] == -500]
    assert rows
    return rows[0]


# ---------- matching ----------

def test_matched_terminal_is_writable(world):
    r = row()
    assert r["read_only"] is False and r["terminal"].startswith("Antigravity")
    assert r["ext"] == {"ep": "4242", "pid": 400}


def test_extension_off_stays_read_only_with_plain_reason(world):
    world.ext.file.unlink()
    r = row()
    assert r["read_only"] is True
    assert "off or its token is stale" in r["read_only_reason"]
    with pytest.raises(cs.SessionError, match="read-only.*off or its token is stale"):
        cs.say(-500, "hello")
    assert world.ext.sent() == []


def test_stale_token_stays_read_only(world):
    world.ext.write_file(token="c" * 64)
    assert row()["read_only"] is True


def test_no_matching_terminal_is_refused_not_guessed(world):
    world.ext.terminals = [{"name": "zsh", "pid": 999}]
    r = row()
    assert r["read_only"] is True and "no Antigravity terminal" in r["read_only_reason"]


def test_two_terminals_on_one_ancestry_are_refused(world):
    world.ext.terminals = [{"name": "a", "pid": 400}, {"name": "b", "pid": 300}]
    assert row()["read_only"] is True


def test_one_terminal_with_claude_on_two_ttys_is_refused(world):
    world.procs.append({"pid": 501, "ppid": 400, "tty": "ttys011", "comm": "/usr/local/bin/claude"})
    world.cwds[501] = "/Users/x/other"
    assert row()["read_only"] is True


def test_other_terminal_apps_are_untouched(world):
    world.procs[0]["comm"] = "/Applications/iTerm.app/Contents/MacOS/iTerm2"
    r = row()
    assert r["read_only"] is True and "read_only_reason" not in r
    assert world.ext.calls == []          # the extension is not even asked


# ---------- text ----------

def test_text_goes_when_idle(world):
    assert cs.say(-500, "run the tests") == "sent"
    assert world.ext.sent() == [("/send", {"pid": 400, "text": "run the tests", "newline": True})]
    last = [x for x in logs(world.ext) if x["kind"] == "claude_say"][-1]
    assert last["ok"] is True and last["text"] == "run the tests"


@pytest.mark.parametrize("state", ["working", "waiting"])
def test_text_refused_unless_idle(world, state):
    world.state(state)
    with pytest.raises(cs.SessionError, match=state):
        cs.say(-500, "hello")
    assert world.ext.sent() == []
    assert logs(world.ext)[-1]["ok"] is False


def test_control_characters_refused(world):
    with pytest.raises(cs.SessionError, match="control"):
        cs.say(-500, "a\x1b[Ab")
    assert world.ext.sent() == []


def test_secret_never_reaches_the_log(world):
    key = "sk-" + "a" * 30
    cs.say(-500, f"use {key}")
    assert key not in world.ext.log.read_text()
    assert "[redacted]" in world.ext.log.read_text()


def test_work_folder_filters_text(world):
    from pathlib import Path
    work = str(Path.home() / "Intern Projects" / "x")
    world.cwds[500] = work
    world.transcripts[0]["cwd"] = work
    with pytest.raises(cs.SessionError, match="work pane"):
        cs.say(-500, "git push --force origin main")
    assert world.ext.sent() == []
    assert cs.say(-500, "list the files") == "sent"      # allowed text still goes, as in a WezTerm work pane


# ---------- approval keys ----------

def test_approval_key_only_when_waiting(world):
    with pytest.raises(cs.SessionError, match="no approval menu"):
        cs.say(-500, "1")
    world.state("waiting")
    assert cs.say(-500, "1") == "sent"
    assert world.ext.sent() == [("/key", {"pid": 400, "key": "1"})]


def test_enter_key_is_an_approval_key(world):
    with pytest.raises(cs.SessionError):
        cs.say(-500, "Enter")
    assert world.ext.sent() == []


def test_hash_must_still_match(world):
    world.state("waiting")
    info = cs._ext_session(-500)
    h = cs._ext_hash(info)
    world.transcripts[0] = {**world.transcripts[0], "mtime": 2000}     # the transcript moved on
    with pytest.raises(cs.ScreenChanged) as e:
        cs.say(-500, "1", expect_hash=h)
    assert e.value.hash != h and e.value.lines
    assert world.ext.sent() == []
    assert cs.say(-500, "1", expect_hash=e.value.hash) == "sent"


# ---------- key bar ----------

def test_key_bar_enter_only_when_idle(world):
    assert cs.press_key(-500, "enter") == "sent"
    world.state("waiting")
    with pytest.raises(cs.SessionError, match="waiting"):
        cs.press_key(-500, "enter")
    with pytest.raises(cs.SessionError):
        cs.press_key(-500, "send_now")
    assert world.ext.sent() == [("/key", {"pid": 400, "key": "enter"})]


def test_key_bar_esc_allowed_while_waiting(world):
    world.state("waiting")
    assert cs.press_key(-500, "esc") == "sent"
    assert world.ext.sent() == [("/key", {"pid": 400, "key": "esc"})]


def test_key_bar_refuses_work_and_unknown(world):
    with pytest.raises(cs.SessionError, match="unknown key"):
        cs.press_key(-500, "rm")
    from pathlib import Path
    work = str(Path.home() / "Eagle Eye Networks")
    world.cwds[500] = work
    world.transcripts[0]["cwd"] = work
    with pytest.raises(cs.SessionError, match="work pane"):
        cs.press_key(-500, "esc")
    assert world.ext.sent() == []


# ---------- cannot tell which session ----------

def test_two_sessions_in_one_folder_are_refused(world):
    world.procs.append({"pid": 600, "ppid": 1, "tty": "ttys020", "comm": "/usr/local/bin/claude"})
    world.cwds[600] = CWD
    with pytest.raises(cs.SessionError, match="two Claude sessions"):
        cs.say(-500, "hello")
    assert world.ext.sent() == []


def test_no_transcript_is_refused(world):
    world.transcripts.clear()
    with pytest.raises(cs.SessionError, match="no transcript"):
        cs.say(-500, "hello")


def test_session_gone_is_refused(world):
    world.procs = world.procs[:2]
    with pytest.raises(cs.SessionError, match="not found"):
        cs.say(-500, "hello")


def test_extension_dies_between_check_and_send(world):
    world.ext.fail = 400
    with pytest.raises(cs.SessionError, match="refused"):
        cs.say(-500, "hello")
    assert logs(world.ext)[-1]["ok"] is False


# ---------- phone messages ----------

def test_phone_sessions_row(world):
    rows = cs.phone_sessions()
    r = rows[0]
    assert r["pane_id"] == -500 and r["state"] == "idle" and "read_only" not in r
    assert r["terminal"].startswith("Antigravity")


def test_phone_sessions_read_only_reason(world):
    world.ext.file.unlink()
    r = cs.phone_sessions()[0]
    assert r["read_only"] is True and "off or its token" in r["read_only_reason"]


def test_phone_tail_gives_lines_and_hash(world):
    rep = cs.handle_phone_message({"type": "tail", "pane": -500})
    assert rep["ok"] and rep["lines"] == ["you: hi", "claude: hello"] and rep["screen_hash"]


def test_phone_say_text_and_key_bar(world):
    rep = cs.handle_phone_message({"type": "say", "pane": -500, "text": "hello"})
    assert rep["ok"] and rep["text"] == "sent"
    rep = cs.handle_phone_message({"type": "key", "pane": -500, "key": "esc"})
    assert rep["ok"]
    assert [c[1].get("key") or c[1].get("text") for c in world.ext.sent()] == ["hello", "esc"]


def test_phone_approval_needs_tap_and_hash(world):
    world.state("waiting")
    rep = cs.handle_phone_message({"type": "say", "pane": -500, "key": "1"})
    assert rep["ok"] is False and "tap" in rep["text"]
    rep = cs.handle_phone_message({"type": "say", "pane": -500, "key": "1", "tap": True})
    assert rep["ok"] is False and rep["screen_hash"] and "lines" in rep
    assert world.ext.sent() == []
    rep = cs.handle_phone_message({"type": "say", "pane": -500, "key": "1", "tap": True,
                                   "screen_hash": rep["screen_hash"]})
    assert rep["ok"] and world.ext.sent() == [("/key", {"pid": 400, "key": "1"})]


def test_phone_read_only_text_reply(world):
    world.ext.file.unlink()
    rep = cs.handle_phone_message({"type": "say", "pane": -500, "text": "hello"})
    assert rep["ok"] is False and "read-only" in rep["text"]
