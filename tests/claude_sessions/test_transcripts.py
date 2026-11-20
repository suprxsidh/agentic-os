"""Phone block 4 transcript reader tests. Written from the spec and brief only.

Fixture transcripts live in a tmp dir. PROJECTS_DIR and EVENTS_PATH are
module-level constants, so monkeypatch redirects them. No real transcript is read.
"""
import json
import os
import time
from pathlib import Path

import pytest

from agentic_os import claude_sessions as cs
from agentic_os import claude_transcripts as ct

SID = "aaaa1111-bbbb-2222-cccc-333344445555"
SID2 = "dddd1111-eeee-2222-ffff-333344445555"
FAKE_KEY = "sk-ant-api03-" + "A1b2C3d4E5f6G7h8I9j0" * 3


@pytest.fixture
def env(tmp_path, monkeypatch):
    proj = tmp_path / "projects"
    proj.mkdir()
    events = tmp_path / "claude_events.jsonl"
    monkeypatch.setattr(ct, "PROJECTS_DIR", proj)
    monkeypatch.setattr(ct, "EVENTS_PATH", events)
    monkeypatch.setenv("PHONE_LOG_PATH", str(tmp_path / "phone_log.jsonl"))
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    e = type("E", (), {})()
    e.proj, e.events, e.tmp, e.log = proj, events, tmp_path, tmp_path / "phone_log.jsonl"
    return e


def user(text, cwd="/Users/x/coding-projects/app", sid=SID, **kw):
    return {"type": "user", "sessionId": sid, "cwd": cwd, "isSidechain": False,
            "message": {"role": "user", "content": text}, **kw}


def asst(text=None, tool=None, cwd="/Users/x/coding-projects/app", sid=SID):
    blocks = []
    if text is not None:
        blocks.append({"type": "text", "text": text})
    if tool:
        blocks.append({"type": "tool_use", "id": "t1", "name": tool, "input": {"command": "ls -la"}})
    return {"type": "assistant", "sessionId": sid, "cwd": cwd, "isSidechain": False,
            "message": {"role": "assistant", "content": blocks}}


def write(env, entries, sid=SID, folder="-Users-x-coding-projects-app", age=100, raw_tail=None, name=None):
    d = env.proj / folder
    d.mkdir(exist_ok=True)
    p = d / (name or f"{sid}.jsonl")
    body = "\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n"
    if raw_tail is not None:
        body += raw_tail
    p.write_text(body, encoding="utf-8")
    t = time.time() - age
    os.utime(p, (t, t))
    return p


def row(env, sid=SID):
    rows = [r for r in ct.list_recent() if r["session_id"] == sid]
    return rows[0] if rows else None


# ---------- list_recent ----------

def test_list_basic_fields(env):
    write(env, [user("fix the bug"), asst("Done, fixed it")])
    r = row(env)
    assert r is not None
    for k in ("session_id", "folder", "state", "last_user", "last_assistant", "is_work"):
        assert k in r
    assert r["last_user"] == "fix the bug"
    assert r["last_assistant"] == "Done, fixed it"
    assert r["state"] == "idle"
    assert r["is_work"] is False
    assert "app" in r["folder"]


def test_list_older_than_24h_excluded(env):
    write(env, [user("old"), asst("old")], age=25 * 3600)
    write(env, [user("new", sid=SID2), asst("new", sid=SID2)], sid=SID2, age=3600)
    ids = {r["session_id"] for r in ct.list_recent()}
    assert SID2 in ids and SID not in ids


def test_list_sidechain_skipped(env):
    side = [dict(user("sub task"), isSidechain=True), dict(asst("sub reply"), isSidechain=True)]
    write(env, side, sid=SID, name="agent-abcdef12.jsonl")
    write(env, [dict(e, isSidechain=True) for e in (user("x", sid=SID2), asst("y", sid=SID2))], sid=SID2)
    assert ct.list_recent() == []


def test_list_text_cut_and_whitespace_collapsed(env):
    write(env, [user("a  b\n\n\tc   " + "x" * 500), asst("Q" * 900)])
    r = row(env)
    assert len(r["last_user"]) <= 200 and len(r["last_assistant"]) <= 200
    assert "\n" not in r["last_user"] and "  " not in r["last_user"]
    assert r["last_user"].startswith("a b c ")


@pytest.mark.parametrize("entry", [
    {"type": "ai-title", "aiTitle": "Fix login flow", "sessionId": SID},
    {"type": "custom-title", "customTitle": "Fix login flow", "sessionId": SID},
], ids=["ai-title", "custom-title"])
def test_list_title_if_present(env, entry):
    write(env, [entry, user("hi"), asst("yo")])
    r = row(env)
    assert r is not None
    assert "Fix login flow" in (r.get("title") or "")


def test_list_title_absent_does_not_crash(env):
    write(env, [user("hi"), asst("yo")])
    r = row(env)
    assert r.get("title", "") in ("", None) or isinstance(r.get("title"), str)


def test_list_newest_first(env):
    write(env, [user("a"), asst("a")], sid=SID, age=500)
    write(env, [user("b", sid=SID2), asst("b", sid=SID2)], sid=SID2, age=50)
    ids = [r["session_id"] for r in ct.list_recent()]
    assert ids.index(SID2) < ids.index(SID)


def test_work_folder_is_work(env):
    cwd = str(Path.home() / "Intern Projects" / "Blue Ocean")
    write(env, [user("x", cwd=cwd), asst("y", cwd=cwd)], folder="-work")
    assert row(env)["is_work"] is True


# ---------- state ----------

def test_state_working_when_file_just_changed(env):
    write(env, [user("go"), asst("on it")], age=2)
    assert row(env)["state"] == "working"


def test_state_idle_after_15s(env):
    write(env, [user("go"), asst("on it")], age=60)
    assert row(env)["state"] == "idle"


def test_state_waiting_on_newer_notification(env):
    write(env, [user("go"), asst("need approval")], age=60)
    env.events.write_text(json.dumps({"ts": int(time.time()) - 5, "session_id": SID,
                                      "event": "Notification", "text": "needs permission"}) + "\n")
    assert row(env)["state"] == "waiting"


def test_state_idle_when_notification_older_than_write(env):
    write(env, [user("go"), asst("done")], age=30)
    env.events.write_text(json.dumps({"ts": int(time.time()) - 600, "session_id": SID,
                                      "event": "Notification", "text": "old"}) + "\n")
    assert row(env)["state"] == "idle"


def test_state_idle_when_newest_event_is_stop(env):
    write(env, [user("go"), asst("done")], age=60)
    lines = [{"ts": int(time.time()) - 20, "session_id": SID, "event": "Notification", "text": "n"},
             {"ts": int(time.time()) - 10, "session_id": SID, "event": "Stop", "text": ""}]
    env.events.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    assert row(env)["state"] == "idle"


def test_state_ignores_other_session_events(env):
    write(env, [user("go"), asst("done")], age=60)
    env.events.write_text(json.dumps({"ts": int(time.time()) - 5, "session_id": SID2,
                                      "event": "Notification", "text": "n"}) + "\n")
    assert row(env)["state"] == "idle"


def test_events_file_garbage_does_not_crash(env):
    write(env, [user("go"), asst("done")], age=60)
    env.events.write_text("not json\n{\"half\":\n\x00\x01\n")
    assert row(env)["state"] == "idle"


# ---------- tail ----------

def test_tail_roles_and_tool_line(env):
    write(env, [user("hello"), asst("hi there", tool="Bash"), user("thanks")])
    lines = ct.tail(SID)
    assert lines[0] == "you: hello" or lines[0].startswith("you:")
    assert any(l.startswith("claude:") and "hi there" in l for l in lines)
    tool = [l for l in lines if "Bash" in l]
    assert tool and all("\n" not in l for l in tool) and all(len(l) <= 200 for l in tool)
    assert lines[-1].startswith("you:")


def test_tail_n_limit_and_cap(env):
    ents = []
    for i in range(100):
        ents += [user(f"q{i}"), asst(f"a{i}")]
    write(env, ents)
    assert len(ct.tail(SID, 5)) <= 5
    assert ct.tail(SID, 5)[-1].endswith("a99")
    assert len(ct.tail(SID, 500)) <= 60
    assert len(ct.tail(SID)) <= 60


def test_tail_lines_cut_to_200(env):
    write(env, [user("U" * 1000), asst("C" * 1000)])
    lines = ct.tail(SID)
    assert lines and all(len(l) <= 200 for l in lines)


def test_tail_redacts_secrets(env):
    write(env, [user(f"my key is {FAKE_KEY}"), asst(f"saw {FAKE_KEY} in env")])
    out = "\n".join(ct.tail(SID))
    assert FAKE_KEY not in out and FAKE_KEY[:20] not in out
    assert "[redacted]" in out


def test_tail_unknown_session_errors_or_empty(env):
    write(env, [user("a"), asst("b")])
    try:
        out = ct.tail("zzzz0000-nope-0000-0000-000000000000")
    except cs.SessionError:
        return
    except Exception as e:  # any clean error type is fine, but not a path error
        assert not isinstance(e, (FileNotFoundError, KeyError, IndexError))
        return
    assert out == [] or out is not None


def test_tail_rejects_path_traversal_id(env):
    secret = env.tmp / "outside.jsonl"
    secret.write_text(json.dumps(user("TOPSECRETTEXT")) + "\n")
    for bad in ("../outside", "../../outside", "/etc/passwd", "a/../../outside", ""):
        try:
            out = ct.tail(bad)
        except Exception:
            continue
        assert "TOPSECRETTEXT" not in "\n".join(out or [])


# ---------- edge cases ----------

def test_empty_file(env):
    p = write(env, [], age=60)
    p.write_text("")
    os.utime(p, (time.time() - 60,) * 2)
    rows = ct.list_recent()           # must not raise
    assert isinstance(rows, list)
    try:
        assert ct.tail(SID) == []
    except cs.SessionError:
        pass


def test_truncated_last_line(env):
    write(env, [user("first"), asst("second reply")], age=60, raw_tail='{"type":"assistant","message":{"role":"assis')
    r = row(env)
    assert r is not None and r["last_assistant"] == "second reply"
    assert any("second reply" in l for l in ct.tail(SID))


def test_unicode(env):
    write(env, [user("héllo 世界 🎉 مرحبا"), asst("こんにちは 🚀 ñ")])
    r = row(env)
    assert "世界" in r["last_user"] and "🎉" in r["last_user"]
    assert "こんにちは" in r["last_assistant"]
    assert any("こんにちは" in l for l in ct.tail(SID))


def test_unknown_entry_types_ignored(env):
    write(env, [{"type": "file-history-snapshot", "snapshot": {}}, user("real q"),
                {"type": "totally-new-thing", "data": [1, 2, 3]},
                {"type": "system", "content": "sys"}, asst("real a"),
                {"type": "queue-operation", "operation": "enqueue"}, {"no_type": True}, [1, 2], "str", 5, None])
    r = row(env)
    assert r["last_user"] == "real q" and r["last_assistant"] == "real a"
    assert len(ct.tail(SID)) == 2


def test_missing_cwd(env):
    e1, e2 = user("no cwd"), asst("still fine")
    del e1["cwd"], e2["cwd"]
    write(env, [e1, e2], folder="-Users-x-coding-projects-nocwd")
    r = row(env)
    assert r is not None            # must not crash; folder falls back to something
    assert isinstance(r["folder"], str) and isinstance(r["is_work"], bool)


def test_tool_only_assistant_and_tool_result_user(env):
    write(env, [user("run it"), asst(tool="Bash"),
                {"type": "user", "message": {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "t1", "content": "output text"}]}}])
    r = row(env)
    assert r is not None
    assert r["last_user"] == "run it"       # a tool result is not something the user typed


def test_system_reminder_user_text_not_last_user(env):
    write(env, [user("real question"), asst("ans"), user("<system-reminder>noise</system-reminder>")])
    assert row(env)["last_user"] == "real question"


def test_big_file_not_loaded_whole(env, monkeypatch):
    p = env.proj / "-big"
    p.mkdir()
    f = p / f"{SID}.jsonl"
    filler = json.dumps(user("F" * 2000)) + "\n"
    head = json.dumps(user("head question")) + "\n"
    with open(f, "w") as fh:
        fh.write(head)
        for _ in range(10_000):              # about 20 MB
            fh.write(filler)
        fh.write(json.dumps(user("final question")) + "\n")
        fh.write(json.dumps(asst("final answer")) + "\n")
    assert f.stat().st_size > 19_000_000
    os.utime(f, (time.time() - 60,) * 2)

    reads = []
    real_read_text, real_read_bytes = Path.read_text, Path.read_bytes
    monkeypatch.setattr(Path, "read_text", lambda s, *a, **k: (reads.append(s), real_read_text(s, *a, **k))[1])
    monkeypatch.setattr(Path, "read_bytes", lambda s, *a, **k: (reads.append(s), real_read_bytes(s, *a, **k))[1])

    t0 = time.perf_counter()
    r = row(env)
    lines = ct.tail(SID)
    dt = time.perf_counter() - t0
    assert r["last_user"] == "final question" and r["last_assistant"] == "final answer"
    assert any("final answer" in l for l in lines)
    assert dt < 2.0, f"too slow: {dt:.2f}s"
    assert f not in reads, "whole file read via read_text/read_bytes"


def test_big_file_memory_bounded(env):
    import tracemalloc
    d = env.proj / "-big2"
    d.mkdir()
    f = d / f"{SID}.jsonl"
    with open(f, "w") as fh:
        for _ in range(10_000):
            fh.write(json.dumps(user("F" * 2000)) + "\n")
        fh.write(json.dumps(asst("end")) + "\n")
    os.utime(f, (time.time() - 60,) * 2)
    tracemalloc.start()
    ct.list_recent()
    ct.tail(SID)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak < 12 * 1024 * 1024, f"peak {peak/1e6:.1f} MB for a 20 MB file"


# ---------- phone messages (direct handler, no relay) ----------

def _body(reply):
    return reply.get("body", reply) if isinstance(reply, dict) else reply


def test_sessions_reply_rows_carry_kind_and_session_id(env):
    write(env, [user("hi"), asst("yo")])
    reply = _body(cs.handle_phone_message({"type": "sessions"}))
    assert reply["type"] == "sessions_reply" and reply["ok"] is True
    rows = [r for r in reply["sessions"] if r.get("session_id") == SID]
    assert rows, reply
    assert rows[0]["kind"] == "transcript"
    assert "pane_id" not in rows[0] or rows[0]["pane_id"] is None
    assert rows[0]["is_work"] is False


def test_sessions_reply_work_row_is_work(env):
    cwd = str(Path.home() / "Intern Projects" / "Blue Ocean")
    write(env, [user("x", cwd=cwd), asst("y", cwd=cwd)], folder="-work")
    reply = _body(cs.handle_phone_message({"type": "sessions"}))
    rows = [r for r in reply["sessions"] if r.get("session_id") == SID]
    assert rows and rows[0]["is_work"] is True


def test_tail_by_session_works(env):
    write(env, [user("hello phone"), asst("hello back")])
    reply = _body(cs.handle_phone_message({"type": "tail", "session": SID}))
    assert reply["type"] == "tail_reply" and reply["ok"] is True
    assert reply["session_id"] == SID
    assert any("hello back" in l for l in reply["lines"])


def test_tail_by_session_redacts_and_cuts(env):
    write(env, [user(f"key {FAKE_KEY}"), asst("Z" * 900)])
    reply = _body(cs.handle_phone_message({"type": "tail", "session": SID}))
    blob = json.dumps(reply)
    assert FAKE_KEY not in blob
    assert all(len(l) <= 400 for l in reply["lines"])


def test_tail_pane_and_session_refused(env):
    write(env, [user("a"), asst("b")])
    reply = _body(cs.handle_phone_message({"type": "tail", "pane": 7, "session": SID}))
    assert reply["ok"] is False


def test_tail_bad_session_id_refused_without_crash(env):
    for bad in ("../x", "a" * 500, 12, "", "has space"):
        reply = _body(cs.handle_phone_message({"type": "tail", "session": bad}))
        assert reply["ok"] is False


def test_say_to_transcript_session_is_read_only(env):
    write(env, [user("a"), asst("b")])
    reply = _body(cs.handle_phone_message({"type": "say", "session": SID, "text": "hi"}))
    assert reply["type"] == "say_reply" and reply["ok"] is False
    assert "read-only" in json.dumps(reply)


def test_say_with_key_to_session_also_read_only(env):
    write(env, [user("a"), asst("b")])
    reply = _body(cs.handle_phone_message({"type": "say", "session": SID, "key": "1", "tap": True}))
    assert reply["ok"] is False and "read-only" in json.dumps(reply)


# ---------- logging ----------

def test_log_cuts_lines_and_holds_no_secret(env):
    write(env, [user(f"my key {FAKE_KEY}"), asst("L" * 900)])
    cs.handle_phone_message({"type": "tail", "session": SID})
    assert env.log.exists()
    raw = env.log.read_text()
    assert FAKE_KEY not in raw and FAKE_KEY[:25] not in raw
    assert "L" * 201 not in raw
    for line in raw.splitlines():
        json.loads(line)


def test_log_on_refused_say_holds_no_secret(env):
    write(env, [user("a"), asst("b")])
    cs.handle_phone_message({"type": "say", "session": SID, "text": f"use {FAKE_KEY}"})
    if env.log.exists():
        assert FAKE_KEY not in env.log.read_text()
