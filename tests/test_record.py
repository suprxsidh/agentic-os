import json
from datetime import date

import pytest

from agentic_os import managers, meeting, record

TODAY = date(2026, 11, 11)


class Chain:
    def __init__(self, reply):
        self.reply, self.calls, self.failures = reply, 0, []

    def complete(self, tier, system, messages):
        self.calls += 1
        self.last_user = messages[-1].content
        return self.reply


@pytest.fixture
def brain(tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_LEDGER_DIR", str(tmp_path / "ledger"))
    monkeypatch.setenv("KAI_IDEAS_FILE", str(tmp_path / "ideas.md"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "projects").mkdir()
    (tmp_path / "kai" / "about").mkdir(parents=True)
    (tmp_path / "tasks").mkdir()
    (tmp_path / "tasks" / "personal.md").write_text("# Personal tasks\n\n")
    (tmp_path / "tasks" / "freelance.md").write_text("# Freelance tasks\n\n")
    (tmp_path / "projects" / "deck.md").write_text(
        "# deck\n\n**Path:** ~/nowhere\n**Status:** v1 built\n**Last touched:** 2026-08-27. Smoke test pending.\n\n"
        "## What it is\nA dashboard.\n")
    (tmp_path / "projects" / "stride.md").write_text("# stride\n\n## Current state\nok\n")
    (tmp_path / "projects" / "vyoma.md").write_text("# vyoma\n**Status:** active\n")
    (tmp_path / "projects" / "videosearch.md").write_text("# EEN videosearch\n**Status:** work\n")
    (tmp_path / "projects" / "binge-butler.md").write_text("# binge-butler\n**Status:** shipped\n")
    (tmp_path / "kai" / "about" / "deck.md").write_text("# deck\nFleet dashboard.\n")
    (tmp_path / "kai" / "loops.md").write_text(
        "# Open loops\n- [ ] deck untouched 76 days | key=proj-deck surfaced=2026-11-05 count=7\n")
    (tmp_path / "kai" / "aliases.json").write_text('{"fretcoach": "guitar-app"}')
    for p in ("deck", "stride", "vyoma", "binge-butler", "videosearch"):
        managers.save_manager(tmp_path, managers.Manager(project=p, band="active",
                                                         last_contact=date(2026, 9, 1)))
    return tmp_path


def state(project, status="done", **kw):
    return {"kind": "state", "project": project, "status": status, "text": "", **kw}


def rec(brain, ups, quote="q"):
    return record.record(brain, ups, quote, "cli", TODAY)


def test_state_updates_every_file(brain):
    res = rec(brain, [state("deck")])
    assert "deck note" in res["receipt"] and "deck manager" in res["receipt"]
    assert res["receipt"].endswith("Undo?")
    note = (brain / "projects" / "deck.md").read_text()
    assert "**Status:** done (2026-11-11)" in note
    assert "**Last touched:** 2026-11-11. Smoke test pending." in note
    assert "A dashboard." in note  # prose untouched
    assert managers.load_manager(brain, "deck", TODAY).band == "hard_completed"
    assert "State: done (2026-11-11)" in (brain / "kai" / "about" / "deck.md").read_text()
    assert "[x] deck untouched" in (brain / "kai" / "loops.md").read_text()
    assert (brain / "ledger" / "_ledger-backup" / "2026-11-11" / "projects__deck.md").read_text().count("v1 built") == 1


def test_state_active_sets_last_contact_and_text(brain):
    rec(brain, [state("deck", "done")])
    rec(brain, [state("deck", "active", status_text="active hobby")])
    m = managers.load_manager(brain, "deck", TODAY)
    assert m.band == "active" and m.last_contact == TODAY
    assert "**Status:** active hobby" in (brain / "projects" / "deck.md").read_text()


def test_idempotent(brain):
    rec(brain, [state("deck")])
    before = (brain / "projects" / "deck.md").read_text()
    again = rec(brain, [state("deck")])
    assert again["entries"] == [] and again["receipt"] == ""
    assert (brain / "projects" / "deck.md").read_text() == before
    assert len(record.read_ledger(brain)) == 1


def test_deadline_everywhere(brain):
    u = {"kind": "deadline", "project": "stride", "text": "demo", "date": "2026-11-13"}
    res = rec(brain, [u])
    assert "- 2026-11-13 demo" in (brain / "projects" / "stride.md").read_text()
    assert "2026-11-13 demo" in managers.load_manager(brain, "stride", TODAY).deadlines
    assert "until=2026-11-13" in (brain / "kai" / "loops.md").read_text()
    assert "- [ ] demo !2026-11-13 #stride" in (brain / "tasks" / "personal.md").read_text()
    assert "tasks" in res["receipt"]
    n = len(record.read_ledger(brain))
    assert rec(brain, [u])["entries"] == [] and len(record.read_ledger(brain)) == n


def test_deadline_freelance_task_file(brain):
    rec(brain, [{"kind": "deadline", "project": "vyoma", "text": "ship", "date": "2026-11-20"}])
    assert "- [ ] ship !2026-11-20 @vyoma #vyoma" in (brain / "tasks" / "freelance.md").read_text()


def test_alias(brain):
    rec(brain, [{"kind": "alias", "project": "binge-butler", "alias": "laziness",
                 "target": "binge-butler", "text": ""}])
    assert json.loads((brain / "kai" / "aliases.json").read_text())["laziness"] == "binge-butler"
    assert "alias: laziness" in managers.load_manager(brain, "binge-butler", TODAY).notes
    assert json.loads((brain / "kai" / "aliases.json").read_text())["fretcoach"] == "guitar-app"


def test_idea_decision_fact(brain):
    rec(brain, [{"kind": "idea", "project": None, "text": "gym roast bot for friends"}])
    assert "gym roast bot" in (brain / "ideas.md").read_text()
    rec(brain, [{"kind": "decision", "project": "stride", "text": "Use Gemini"}])
    rec(brain, [{"kind": "fact", "project": "stride", "text": "Runs on Pixel"},
                {"kind": "preference", "project": None, "text": "no emoji"}])
    note = (brain / "projects" / "stride.md").read_text()
    assert "## Decisions\n- 2026-11-11: Use Gemini" in note
    assert "## Notes\n- 2026-11-11 (fact): Runs on Pixel" in note
    assert len(record.read_ledger(brain)) == 4


def test_undo_restores_everything(brain):
    orig = {p: (brain / p).read_text() for p in
            ("projects/deck.md", "kai/about/deck.md", "kai/loops.md", "tasks/personal.md")}
    rec(brain, [state("deck")])
    rec(brain, [{"kind": "decision", "project": "deck", "text": "ship it"}])
    out = record.undo(brain, TODAY)
    assert out.startswith("Undone")
    assert "ship it" not in (brain / "projects" / "deck.md").read_text()
    assert "## Decisions" not in (brain / "projects" / "deck.md").read_text()
    record.undo(brain, TODAY)
    assert managers.load_manager(brain, "deck", TODAY).band == "active"
    assert (brain / "projects" / "deck.md").read_text() == orig["projects/deck.md"]
    assert (brain / "kai" / "about" / "deck.md").read_text() == orig["kai/about/deck.md"]
    assert "[ ] deck untouched" in (brain / "kai" / "loops.md").read_text()
    assert all(r["undone"] for r in record.read_ledger(brain))
    assert record.undo(brain, TODAY) == "Nothing to undo."


def test_undo_by_id_and_deadline(brain):
    rec(brain, [{"kind": "deadline", "project": "stride", "text": "demo", "date": "2026-11-13"}])
    eid = record.read_ledger(brain)[0]["id"]
    record.undo(brain, TODAY, eid)
    assert "demo" not in (brain / "tasks" / "personal.md").read_text()
    assert "demo" not in (brain / "kai" / "loops.md").read_text()
    assert managers.load_manager(brain, "stride", TODAY).deadlines == []


def test_een_never_touched(brain):
    before = (brain / "projects" / "videosearch.md").read_text()
    with pytest.raises(record.Refused):
        rec(brain, [state("videosearch")])
    assert (brain / "projects" / "videosearch.md").read_text() == before
    assert record.read_ledger(brain) == []
    ups, asks = record.validate(brain, [{"kind": "state", "project": "videosearch", "status": "done"}], TODAY)
    assert ups == [] and "work project" in asks[0]
    chain = Chain(json.dumps({"updates": [{"kind": "state", "project": "videosearch", "status": "done"}]}))
    r = record.handle_turn(brain, "videosearch is done", chain, TODAY, "room")
    assert "work project" in r["note"] and not r["applied"]
    assert (brain / "projects" / "videosearch.md").read_text() == before
    assert managers.load_manager(brain, "videosearch", TODAY).band == "active"


def test_validate_asks_not_applies(brain):
    ups, asks = record.validate(brain, [{"kind": "state", "project": None, "status": "done"}], TODAY)
    assert ups == [] and asks == ["Which project is done?"]
    ups, asks = record.validate(brain, [{"kind": "state", "project": "zzzzz", "status": "done"}], TODAY)
    assert ups == [] and "do not know a project" in asks[0]
    ups, asks = record.validate(brain, [{"kind": "state", "project": "deck", "status": "sort of"}], TODAY)
    assert ups == [] and "What state" in asks[0]
    ups, asks = record.validate(brain, [{"kind": "deadline", "project": "deck", "text": "x", "date": "2020-01-01"}], TODAY)
    assert ups == [] and "YYYY-MM-DD" in asks[0]


def test_validate_fuzzy_and_alias(brain):
    ups, _ = record.validate(brain, [{"kind": "state", "project": "Deck", "status": "done"}], TODAY)
    assert ups[0]["project"] == "deck"
    (brain / "kai" / "aliases.json").write_text('{"laziness": "binge-butler"}')
    ups, _ = record.validate(brain, [{"kind": "state", "project": "laziness", "status": "done"}], TODAY)
    assert ups[0]["project"] == "binge-butler"


def test_handle_turn_applies_and_skips_questions(brain):
    chain = Chain(json.dumps({"updates": [{"kind": "state", "project": "deck", "status": "done"}]}))
    assert record.handle_turn(brain, "what is deck?", chain, TODAY, "room") is None
    assert record.handle_turn(brain, "is deck done", chain, TODAY, "room") is None
    assert chain.calls == 0
    r = record.handle_turn(brain, "deck is done", chain, TODAY, "room")
    assert chain.calls == 1 and r["applied"]
    assert r["note"].endswith("Updated: deck note, deck manager, deck about, loops. Undo?")
    assert record.handle_turn(brain, "undo", chain, TODAY, "room")["note"].startswith("Undone")
    assert chain.calls == 1


def test_handle_turn_ambiguous_asks(brain):
    chain = Chain(json.dumps({"updates": [{"kind": "state", "project": None, "status": "done"}]}))
    r = record.handle_turn(brain, "its done", chain, TODAY, "room")
    assert (r["note"], r["applied"]) == ("Which project is done?", False)
    assert record.read_ledger(brain) == []
    assert (brain / "projects" / "deck.md").read_text().count("v1 built") == 1


def test_manager_chat_default_project(brain):
    chain = Chain(json.dumps({"updates": [{"kind": "decision", "project": None, "text": "Use SQLite"}]}))
    chain.reply = json.dumps({"updates": [{"kind": "decision", "project": None, "text": "Use SQLite"}]})
    r = record.handle_turn(brain, "we will use sqlite", chain, TODAY, "manager:stride", "stride")
    assert r["applied"] and "Use SQLite" in (brain / "projects" / "stride.md").read_text()


def test_outward_becomes_ask(brain):
    chain = Chain("{}")
    r = record.handle_turn(brain, "delete the deck repo and git push", chain, TODAY, "room")
    assert not r["applied"] and chain.calls == 0


def test_idea_turn(brain):
    r = record.handle_turn(brain, "remember: gym roast bot idea", Chain("{}"), TODAY, "room")
    assert "ideas.md" in r["note"] and r["note"].endswith("Undo?")
    assert "gym roast bot" in (brain / "ideas.md").read_text()
    record.undo(brain, TODAY)
    assert "gym roast" not in (brain / "ideas.md").read_text()


def test_check_drift(brain):
    rec(brain, [{"kind": "idea", "project": "stride", "text": "a b c d"}])
    (brain / "projects" / "stride.md").write_text("# stride\n**Last touched:** 2026-08-01\n")
    out = record.check(brain, TODAY)
    assert any(l.startswith("stride: Last touched 2026-08-01, newest ledger") for l in out)
    assert not any("videosearch" in l for l in out)


def test_no_real_brain_writes(brain, monkeypatch, tmp_path):
    assert str(record.ledger_path(brain)).startswith(str(tmp_path))
    assert meeting.ideas_path(brain) == tmp_path / "ideas.md"


def test_een_mention_in_negation_is_not_work(brain):
    (brain / "projects" / "yt.md").write_text(
        "# YT\n**Status:** freelance (older line said work; wrong, EEN is the only work project)\n")
    assert not managers.is_een(brain, "yt")
    (brain / "projects" / "real.md").write_text("# real\n**Status:** EEN sprint\n")
    assert managers.is_een(brain, "real")


def test_log_event_kinds_and_check_ignores_them(brain):
    row = record.log_event(brain, "answer", "stride", "q -> A", "room", item="ab12", choice="A")
    assert row["kind"] == "answer" and row["source"] == "room" and row["changes"] == []
    record.log_event(brain, "loop", "stride", "loop", "kai", branch="kai/loop-1", commits=2,
                     cost=0.9, result="green", used=["ab12"])
    assert record.used_by_loop(brain, "ab12") == "kai/loop-1"
    assert record.used_by_loop(brain, "zz99") is None
    assert "answer" not in record.KINDS and record.LOG_KINDS == ("answer", "loop", "push")
    with pytest.raises(ValueError):
        record.log_event(brain, "state", "stride", "q", "x")
    (brain / "projects" / "stride.md").write_text("# stride\n**Last touched:** 2099-01-01\n")
    assert record.check(brain, TODAY) == []
    assert "answer" in record.format_entry(record.read_ledger(brain)[0])
