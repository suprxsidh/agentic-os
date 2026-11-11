"""Kai fixes from self-test 2 (branch kai-fixes-2). His exact lines are the regression tests."""
import json
from datetime import date

import pytest

from agentic_os import managers, meeting, record
from test_record import TODAY, Chain, brain  # noqa: F401


def _guitar(brain):
    (brain / "projects" / "guitar-app.md").write_text("# guitar-app\n**Status:** active\n")
    managers.save_manager(brain, managers.Manager(project="guitar-app", band="active",
                                                  last_contact=date(2026, 9, 1)))


def _reply(*items):
    return json.dumps({"updates": list(items)})


# ---- 1. ledger safety
@pytest.mark.parametrize("line", [
    "ok gym done. what should i work on",
    "whats the plan for yt-automator-2-0, what did i say i wanna do with it",
    "thats 6 things bro. pick one. and why that one",
    "wat? no. what should i work on",
])
def test_questions_and_midline_asks_never_write(brain, line):
    chain = Chain(_reply({"kind": "state", "project": "deck", "status": "done"}))
    assert record.handle_turn(brain, line, chain, TODAY, "room") is None
    assert chain.calls == 0 and record.read_ledger(brain) == []


def test_challenge_becomes_save_ask_not_a_write(brain):
    before = (brain / "projects" / "deck.md").read_text()
    chain = Chain(_reply({"kind": "decision", "project": "deck", "text": "deck is admin stuff"},
                         {"kind": "fact", "project": "deck", "text": "admin stuff"},
                         {"kind": "preference", "project": "deck", "text": "not at 10pm"}))
    line = "nah deck is like admin stuff i dont wanna do that at 10pm after gym. smth fun"
    r = record.handle_turn(brain, line, chain, TODAY, "room")
    assert r["note"] == "Save that for deck? yes/no" and not r["applied"] and r["continue"]
    assert (brain / "projects" / "deck.md").read_text() == before
    assert record.read_ledger(brain) == []
    r2 = record.handle_turn(brain, "yes", chain, TODAY, "room")
    assert r2["applied"] and "deck" in (brain / "projects" / "deck.md").read_text()
    assert chain.calls == 1  # the yes costs no model call


def test_save_ask_no_drops_it(brain):
    chain = Chain(_reply({"kind": "fact", "project": "deck", "text": "deck is admin"}))
    record.handle_turn(brain, "deck is kinda admin stuff tbh", chain, TODAY, "room")
    r = record.handle_turn(brain, "no", chain, TODAY, "room")
    assert r["note"] == "Okay, not saved." and record.read_ledger(brain) == []
    assert record.handle_turn(brain, "yes", chain, TODAY, "room") is None  # nothing pending


def test_other_text_drops_pending_ask(brain):
    chain = Chain(_reply({"kind": "fact", "project": "deck", "text": "x"}))
    record.handle_turn(brain, "deck is kinda admin stuff tbh", chain, TODAY, "room")
    record.handle_turn(brain, "what is deck?", chain, TODAY, "room")
    assert record.handle_turn(brain, "yes", chain, TODAY, "room") is None


def test_state_without_state_word_is_asked_not_written(brain):
    chain = Chain(_reply({"kind": "state", "project": "deck", "status": "done"}))
    r = record.handle_turn(brain, "deck is my favourite thing lately", chain, TODAY, "room")
    assert not r["applied"] and r["note"].startswith("Save that")
    assert managers.load_manager(brain, "deck", TODAY).band == "active"


def test_never_prints_null_project(brain):
    chain = Chain(_reply({"kind": "decision", "project": "null", "text": "gym done"},
                         {"kind": "state", "project": "none", "status": "done"}))
    r = record.handle_turn(brain, "gym is done for today so good", chain, TODAY, "room")
    assert "null" not in (r["note"] if r else "") and "none" not in (r["note"] if r else "")


def test_focus_fills_it(brain):
    chain = Chain(_reply({"kind": "state", "project": None, "status": "active"}))
    r = record.handle_turn(brain, "actually reopen it", chain, TODAY, "room", focus="binge-butler")
    assert r["applied"] and r["project"] == "binge-butler"
    assert "Focus project" in chain.last_user
    # no pronoun: the focus is not used
    chain2 = Chain(_reply({"kind": "state", "project": None, "status": "done"}))
    r2 = record.handle_turn(brain, "gym is done", chain2, TODAY, "room", focus="binge-butler")
    assert not r2["applied"] and managers.load_manager(brain, "binge-butler", TODAY).band == "active"


def test_reminder_keeps_his_words_and_alias_resolves(brain):
    _guitar(brain)
    chain = Chain(_reply({"kind": "deadline", "project": "fretcoach", "text": "test it",
                          "date": "2026-11-12"}))
    r = record.handle_turn(brain, "remind me to test fretcoach tomorrow", chain, TODAY, "room")
    assert r["applied"]
    assert "- 2026-11-12 test fretcoach" in (brain / "projects" / "guitar-app.md").read_text()
    assert "Aliases: fretcoach=guitar-app" in chain.last_user


# ---- 2. digest and about carry Direction and Decisions
YT_NOTE = ("# YT Automator 2.0\n\n**Direction (2026-11-11, Suprasidh):** sell it to people who run "
           "AI channels.\n**Status:** active\n\n## Current state\nPipeline built.\n\n"
           "## Blocked on\n- nothing\n\n" + "filler line\n" * 200 +
           "\n## Decisions\n- 2026-11-11: sell to AI-channel owners\n"
           "- 2026-11-11: later 10 dollar monthly sub\n")


def _yt(tmp_path):
    from test_meeting import _brain

    root = _brain(tmp_path, ["yt-automator-2-0"])
    (root / "projects" / "yt-automator-2-0.md").write_text(YT_NOTE)
    return root


def test_digest_has_direction_and_end_decisions(tmp_path):
    root = _yt(tmp_path)
    d = managers.digest(root, "yt-automator-2-0")
    assert "Direction: sell it to people who run AI channels" in d
    assert "10 dollar monthly sub" in d and d.index("Direction") < d.index("Decisions")
    assert len(d) < 1500


def test_about_answer_gets_direction_and_decisions(tmp_path):
    from test_meeting import Chain as MChain

    root = _yt(tmp_path)
    chain = MChain(answer="Sell it to AI channel owners.")
    meeting._about_answer(root, "yt-automator-2-0", "whats the plan for yt-automator-2-0",
                          "", chain, date(2026, 11, 11))
    user = str(chain.calls[-1][2][0].content)
    assert "sell it to people who run AI channels" in user and "monthly sub" in user
