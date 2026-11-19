"""Kai fixes from self-test 2 (branch kai-fixes-2). His exact lines are the regression tests."""
import json
from datetime import date

import pytest

from agentic_os import managers, meeting, record
from test_cli_managers import room  # noqa: F401
from test_record import TODAY, Chain, brain, state  # noqa: F401


def _guitar(brain):
    (brain / "projects" / "guitar-app.md").write_text("# guitar-app\n**Status:** active\n")
    managers.save_manager(brain, managers.Manager(project="guitar-app", band="active",
                                                  last_contact=date(2026, 9, 1)))


def _reply(*items):
    return json.dumps({"updates": list(items)})


# ---- 1. ledger safety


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


# ---- 3. radar: most urgent across everything, what is waiting
T2 = date(2026, 11, 11)


def _radar_brain(tmp_path):
    from test_meeting import _brain

    root = _brain(tmp_path, ["guitar-app", "masters-27", "stride", "worlds-game", "vyoma",
                             "videosearch", "old-done"])
    n = root / "projects"
    (n / "guitar-app.md").write_text("# guitar-app\n**Status:** active\n\n## Deadlines\n"
                                     "- 2026-11-12 live guitar test of Practice mode\n")
    (n / "masters-27.md").write_text(
        "# masters-27\n\n## TOEFL prep, 2026-11-11 (exam 2026-11-13)\n"
        "Tests 8-10 not built (waiting on his yes; time-limited).\n")
    (n / "stride.md").write_text("# stride\n")
    (n / "worlds-game.md").write_text("# worlds-game\nBlocked on: user hand-test (r17 seamless descent).\n")
    (n / "vyoma.md").write_text("# vyoma\n- 2026-11-12 freelance demo\n## Deadlines\n- 2026-11-12 vyoma demo\n")
    (n / "videosearch.md").write_text("# EEN videosearch\n**Status:** work\n- 2026-11-12 work thing\n")
    (n / "old-done.md").write_text("# old-done\n## Deadlines\n- 2026-11-12 x\n")
    managers.add_deadline(root, "guitar-app", date(2026, 11, 12), "live guitar test of Practice mode")
    managers.add_deadline(root, "vyoma", date(2026, 11, 12), "vyoma demo")
    m = managers.load_manager(root, "old-done", T2)
    m.band = "hard_completed"
    managers.save_manager(root, m)
    (root / "tasks").mkdir(exist_ok=True)
    (root / "tasks" / "personal.md").write_text("- [ ] stride demo !2026-11-16 #stride\n"
                                                "- [x] old thing !2026-11-14 #stride\n")
    return root


def test_radar_scan_finds_dates_ranks_and_skips_freelance_done_een(tmp_path):
    from agentic_os import radar

    root = _radar_brain(tmp_path)
    items = radar.dated_items(root, T2)
    got = [(i["date"], i["project"]) for i in items]
    assert got == [("2026-11-12", "guitar-app"), ("2026-11-13", "masters-27"),
                   ("2026-11-16", "stride")]
    assert "TOEFL prep" in items[1]["text"] and "2026-11-11" not in items[1]["text"]
    assert [w["project"] for w in radar.waiting_items(root, T2)].count("worlds-game") == 1


# ---- 4. names, aliases, open


def test_manager_notes_never_repeat(tmp_path):
    m = managers.Manager(project="g", notes=["alias: fretcoach", "alias: fretcoach", "b"])
    assert managers.render(m).count("alias: fretcoach") == 1


# ---- 5. walk restart and park it


# ---- 6. ledger hygiene
def test_undo_restores_exact_old_text(brain):
    mgr = brain / "kai" / "managers" / "stride.md"
    mgr.write_text("# Manager: stride\nband: active\nlast_contact: 2026-09-01\n")  # short, hand-written
    files = [mgr, brain / "projects" / "stride.md", brain / "kai" / "loops.md",
             brain / "tasks" / "personal.md"]
    before = {f: f.read_text() for f in files}
    record.record(brain, [{"kind": "deadline", "project": "stride", "text": "stride demo",
                           "date": "2026-11-16"}], "q", "room", TODAY)
    assert "2026-11-16" in mgr.read_text() and "## Deadlines" in (brain / "projects" / "stride.md").read_text()
    out = record.undo(brain, TODAY)
    assert out.startswith("Undone") and "stayed" not in out
    assert {f: f.read_text() for f in files} == before


def test_undo_state_leaves_no_blank_fields(brain):
    mgr = brain / "kai" / "managers" / "binge-butler.md"
    mgr.write_text("# Manager: binge-butler\nband: active\nlast_contact: 2026-09-01\n")
    before = mgr.read_text()
    record.record(brain, [state("binge-butler")], "q", "room", TODAY)
    record.undo(brain, TODAY)
    assert mgr.read_text() == before
    assert "deferred_text" not in mgr.read_text()


def test_undo_falls_back_when_file_moved_on(brain):
    record.record(brain, [state("deck")], "q", "room", TODAY)
    note = brain / "projects" / "deck.md"
    note.write_text(note.read_text() + "\nhand edit\n")
    out = record.undo(brain, TODAY)
    assert out.startswith("Undone") and "hand edit" in note.read_text()
    assert "done (2026-11-11)" not in note.read_text()


def test_backup_follows_ledger_dir(brain):
    record.record(brain, [state("deck")], "q", "room", TODAY)
    assert not (brain / "_ledger-backup").exists()
    assert (brain / "ledger" / "_ledger-backup" / "2026-11-11" / "projects__deck.md").is_file()


# ---- 7. scope it
SCOPE_REPLY = json.dumps({"steps": [
    {"size": "S", "step": "List who runs AI channels"}, {"size": "M", "step": "Add a sign-up page"},
    {"size": "M", "step": "Add Stripe monthly billing"}, {"size": "L", "step": "Per-channel config UI"}],
    "doubt": "Who is the first buyer"})


class ScopeChain:
    def __init__(self, reply=SCOPE_REPLY):
        self.reply, self.calls = reply, []

    def complete(self, tier, system, messages):
        self.calls.append((system, str(messages[0].content)))
        return self.reply


# ---- 8. work questions
@pytest.mark.parametrize("line", ["whats left on een videosearch? the scanner part",
                                  "status of videosearch", "what is the eagle eye thing"])
def test_een_questions_get_the_fixed_line_and_no_model(tmp_path, line):
    from test_meeting import Chain as MChain, _brain

    root = _brain(tmp_path, ["videosearch", "guitar-app"])
    (root / "projects" / "videosearch.md").write_text("# EEN videosearch\n**Status:** work\nsecret scanner part\n")
    chain = MChain()
    res = meeting.kai_route(root, line, chain, T2)
    assert res["note"] == meeting.EEN_NOTE and chain.calls == []


# ---- 9. status answers do not contradict


def test_router_note_not_used_when_managers_answer_a_status_ask(tmp_path):
    from test_meeting import Chain as MChain, _brain

    root = _brain(tmp_path, ["vyoma", "guitar-app"])
    chain = MChain(answer="Fine.", route_text=json.dumps(
        {"picked": ["vyoma"], "note": "I see no current status in the notes."}))
    res = meeting.kai_route(root, "whats blocked across the board", chain, T2)
    assert "no current status" not in res["note"]


# ---- ledger and room together (cli path)


# ---- cli: ledger and room on one line


