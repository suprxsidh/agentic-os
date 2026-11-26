"""Part 6 spoken replies, written from the design (docs/superpowers/specs/2026-11-23-kai-stage2-parts-6-7-design.md).

Rules under test: tools give short phrases, code joins them, no model call, at most 12 words,
tone only (empty) for simple actions, words for outward actions, questions, failures and "not confirmed"."""
import pytest

from agentic_os import hands, hands_spoken, hands_tools, mac_apps, phone_link

UNCONFIRMED = "I pressed send, but could not check it went"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    monkeypatch.setenv("HANDS_ALIAS_FILE", str(tmp_path / "aliases.json"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    model_calls = []
    monkeypatch.setattr(hands, "_real_model", lambda *a, **k: model_calls.append(a) or pytest.fail("model called"))
    monkeypatch.setattr(hands_tools, "RUNNER", lambda *a, **k: pytest.fail("real tool call"))
    monkeypatch.setattr(mac_apps, "_index_applications", lambda: [])
    monkeypatch.setattr(hands.hands_trace, "_version", lambda: "test")
    monkeypatch.setattr(hands.shutil, "which", lambda *a, **k: "/nonexistent/terminal-notifier")
    monkeypatch.setattr(hands, "_wait_for_click", lambda *a, **k: None)
    monkeypatch.setattr(hands, "VERIFY", {t: (lambda a, r: None) for t in hands.REGISTRY})  # checks pass
    return monkeypatch


def _tool(env, name, result):
    schema = hands.REGISTRY[name][0]
    env.setitem(hands.REGISTRY, name, (schema, (lambda args: result) if not isinstance(result, Exception)
                                       else (lambda args: (_ for _ in ()).throw(result))))


def _decide(env, steps, ask=None):
    reply = {"steps": [{"tool": t, "args": a} for t, a in steps], "say": "model chatter", "actions_heard": len(steps),
             "ask": ask, "tier": "cheap"}
    env.setattr(hands, "decide", lambda text, pending: reply)


def _spoken(capsys, text="do it"):
    hands.run(text)
    lines = capsys.readouterr().out.splitlines()
    got = [l[len("PHONE_SPOKEN: "):] for l in lines if l.startswith("PHONE_SPOKEN: ")]
    assert got, "no PHONE_SPOKEN line: " + repr(lines)
    return got[0]


def _words(s):
    return len(s.split())


@pytest.mark.parametrize("tool,args,result", [
    ("transport", {"action": "pause"}, "paused YouTube"),
    ("transport", {"action": "next"}, "next track"),
    ("mac_control", {"action": "volume", "value": 30}, "volume 30"),
    ("open_app", {"name": "Arc"}, "opened Arc"),
])
def test_simple_actions_are_tone_only(env, capsys, tool, args, result):
    _tool(env, tool, result)
    _decide(env, [(tool, args)])
    assert _spoken(capsys) == ""


def test_whatsapp_prepared_card_has_words(env, capsys):
    _tool(env, "whatsapp_send", "typed the message for Pinky, press Send")
    _decide(env, [("whatsapp_send", {"contact": "Pinky", "text": "hi"})])
    s = _spoken(capsys)
    assert s and _words(s) <= 12


def test_whatsapp_sent_has_words(env, capsys):
    _tool(env, "confirm", "Sent.")
    _decide(env, [("confirm", {"answer": "yes"})])
    s = _spoken(capsys)
    assert s and _words(s) <= 12


def test_question_has_words(env, capsys):
    _decide(env, [], ask="Which Pinky do you mean?")
    s = _spoken(capsys)
    assert "Pinky" in s and _words(s) <= 12


def test_failed_step_has_words(env, capsys):
    _tool(env, "open_app", RuntimeError("boom"))
    _decide(env, [("open_app", {"name": "Arc"})])
    s = _spoken(capsys)
    assert s.strip() and _words(s) <= 12


def test_unconfirmed_send_says_exact_words(env, capsys):
    # a tap on the card sends; the send could not be checked
    env.setenv("HANDS_TAP", "card1:yes")
    env.setattr(hands.hands_whatsapp, "confirm_tap", lambda cid, ans: (True, "pressed Send, not confirmed"))
    s = _spoken(capsys, "[tap]")
    assert s == UNCONFIRMED
    assert _words(s) <= 12  # the brief says 10 words; it is 9, and still fits


def test_unconfirmed_send_in_a_joined_reply_says_only_that():
    ran = [("whatsapp_send", {}, "typed"), ("confirm", {}, "pressed Send, not confirmed")]
    assert hands_spoken.for_steps(ran, partial=True) == UNCONFIRMED


def test_long_multistep_reply_never_exceeds_12_words(env, capsys):
    long_result = "opened the application called Safari with a great many extra words in the result line"
    for t in ("open_app", "close_app", "open_url"):
        _tool(env, t, long_result)
    _decide(env, [("open_app", {"name": "A"}), ("close_app", {"name": "B"}), ("open_url", {"url": "https://x.y"})])
    s = _spoken(capsys)
    assert _words(s) <= 12


def test_for_steps_long_input_is_capped(env):
    ran = [("open_app", {}, "opened " + " ".join(["word"] * 20)), ("open_url", {}, "opened another long thing here")]
    assert _words(hands_spoken.for_steps(ran)) <= 12


def test_multistep_join_is_one_sentence(env):
    ran = [("add_task", {}, "added"), ("note_to_kai", {}, "saved")]
    s = hands_spoken.for_steps(ran)
    assert s and "\n" not in s
    assert _words(s) <= 12
    assert s.count(".") <= 1


def test_empty_steps_give_empty_spoken(env):
    assert hands_spoken.for_steps([]) == ""


def test_no_model_call_when_joining(env, capsys):
    _tool(env, "add_task", "added")
    _tool(env, "note_to_kai", "saved")
    _decide(env, [("add_task", {"text": "x"}), ("note_to_kai", {"text": "y"})])
    # _real_model and every provider call fail the test if touched (see env fixture)
    env.setattr(hands, "_real_model", lambda *a, **k: pytest.fail("model called"))
    _spoken(capsys)


def test_mac_reply_carries_spoken_field_empty_for_tone_only(env):
    reply = phone_link._spoken_for("", True, "paused", "Heard: x")
    assert reply == ""
    assert phone_link._spoken_for("Message ready", False, "x", "y") == "Message ready"


# Real failing case (phone_log seq 463): a long ask spoke the generic failure line.
LONG_ASK = ("Which project should the kai.md and manager.md files go in? "
            "For example agentic-os, or should I start a new folder?")


def test_ask_speaks_the_question_part_not_the_failure_line(env, capsys):
    _decide(env, [], ask=LONG_ASK)
    s = _spoken(capsys)
    assert s == "Which project should the kai.md and manager.md files go in?"
    assert hands_spoken.FAIL_FALLBACK not in s


def test_ask_keeps_pending_so_the_answer_continues(env, capsys):
    _decide(env, [], ask=LONG_ASK)
    _spoken(capsys)
    assert hands.take_pending() == LONG_ASK  # the full question is kept for the answer


def test_long_question_is_cut_to_cap_keeping_the_start():
    q = "Do you want me to move all of the old notes from the downloads folder into the archive folder now?"
    s = hands_spoken.for_question(q)
    assert s and _words(s) <= 12 and s.startswith("Do you want me to move")


def test_question_picks_question_sentence_not_example():
    s = hands_spoken.for_question("Sure. Which file? For example a.txt or b.txt, or something else entirely please?")
    assert s == "Which file?"


def test_empty_question_uses_ask_fallback():
    assert hands_spoken.for_question("  ") == hands_spoken.ASK_FALLBACK
