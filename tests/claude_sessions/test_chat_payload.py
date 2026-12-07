"""Session chat view, Mac side. Written from docs/superpowers/specs/2026-12-07-session-chat-view.md."""
import json

import pytest

from agentic_os import claude_sessions as cs
from agentic_os import claude_transcripts as ct

SID = "0e56c21b-63d2-4946-b1bf-3f353170613a"

BOXED = "\n".join([
    "╭──────────────────────────────────────────────────╮",
    "│ Bash command                                     │",
    "│   git status                                     │",
    "│ Do you want to proceed?                          │",
    "│ ❯ 1. Yes                                         │",
    "│   2. Yes, and don't ask again for this command   │",
    "│   3. No, and tell Claude what to do differently (esc) │",
    "╰──────────────────────────────────────────────────╯",
])
UNBOXED = "\n".join([
    "Edit file src/app.py",
    "Do you want to make this edit?",
    " ❯ 1. Yes",
    "   2. Yes, allow all edits during this session (shift+tab)",
    "   3. No, and tell Claude what to do differently (esc)",
    "",
    "Esc to cancel",
])
WRAPPED = "\n".join([
    "Do you want to proceed?",
    " ❯ 1. Yes",
    "   2. Yes, and don't ask again for commands that start",
    "      with git status in this folder",
    "   3. No, and tell Claude what to do differently (esc)",
    "Esc to cancel",
])
REPLY_LIST = "\n".join([
    "claude: There are two options:",
    "1. Fix X",
    "2. Fix Y",
    "",
    "> ",
])
AGENT_SCREEN = "✻ Working…\n  1 background agent\n  esc to interrupt"


def _entries(tmp_path, monkeypatch, entries, sid=SID):
    proj = tmp_path / "projects" / "p"
    proj.mkdir(parents=True, exist_ok=True)
    (proj / f"{sid}.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))
    ev = tmp_path / "events.jsonl"
    ev.write_text(json.dumps({"pane_id": "1", "session_id": sid}) + "\n")
    monkeypatch.setattr(ct, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(ct, "EVENTS_PATH", ev)


def _asst(text):
    return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}


def _user(text):
    return {"type": "user", "message": {"content": [{"type": "text", "text": text}]}}


def _tool(name):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": {}}]}}


# ---------- tail_items ----------

def test_tail_items_roles_and_order(tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_user("fix it"), _tool("Bash"), _asst("**Done**")])
    items = ct.tail_items(SID)
    assert [i["role"] for i in items] == ["user", "tool", "assistant"]
    assert items[0]["text"] == "fix it"
    assert items[1]["text"] == "Bash"
    assert items[2]["text"] == "**Done**"


def test_tail_items_keeps_markdown_line_breaks(tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_asst("Plan:\n\n1. first\n2. second\n\n```py\nx = 1\n```")])
    assert ct.tail_items(SID)[0]["text"] == "Plan:\n\n1. first\n2. second\n\n```py\nx = 1\n```"


def test_tail_items_limits_to_n(tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_asst(f"msg {i}") for i in range(60)])
    items = ct.tail_items(SID, n=40)
    assert len(items) == 40
    assert items[-1]["text"] == "msg 59" and items[0]["text"] == "msg 20"


def test_tail_items_cuts_long_text(tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_asst("a" * 9000)])
    text = ct.tail_items(SID, cap=4000)[0]["text"]
    assert text.endswith("\n…(cut)")
    assert len(text) <= 4000 + len("\n…(cut)")
    assert text.startswith("a" * 3900)


def test_tail_items_short_text_not_cut(tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_asst("a" * 100)])
    assert ct.tail_items(SID)[0]["text"] == "a" * 100


def test_tail_items_redacts_secret(tmp_path, monkeypatch):
    key = "sk-ant-api03-" + "A1b2C3d4E5" * 5
    _entries(tmp_path, monkeypatch, [_asst(f"my key is {key} ok")])
    text = ct.tail_items(SID)[0]["text"]
    assert "sk-ant" not in text and "[redacted]" in text


def test_tail_items_unknown_session_raises():
    with pytest.raises(LookupError):
        ct.tail_items("00000000-0000-0000-0000-000000000000")


# ---------- parse_prompt ----------

def _opts(p):
    return [(o["key"], o["label"], o["selected"]) for o in p["options"]]


def test_parse_prompt_boxed():
    p = cs.parse_prompt(BOXED)
    assert p["question"] == "Do you want to proceed?"
    assert _opts(p) == [
        ("1", "Yes", True),
        ("2", "Yes, and don't ask again for this command", False),
        ("3", "No, and tell Claude what to do differently (esc)", False),
    ]


def test_parse_prompt_unboxed():
    p = cs.parse_prompt(UNBOXED)
    assert p["question"] == "Do you want to make this edit?"
    assert [o["key"] for o in p["options"]] == ["1", "2", "3"]
    assert p["options"][0] == {"key": "1", "label": "Yes", "selected": True}
    assert not p["options"][1]["selected"]


def test_parse_prompt_wrapped_skips_indented_description():
    p = cs.parse_prompt(WRAPPED)
    assert [o["key"] for o in p["options"]] == ["1", "2", "3"]
    assert not any("with git status" in o["label"] for o in p["options"])
    assert p["options"][2]["label"].startswith("No, and tell Claude")


def test_parse_prompt_selection_follows_arrow():
    p = cs.parse_prompt(UNBOXED.replace(" ❯ 1. Yes", "   1. Yes").replace("   2. Yes, allow", " ❯ 2. Yes, allow"))
    assert [o["selected"] for o in p["options"]] == [False, True, False]


def test_parse_prompt_none_for_reply_list():
    assert cs.parse_prompt(REPLY_LIST) is None


def test_parse_prompt_none_for_idle_and_empty():
    assert cs.parse_prompt("╭────╮\n│ >  │\n╰────╯\n  ? for shortcuts") is None
    assert cs.parse_prompt("") is None


def test_parse_prompt_last_run_wins():
    screen = "1. old list item\n2. another\n" + UNBOXED
    p = cs.parse_prompt(screen)
    assert p["question"] == "Do you want to make this edit?"
    assert len(p["options"]) == 3


def test_parse_prompt_strips_ansi():
    screen = "\x1b[1mDo you want to proceed?\x1b[0m\n \x1b[36m❯ 1. Yes\x1b[0m\n   2. No\nEsc to cancel"
    p = cs.parse_prompt(screen)
    assert p["question"] == "Do you want to proceed?"
    assert _opts(p) == [("1", "Yes", True), ("2", "No", False)]


# ---------- screen_status ----------

def test_screen_status_note_from_background_agent():
    s = cs.screen_status(AGENT_SCREEN)
    assert s["note"] == "running 1 agent"
    assert s["state"] in ("working", "idle", "waiting", "unknown")


def test_screen_status_note_for_task_plural():
    assert "3" in cs.screen_status("  3 background tasks\n")["note"]


def test_screen_status_no_note_and_waiting():
    s = cs.screen_status(BOXED)
    assert s["note"] == ""
    assert s["state"] == "waiting"


def test_screen_status_states_are_known():
    for screen in ("", "$ ", "╭──╮\n│ > │\n╰──╯\n  ? for shortcuts"):
        assert cs.screen_status(screen)["state"] in ("working", "idle", "waiting", "unknown")


# ---------- handle_phone_message ----------

def test_no_chat_flag_reply_unchanged(fake, tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_user("hi"), _asst("hello")])
    fake.panes[1]["screen"] = BOXED
    r = cs.handle_phone_message({"type": "tail", "pane": 1})
    assert set(r) == {"type", "ok", "pane_id", "lines", "screen_hash"}
    assert r["ok"] is True and r["lines"]


def test_chat_false_reply_unchanged(fake, tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_asst("hello")])
    r = cs.handle_phone_message({"type": "tail", "pane": 1, "chat": False})
    assert set(r) == {"type", "ok", "pane_id", "lines", "screen_hash"}


def test_chat_reply_has_items_status_prompt(fake, tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_user("fix it"), _tool("Bash"), _asst("**Done**")])
    fake.panes[1]["screen"] = BOXED
    r = cs.handle_phone_message({"type": "tail", "pane": 1, "chat": True})
    assert r["ok"] is True and r["pane_id"] == 1
    assert r["lines"] == []
    assert [i["role"] for i in r["items"]] == ["user", "tool", "assistant"]
    assert r["status"]["state"] == "waiting"
    assert r["prompt"]["question"] == "Do you want to proceed?"
    assert [o["key"] for o in r["prompt"]["options"]] == ["1", "2", "3"]
    assert r["screen_hash"]


def test_chat_reply_no_prompt_when_no_menu(fake, tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_asst("1. Fix X\n2. Fix Y")])
    fake.panes[1]["screen"] = REPLY_LIST
    r = cs.handle_phone_message({"type": "tail", "pane": 1, "chat": True})
    assert r["items"] and "status" in r
    assert not r.get("prompt")


def test_chat_reply_note_from_screen(fake, tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_asst("working")])
    fake.panes[1]["screen"] = AGENT_SCREEN
    r = cs.handle_phone_message({"type": "tail", "pane": 1, "chat": True})
    assert r["status"]["note"] == "running 1 agent"


def test_chat_without_transcript_falls_back_to_screen_lines(fake):
    fake.panes[1]["screen"] = BOXED
    r = cs.handle_phone_message({"type": "tail", "pane": 1, "chat": True})
    assert r["ok"] is True
    assert not r.get("items")
    assert r["lines"]
    assert r["status"]["state"] == "waiting"
    assert r["prompt"]["options"][0]["key"] == "1"


def test_chat_reply_redacts_secret(fake, tmp_path, monkeypatch):
    key = "sk-ant-api03-" + "A1b2C3d4E5" * 5
    _entries(tmp_path, monkeypatch, [_user(f"here {key}"), _asst(f"you sent {key}")])
    r = cs.handle_phone_message({"type": "tail", "pane": 1, "chat": True})
    blob = json.dumps(r)
    assert "sk-ant" not in blob and "[redacted]" in blob


def test_big_transcript_fits_reply_limit_and_drops_oldest(fake, tmp_path, monkeypatch):
    entries = [_asst(f"MSG{i:02d} " + "x" * 2993) for i in range(10)]    # 30,000 chars
    _entries(tmp_path, monkeypatch, entries)
    fake.panes[1]["screen"] = BOXED
    r = cs.handle_phone_message({"type": "tail", "pane": 1, "chat": True})
    assert len(json.dumps(r)) <= cs.REPLY_MAX_CHARS
    assert r["items"], "newest items must survive"
    assert r["items"][-1]["text"].startswith("MSG09")
    assert len(r["items"]) < 10
    assert not any(i["text"].startswith("MSG00") for i in r["items"])


def test_big_transcript_without_chat_flag_still_fits(fake, tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_asst("y" * 3000) for _ in range(10)])
    r = cs.handle_phone_message({"type": "tail", "pane": 1})
    assert len(json.dumps(r)) <= cs.REPLY_MAX_CHARS + 500


def test_negative_pane_chat_reply_has_no_prompt(fake, tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_user("hi"), _asst("1. Fix X\n2. Fix Y")])
    info = {"row": {"pane_id": -5, "ext": {}}, "state": "waiting", "sid": SID, "mtime": 1.0, "work": False}
    monkeypatch.setattr(cs, "_ext_session", lambda pane: info)
    r = cs.handle_phone_message({"type": "tail", "pane": -5, "chat": True})
    assert r["ok"] is True and r["pane_id"] == -5
    assert [i["role"] for i in r["items"]] == ["user", "assistant"]
    assert r["lines"] == []
    assert "status" in r
    assert not r.get("prompt")


def test_negative_pane_without_chat_unchanged(fake, tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_user("hi"), _asst("yo")])
    info = {"row": {"pane_id": -5, "ext": {}}, "state": "idle", "sid": SID, "mtime": 1.0, "work": False}
    monkeypatch.setattr(cs, "_ext_session", lambda pane: info)
    r = cs.handle_phone_message({"type": "tail", "pane": -5})
    assert set(r) == {"type", "ok", "pane_id", "lines", "screen_hash"}


def test_session_tail_chat_has_items_and_no_prompt(fake, tmp_path, monkeypatch):
    _entries(tmp_path, monkeypatch, [_user("hi"), _asst("yo")])
    r = cs.handle_phone_message({"type": "tail", "session": SID, "chat": True})
    assert r["ok"] is True
    assert [i["role"] for i in r["items"]] == ["user", "assistant"]
    assert r["lines"] == []
    assert not r.get("prompt")
