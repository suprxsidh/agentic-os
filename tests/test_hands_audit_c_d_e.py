"""Dropped-intent audit 2026-11-26, items 3 (chain with a question), 9 (two WhatsApp drafts), plus the
"Did not catch" reply. Written from the item text, run through hands.run with a stubbed model.

3  A middle step asks him a question: the later steps wait with the question and run when he answers.
   They die with the question's 120 s. A dead build question does not bring them back.
9  A second whatsapp_send never overwrites the first draft. Drafts queue; every send needs its own yes.
E  All steps `none`: the line says plainly Kai cannot do that or did not understand, never echoes his text,
   and the phone does not speak "Done.".
"""
import json
import subprocess
import time
from pathlib import Path

import pytest

from agentic_os import hands, hands_store, hands_tools, mac_apps
from agentic_os import hands_whatsapp as wa

AMIT = {"name": "Amit Gupta", "nickname": "Bunty", "phones": [{"label": "mobile", "value": "+91 93333 44444"}]}
PRIYA = {"name": "Priya Nair", "nickname": "Pri", "phones": [{"label": "mobile", "value": "+91 90000 11111"}]}
RAHUL = {"name": "Rahul Sharma", "nickname": "", "phones": [{"label": "mobile", "value": "+91 98765 43210"}]}
SECRET = "my password is hunter2"


def stub(*steps, ask=None):
    return json.dumps({"steps": [{"tool": t, "args": a} for t, a in steps], "say": "",
                       "actions_heard": sum(1 for t, _ in steps if t != "none"), **({"ask": ask} if ask else {})})


class Opened(list):
    tmp: Path


@pytest.fixture
def env(tmp_path, monkeypatch):
    opened = Opened()

    def fake(argv, timeout=10):
        assert argv[:2] == ["open", "-a"], f"real tool call attempted: {argv!r}"
        opened.append(argv[2])
        return subprocess.CompletedProcess(argv, 0, "", "")

    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(hands_tools, "RUNNER", fake)
    monkeypatch.setattr(wa, "RUNNER", no_real)
    monkeypatch.setattr(wa, "CONTACTS_READER", lambda: [dict(c) for c in (AMIT, PRIYA, RAHUL)])
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: ["Sonora", "Arc", "Finder"])
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.delenv("HANDS_SOURCE", raising=False)
    monkeypatch.setattr(hands, "VERIFY", {})
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))
    monkeypatch.setattr(wa, "_remember_front_app", lambda: None)
    monkeypatch.setattr(hands.shutil, "which", lambda *a, **k: "/nonexistent/terminal-notifier")
    monkeypatch.setattr(hands, "_wait_for_click", lambda *a, **k: None)
    monkeypatch.setattr(hands, "banner", lambda *a, **k: None)
    monkeypatch.setattr(hands, "_ask_with_buttons", lambda q, label="Send": 0)
    monkeypatch.setattr(hands, "_start_verify", lambda ran: None)
    opened.tmp = tmp_path
    return opened


def say(monkeypatch, capsys, text, reply):
    monkeypatch.setenv("HANDS_STUB_REPLY", reply)
    hands.run(text)
    return capsys.readouterr().out


def pending_file(tmp):
    return json.loads((tmp / "pending.json").read_text())


CHAIN = stub(("open_app", {"name": "Sonora"}), ("whatsapp_send", {"contact": "Zed", "text": "hi"}),
             ("open_app", {"name": "Arc"}))


# ---- item 3 ----
def test_steps_after_a_question_wait_with_it(env, monkeypatch, capsys):
    out = say(monkeypatch, capsys, "open sonora, message zed hi, open arc", CHAIN)
    assert "Who is Zed?" in out
    assert env == ["Sonora"]  # Arc has not run yet
    saved = pending_file(env.tmp)["payload"]["rest"]
    assert [s["tool"] for s in saved] == ["open_app"] and saved[0]["args"] == {"name": "Arc"}
    assert "open_app" in out and "After your answer" in out  # the reply says the later steps are kept


def test_answer_runs_the_waiting_steps(env, monkeypatch, capsys):
    say(monkeypatch, capsys, "open sonora, message zed hi, open arc", CHAIN)
    say(monkeypatch, capsys, "bunty", stub(("whatsapp_send", {"contact": "Amit Gupta", "text": "hi"})))
    assert env == ["Sonora", "Arc"]  # the answer ran, then the saved step ran
    assert "rest" not in json.dumps(pending_file(env.tmp)) or "Arc" not in json.dumps(pending_file(env.tmp))


def test_waiting_steps_run_once_only(env, monkeypatch, capsys):
    say(monkeypatch, capsys, "x", CHAIN)
    say(monkeypatch, capsys, "bunty", stub(("whatsapp_send", {"contact": "Amit Gupta", "text": "hi"})))
    say(monkeypatch, capsys, "open finder", stub(("open_app", {"name": "Finder"})))
    assert env == ["Sonora", "Arc", "Finder"]


def test_second_question_keeps_the_waiting_steps(env, monkeypatch, capsys):
    say(monkeypatch, capsys, "x", CHAIN)
    out = say(monkeypatch, capsys, "yoda", stub(("whatsapp_send", {"contact": "Yoda", "text": "hi"})))
    assert "Who is Yoda?" in out
    saved = pending_file(env.tmp)["payload"]["rest"]
    assert [s["args"] for s in saved] == [{"name": "Arc"}]
    say(monkeypatch, capsys, "bunty", stub(("whatsapp_send", {"contact": "Amit Gupta", "text": "hi"})))
    assert env == ["Sonora", "Arc"]


def test_waiting_steps_die_with_the_question(env, monkeypatch, capsys):
    say(monkeypatch, capsys, "x", CHAIN)
    path = env.tmp / "pending.json"
    data = json.loads(path.read_text())
    data["asked_at"] = time.time() - hands_store.PENDING_TTL_S - 5
    path.write_text(json.dumps(data))
    say(monkeypatch, capsys, "open finder", stub(("open_app", {"name": "Finder"})))
    assert env == ["Sonora", "Finder"]  # Arc never ran: the question was dead


def test_a_non_answer_does_not_run_them_and_says_so(env, monkeypatch, capsys):
    say(monkeypatch, capsys, "x", CHAIN)
    out = say(monkeypatch, capsys, "hmm", stub(("none", {})))
    assert env == ["Sonora"]
    assert "open_app" in out and "Not run" in out  # said, not dropped in silence


def test_dead_build_question_does_not_revive_waiting_steps(env, monkeypatch, capsys):
    """The recent fix: a payload whose build is gone frees his next words. Saved steps ride on a dead
    build question only through that same path, so they must not run on a new command."""
    path = env.tmp / "pending.json"
    path.write_text(json.dumps({"question": "Which db?", "asked_at": time.time(),
                                "payload": {"build_answer": {"project": "p", "job_id": "j"}, "ttl": 3600,
                                            "rest": [{"tool": "open_app", "args": {"name": "Arc"}}]}}))
    monkeypatch.setattr(hands, "_build_waits_for_answer", lambda target: False)
    say(monkeypatch, capsys, "open finder", stub(("open_app", {"name": "Finder"})))
    assert env == ["Finder"]


def test_no_question_means_no_change(env, monkeypatch, capsys):
    say(monkeypatch, capsys, "x", stub(("open_app", {"name": "Sonora"}), ("open_app", {"name": "Arc"})))
    assert env == ["Sonora", "Arc"] and not (env.tmp / "pending.json").exists()


# ---- item 9 ----
def send(contact, text):
    return wa.whatsapp_send({"contact": contact, "text": text})


def sendable(env_):
    return json.loads((env_.tmp / "pending.json").read_text())


def test_second_draft_does_not_overwrite_the_first(env):
    q1 = send("Amit Gupta", "first")
    out = send("Priya Nair", "second")
    assert q1 == "Send to Amit Gupta: first?"
    assert out.startswith(q1)  # the open question is still draft 1
    assert "Priya Nair: second" in out  # draft 2 is named, queued
    assert sendable(env)["question"] == q1


def test_each_draft_needs_its_own_yes_in_order(env, monkeypatch):
    sent = []
    monkeypatch.setattr(wa, "_send", lambda p: sent.append((p["name"], p["text"])) or f"Sent to {p['name']}.")
    send("Amit Gupta", "first")
    send("Priya Nair", "second")
    r1 = wa.confirm({"answer": "yes"})
    assert sent == [("Amit Gupta", "first")] and "Priya Nair" in r1
    assert sendable(env)["question"] == "Send to Priya Nair: second?"
    wa.confirm({"answer": "yes"})
    assert sent == [("Amit Gupta", "first"), ("Priya Nair", "second")]
    assert wa.confirm({"answer": "yes"}).lower().startswith("okay, nothing sent")


def test_no_drops_only_the_current_draft_and_asks_about_the_next(env, monkeypatch):
    sent = []
    monkeypatch.setattr(wa, "_send", lambda p: sent.append(p["name"]) or "Sent.")
    send("Amit Gupta", "first")
    send("Priya Nair", "second")
    r = wa.confirm({"answer": "no"})
    assert sent == [] and "Priya Nair" in r
    wa.confirm({"answer": "yes"})
    assert sent == ["Priya Nair"]


def test_same_draft_twice_is_not_doubled(env, monkeypatch):
    sent = []
    monkeypatch.setattr(wa, "_send", lambda p: sent.append(p["name"]) or "Sent.")
    send("Amit Gupta", "first")
    send("Amit Gupta", "first")
    wa.confirm({"answer": "yes"})
    wa.confirm({"answer": "yes"})
    assert sent == ["Amit Gupta"]


def test_too_many_drafts_refuses_loudly_and_keeps_the_first(env):
    for n in range(5):
        send("Amit Gupta", f"msg {n}")
    with pytest.raises(wa.HandsError):
        send("Priya Nair", "one too many")
    assert sendable(env)["question"] == "Send to Amit Gupta: msg 0?"


def test_a_second_draft_that_needs_a_question_keeps_the_first(env, monkeypatch):
    sent = []
    monkeypatch.setattr(wa, "_send", lambda p: sent.append((p["name"], p["text"])) or "Sent.")
    send("Amit Gupta", "first")
    with pytest.raises(wa.HandsError, match="Who is Zed"):
        send("Zed", "second")
    # his answer to "Who is Zed?" names the contact; the saved text "second" is used
    out = wa.whatsapp_send({"contact": "Priya Nair", "text": ""})
    assert "Priya Nair: second" in out
    wa.confirm({"answer": "yes"})
    wa.confirm({"answer": "yes"})
    assert sent == [("Amit Gupta", "first"), ("Priya Nair", "second")]


def test_two_drafts_in_one_command_hide_the_text_in_the_reply_and_the_log(env, monkeypatch, capsys):
    reply = stub(("whatsapp_send", {"contact": "Amit Gupta", "text": SECRET}),
                 ("whatsapp_send", {"contact": "Priya Nair", "text": SECRET + " two"}))
    out = say(monkeypatch, capsys, "message both", reply)
    assert "hunter2" not in out
    log = env.tmp / "hands_log.jsonl"
    assert not log.exists() or "hunter2" not in log.read_text()
    assert sendable(env)["question"].startswith("Send to Amit Gupta")


# ---- item E ----
def test_not_understood_line_is_plain_and_does_not_echo_him(env, monkeypatch, capsys):
    out = say(monkeypatch, capsys, SECRET, stub(("none", {})))
    assert "hunter2" not in out
    low = out.lower()
    assert "can't do that" in low or "did not understand" in low
    assert "did not catch" not in low and len(out.split()) < 20


def test_phone_is_not_told_done_when_nothing_ran(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    out = say(monkeypatch, capsys, SECRET, stub(("none", {})))
    lines = out.splitlines()
    spoken = [l for l in lines if l.startswith("PHONE_SPOKEN:")]
    screen = [l for l in lines if l.startswith("PHONE_SAY:")]
    assert screen and "done" not in screen[-1].lower() and "hunter2" not in out
    assert spoken and "done" not in spoken[-1].lower()


def test_real_steps_still_say_done(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    out = say(monkeypatch, capsys, "open arc", stub(("open_app", {"name": "Arc"})))
    assert "PHONE_SAY: open app Arc, done" in out
