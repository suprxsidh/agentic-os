"""Step 4 of docs/superpowers/specs/2026-11-20-kai-generic-fixes.md: misheard names.

Interfaces these tests expect:
- The model may reply {"steps": [], "unsure": {"heard": "...", "guess": "..."}}.
  parse_reply returns "unsure" (the dict, or None) and turns it into ask "Did you mean <guess>?"; steps are dropped.
- run() asks that question with set_pending(question, payload={"unsure": {heard, guess, text}}).
- A yes arrives as the confirm tool: confirm runs the saved request once more with the guess
  (hands.run_guess). A no drops it. The re-run never asks a second time and never runs confirm.
"""
import json

import pytest

from agentic_os import hands, hands_tools, hands_whatsapp, mac_apps
from agentic_os.hands_store import HandsError, take_pending_payload


def jr(steps=(), ask="", unsure=None, heard=None):
    d = {"steps": [{"tool": t, "args": a} for t, a in steps], "say": ""}
    d["actions_heard"] = sum(1 for t, _ in steps if t != "none") if heard is None else heard
    if ask:
        d["ask"] = ask
    if unsure is not None:
        d["unsure"] = unsure
    return json.dumps(d)


U = {"heard": "very tassium", "guess": "Veritasium"}


# ---- parse_reply ----
def test_unsure_becomes_one_question_and_no_steps():
    r = hands.parse_reply(jr([("web_search", {"query": "very tassium"})], unsure=U))
    assert r["unsure"] == U and r["ask"] == "Did you mean Veritasium?" and r["steps"] == []


def test_no_unsure_means_none():
    assert hands.parse_reply(jr([("plate", {})]))["unsure"] is None
    assert hands.parse_reply(jr(ask="Which one?"))["unsure"] is None


@pytest.mark.parametrize("bad", ["Veritasium", ["a"], {"heard": "x"}, {"guess": "y"}, {"heard": "", "guess": "y"},
                                 {"heard": "x", "guess": "  "}, {"heard": 1, "guess": "y"},
                                 {"heard": "x", "guess": "y\nz"}, {"heard": "x", "guess": "y" * 300}])
def test_bad_unsure_is_rejected(bad):
    with pytest.raises(HandsError):
        hands.parse_reply(jr(unsure=bad))


def test_prompt_teaches_unsure_and_pointer_only_recent():
    assert "unsure" in hands.RULES and "heard" in hands.RULES and "guess" in hands.RULES
    assert "only" in hands.RULES.split("recent in Data")[1][:200].lower()


def test_dry_run_shows_unsure(monkeypatch):
    monkeypatch.setattr(hands, "model_call", lambda *a: jr(unsure=U))
    monkeypatch.setattr(hands, "build_context", lambda: {})
    out = hands.dry_run("open very tassium")
    assert out["ask"] == "Did you mean Veritasium?" and out["unsure"] == U


# ---- the full flow ----
@pytest.fixture
def env(tmp_path, monkeypatch):
    for k, v in {"HANDS_PENDING_FILE": "pending.json", "HANDS_ALIAS_FILE": "aliases.json",
                 "HANDS_LOG": "hands_log.jsonl", "HANDS_PREFS": "no_prefs.json"}.items():
        monkeypatch.setenv(k, str(tmp_path / v))
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.delenv("HANDS_SOURCE", raising=False)
    monkeypatch.delenv("HANDS_STUB_REPLY", raising=False)
    monkeypatch.setattr(hands, "_real_model", lambda *a: pytest.fail("real model called"))
    monkeypatch.setattr(hands, "build_context", lambda: {})
    monkeypatch.setattr(hands, "VERIFY", {})
    monkeypatch.setattr(hands.shutil, "which", lambda *a, **k: None)
    notices, ran, seen = [], [], []
    monkeypatch.setattr(hands, "banner", lambda text, *a, **k: notices.append(text))

    def open_url(args):
        ran.append(args)
        return "opened " + args["url"]
    monkeypatch.setitem(hands.REGISTRY, "open_url", (hands.REGISTRY["open_url"][0], open_url))
    replies = []

    def model(tier, system, user):
        seen.append(user)
        return replies.pop(0)
    monkeypatch.setattr(hands, "model_call", model)
    return {"notices": notices, "ran": ran, "seen": seen, "replies": replies}


YES = jr([("confirm", {"answer": "yes"})])
NO = jr([("confirm", {"answer": "no"})])
OPEN = jr([("open_url", {"url": "https://www.youtube.com/@veritasium"})])


def test_unsure_asks_and_runs_nothing(env, capsys):
    env["replies"].append(jr(unsure=U))
    assert hands.run("open very tassium on youtube") == 0
    assert capsys.readouterr().out.strip() == "Did you mean Veritasium?"
    assert env["ran"] == [] and env["notices"] == ["Did you mean Veritasium?"]
    assert hands.take_pending() == "Did you mean Veritasium?"


def test_pending_payload_holds_the_request(env):
    env["replies"].append(jr(unsure=U))
    hands.run("open very tassium on youtube")
    assert hands.take_pending() == "Did you mean Veritasium?"
    p = take_pending_payload()
    assert p == {"unsure": {**U, "text": "open very tassium on youtube"}}


def test_yes_runs_the_request_with_the_guess(env, capsys):
    env["replies"].append(jr(unsure=U))
    hands.run("open very tassium on youtube")
    capsys.readouterr()
    env["replies"] += [YES, OPEN]
    assert hands.run("yes") == 0
    assert env["ran"] == [{"url": "https://www.youtube.com/@veritasium"}]
    rerun_prompt = env["seen"][-1]
    assert "open very tassium on youtube" in rerun_prompt and "Veritasium" in rerun_prompt
    out = capsys.readouterr().out
    assert "opened https://www.youtube.com/@veritasium" in out and "[hidden]" not in out


def test_no_drops_it(env, capsys):
    env["replies"].append(jr(unsure=U))
    hands.run("open very tassium on youtube")
    env["replies"].append(NO)
    assert hands.run("no") == 0
    assert env["ran"] == [] and len(env["seen"]) == 2  # no re-run model call
    assert take_pending_payload() is None


def test_rerun_that_is_unsure_again_asks_once_and_runs_nothing(env):
    env["replies"].append(jr(unsure=U))
    hands.run("open very tassium on youtube")
    env["replies"] += [YES, jr(unsure={"heard": "a", "guess": "Other"})]
    hands.run("yes")
    assert env["ran"] == []
    assert hands.take_pending() == "Did you mean Other?"


def test_rerun_never_runs_confirm(env):
    env["replies"].append(jr(unsure=U))
    hands.run("open very tassium on youtube")
    env["replies"] += [YES, YES]
    rc = hands.run("yes")
    assert env["ran"] == [] and rc == 1  # failed loudly instead of looping


def test_late_yes_does_nothing(env, monkeypatch):
    env["replies"].append(jr(unsure=U))
    hands.run("open very tassium on youtube")
    monkeypatch.setattr(hands_whatsapp, "take_pending_payload", lambda now=None: take_pending_payload(now=9e12))
    env["replies"] += [YES]
    hands.run("yes")
    assert env["ran"] == []


def test_phone_hears_the_question_and_keeps_nothing(env, monkeypatch, capsys):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    env["replies"].append(jr(unsure=U))
    hands.run("open very tassium on youtube")
    spoken = [x for x in capsys.readouterr().out.splitlines() if x.startswith("PHONE_SAY:")]
    assert spoken == ["PHONE_SAY: Did you mean Veritasium?"]
    assert hands.take_pending() is None


def test_confirm_yes_without_unsure_payload_is_unchanged(env):
    assert hands_whatsapp.confirm({"answer": "yes"}) == "Okay, nothing sent."
