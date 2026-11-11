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


def test_most_urgent_across_everything_names_top_three(tmp_path):
    from test_meeting import Chain as MChain

    root = _radar_brain(tmp_path)
    chain = MChain(answer="Test the guitar app, then TOEFL.")
    res = meeting.kai_route(root, "what should i work on tmrw, like whats most urgent across everything",
                            chain, T2)
    note = res["note"]
    assert note.startswith("live guitar test of Practice mode (guitar-app) is tomorrow, 2026-11-12.")
    assert "2026-11-13" in note and "2026-11-16" in note and "stride" in note
    assert "vyoma" not in note and "videosearch" not in note and "old-done" not in note
    assert len(chain.calls) == 1


def test_waiting_to_test_lists_all_projects(tmp_path):
    from test_meeting import Chain as MChain

    root = _radar_brain(tmp_path)
    chain = MChain(answer="Plenty waits.")
    res = meeting.kai_route(root, "ALL projects. which ones are waiting for me to test or approve smth",
                            chain, T2)
    note = res["note"]
    assert "masters-27" in note and "worlds-game" in note
    assert "vyoma" not in note


def test_near_deadline_line_comes_first_for_a_pick(tmp_path):
    from test_meeting import Chain as MChain

    root = _radar_brain(tmp_path)
    chain = MChain(picks=["stride"], answer="Do the demo.")
    res = meeting.kai_route(root, "im dead tired. just tell me what to do tonight. ONE thing", chain, T2)
    assert res["note"].startswith("live guitar test of Practice mode (guitar-app) is tomorrow")


# ---- 4. names, aliases, open
@pytest.mark.parametrize("line", ["open yt automator", "whats the plan for yt-automator", "turn yt automator into a sub?",
                                  "yt automator, i want to sell it", "YT-Automator 2.0 status"])
def test_yt_automator_name_forms_resolve(tmp_path, line):
    from test_meeting import _brain

    root = _brain(tmp_path, ["yt-automator-2-0", "guitar-app", "anilist-continue", "masters-27"])
    live = list(meeting._live_names(root, T2))
    named, _ = meeting.find_named(root, live, line)
    assert named == ["yt-automator-2-0"]


def test_alias_names_resolve(tmp_path):
    from test_meeting import _brain

    root = _brain(tmp_path, ["yt-automator-2-0", "guitar-app", "anilist-continue"])
    (root / "kai").mkdir(exist_ok=True)
    (root / "kai" / "aliases.json").write_text(json.dumps({"fretcoach": "guitar-app",
        "the anime one": "anilist-continue", "yt automator": "yt-automator-2-0"}))
    live = list(meeting._live_names(root, T2))
    assert meeting.find_named(root, live, "i was supposed to test fretcoach")[0] == ["guitar-app"]
    assert meeting.find_named(root, live, "status of the anime one")[0] == ["anilist-continue"]


def test_open_hobby_uses_hub_and_tells_session_the_path(tmp_path, monkeypatch):
    from test_meeting import Chain as MChain, _brain

    hub, folder = tmp_path / "stuff", tmp_path / "yt"
    hub.mkdir()
    folder.mkdir()
    root = _brain(tmp_path / "b", ["yt-automator-2-0"])
    (root / "projects" / "yt-automator-2-0.md").write_text(f"# yt\n**Path:** {folder}\n")
    monkeypatch.setenv("KAI_HUB_DIR", str(hub))
    seen = []
    monkeypatch.setattr(meeting, "LAUNCHER", lambda cwd, prompt="": (seen.append((cwd, prompt)), (True, ""))[1])
    res = meeting.kai_route(root, "open yt automator", MChain(), T2)
    assert seen[0][0] == str(hub) and str(folder) in seen[0][1] and "yt-automator-2-0" in seen[0][1]
    assert res["opened"] and str(hub) in res["note"] and str(folder) in res["note"]


def test_open_freelance_uses_own_folder(tmp_path, monkeypatch):
    from test_meeting import Chain as MChain, _brain

    hub, folder = tmp_path / "stuff", tmp_path / "vy"
    hub.mkdir()
    folder.mkdir()
    root = _brain(tmp_path / "b", ["vyoma"])
    (root / "projects" / "vyoma.md").write_text(f"# vyoma\n**Path:** {folder}\n")
    monkeypatch.setenv("KAI_HUB_DIR", str(hub))
    seen = []
    monkeypatch.setattr(meeting, "LAUNCHER", lambda cwd, prompt="": (seen.append((cwd, prompt)), (True, ""))[1])
    meeting.kai_route(root, "open vyoma", MChain(), T2)
    assert seen == [(str(folder), "")]


def test_wezterm_launch_passes_prompt(monkeypatch):
    import subprocess

    cmds = []

    class P:
        def wait(self, timeout=None): return 0

    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: (cmds.append(cmd), P())[1])
    meeting.wezterm_launch("/x", "Work on y")
    assert cmds[0][-1] == "Work on y" and "--cwd" in cmds[0]


def test_manager_notes_never_repeat(tmp_path):
    m = managers.Manager(project="g", notes=["alias: fretcoach", "alias: fretcoach", "b"])
    assert managers.render(m).count("alias: fretcoach") == 1


# ---- 5. walk restart and park it
@pytest.mark.parametrize("line", ["hold on i messed up p0, restart from the top", "start over",
                                  "restart"])
def test_walk_restart_words_restart_without_a_model(tmp_path, line):
    from test_kai_fixes import _walk_brain
    from test_meeting import Chain as MChain

    root = _walk_brain(tmp_path)
    c = MChain()
    meeting.kai_route(root, "go through my projects", c, T2)
    meeting.kai_route(root, "skip", c, T2)
    meeting.kai_route(root, "skip", c, T2)
    assert meeting.walk_load(root)["pos"] == 2
    res = meeting.kai_route(root, line, c, T2)
    assert meeting.walk_load(root)["pos"] == 0 and "(1 of 4)" in res["note"]
    assert c.calls == []


def test_park_it_hits_the_current_walk_project(tmp_path):
    from test_kai_fixes import _walk_brain
    from test_meeting import Chain as MChain

    root = _walk_brain(tmp_path)
    c = MChain()
    meeting.kai_route(root, "go through my projects", c, T2)
    meeting.kai_route(root, "skip", c, T2)
    meeting.kai_route(root, "skip", c, T2)
    meeting.kai_route(root, "restart from the top", c, T2)
    res = meeting.kai_route(root, "park it", c, T2)
    first = meeting.walk_load(root)["queue"][0][0]
    assert res["actions"][0]["project"] == first or f"{first}" in res["note"]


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


def test_correction_replaces_last_decision(brain):
    chain = Chain(_reply({"kind": "decision", "project": "deck", "text": "sell it one time"}))
    r = record.handle_turn(brain, "deck, i want to sell it one time", chain, TODAY, "room")
    assert r["applied"] and "sell it one time" in (brain / "projects" / "deck.md").read_text()
    chain.reply = _reply({"kind": "decision", "project": "deck", "text": "monthly sub, 10 dollars"})
    r = record.handle_turn(brain, "wait no not sell one time, monthly sub like 10 bucks", chain, TODAY, "room")
    note = (brain / "projects" / "deck.md").read_text()
    assert r["applied"] and r["note"].startswith("Replaced the last decision for deck.")
    assert "monthly sub, 10 dollars" in note and "sell it one time" not in note
    rows = record.read_ledger(brain)
    assert [x["undone"] for x in rows] == [True, False]
    assert "Last saved" not in note and note.count("## Decisions") == 1
    assert "Which one do you green-light" not in r["note"]


def test_correction_without_project_uses_last_entry(brain):
    chain = Chain(_reply({"kind": "decision", "project": "deck", "text": "sell it"}))
    record.handle_turn(brain, "deck, i want to sell it", chain, TODAY, "room")
    chain.reply = _reply({"kind": "decision", "project": None, "text": "monthly sub"})
    r = record.handle_turn(brain, "wait no, monthly sub", chain, TODAY, "room")
    assert r["applied"] and "monthly sub" in (brain / "projects" / "deck.md").read_text()
    assert "Last saved" not in (brain / "projects" / "deck.md").read_text()
    assert "deck for deck" not in r["note"]
    assert "He corrects his last saved entry" in chain.last_user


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


@pytest.mark.parametrize("line", ["scope it", "yt automator, scope it",
                                  "what would it take to turn yt automator into a 10 dollar monthly sub for ai channel ppl?"])
def test_scope_gives_steps_and_one_doubt_and_writes_nothing(tmp_path, line):
    root = _yt(tmp_path)
    before = (root / "projects" / "yt-automator-2-0.md").read_text()
    chain = ScopeChain()
    res = meeting.scope_route(root, line, "yt-automator-2-0", chain, T2)
    n = res["note"]
    assert "1. [S] List who runs AI channels." in n and "4. [L]" in n and "One doubt: Who is the first buyer?" in n
    assert "Nothing is saved yet" in n and len(chain.calls) == 1
    assert "sell it to people who run AI channels" in chain.calls[0][1]  # direction in the context
    assert (root / "projects" / "yt-automator-2-0.md").read_text() == before
    assert record.read_ledger(root) == []


def test_scope_yes_saves_no_drops(tmp_path, monkeypatch):
    root = _yt(tmp_path)
    monkeypatch.setenv("KAI_LEDGER_DIR", str(tmp_path / "ledger"))
    meeting.scope_route(root, "scope it", "yt-automator-2-0", ScopeChain(), T2)
    r = record.handle_turn(root, "yes", ScopeChain(), T2, "room")
    note = (root / "projects" / "yt-automator-2-0.md").read_text()
    assert r["applied"] and "## Scope" in note and "[S] List who runs AI channels" in note
    meeting.scope_route(root, "scope it", "yt-automator-2-0", ScopeChain(), T2)
    assert record.handle_turn(root, "no", ScopeChain(), T2, "room")["note"] == "Okay, not saved."


def test_scope_needs_three_steps_and_a_target(tmp_path):
    root = _yt(tmp_path)
    bad = meeting.scope_route(root, "scope it", "yt-automator-2-0",
                              ScopeChain(json.dumps({"steps": [{"size": "S", "step": "a"}]})), T2)
    assert bad["note"] == meeting.NO_ANSWER_LINE
    none = meeting.scope_route(root, "scope it", "", ScopeChain(), T2)
    assert "Which project or idea" in none["note"]


def test_scope_an_idea_from_ideas_file(tmp_path, monkeypatch):
    root = _yt(tmp_path)
    monkeypatch.setenv("KAI_IDEAS_FILE", str(tmp_path / "ideas.md"))
    (tmp_path / "ideas.md").write_text("- 2026-11-11 [S] a gym log roast bot for legs day\n")
    chain = ScopeChain()
    res = meeting.scope_route(root, "scope that idea", "", chain, T2)
    assert "Scope for that idea" in res["note"] and "gym log roast bot" in chain.calls[0][1]
    assert "ideas.md" in res["note"]


# ---- 8. work questions
@pytest.mark.parametrize("line", ["whats left on een videosearch? the scanner part",
                                  "status of videosearch", "what is the eagle eye thing"])
def test_een_questions_get_the_fixed_line_and_no_model(tmp_path, line):
    from test_meeting import Chain as MChain, _brain

    root = _brain(tmp_path, ["videosearch", "guitar-app"])
    (root / "projects" / "videosearch.md").write_text("# EEN videosearch\n**Status:** work\nsecret scanner part\n")
    chain = MChain()
    res = meeting.kai_route(root, line, chain, T2)
    assert res["note"] == "That's work, out of scope here." and chain.calls == []


# ---- 9. status answers do not contradict
def test_status_of_named_project_skips_the_router_note(tmp_path):
    from test_meeting import Chain as MChain, _brain

    root = _brain(tmp_path, ["vyoma", "guitar-app"])
    chain = MChain(picks=["vyoma"], answer="39 tests green.", route_text=json.dumps(
        {"picked": ["vyoma"], "note": "The notes have no status for it."}))
    res = meeting.kai_route(root, "whats the status on vyoma", chain, T2)
    assert res["picked"] == ["vyoma"] and "no status" not in res["note"]
    assert not any(c[1] == meeting._ROUTE_SYSTEM for c in chain.calls)  # one context, no router call


def test_router_note_not_used_when_managers_answer_a_status_ask(tmp_path):
    from test_meeting import Chain as MChain, _brain

    root = _brain(tmp_path, ["vyoma", "guitar-app"])
    chain = MChain(answer="Fine.", route_text=json.dumps(
        {"picked": ["vyoma"], "note": "I see no current status in the notes."}))
    res = meeting.kai_route(root, "whats blocked across the board", chain, T2)
    assert "no current status" not in res["note"]


# ---- ledger and room together (cli path)
def test_scope_after_correction_uses_the_ledger_project(tmp_path):
    root = _yt(tmp_path)
    chain = ScopeChain()
    res = meeting.kai_route(root, "and i said SCOPE it, like what would it take", chain, T2,
                            focus_hint="yt-automator-2-0")
    assert "Scope for yt-automator-2-0" in res["note"]


# ---- cli: ledger and room on one line
def test_cli_opinion_line_gets_answer_and_save_ask(room, capsys, monkeypatch):
    from test_cli_managers import _run

    root, chain = room
    monkeypatch.setenv("KAI_LEDGER_DIR", str(root / "led"))
    monkeypatch.setenv("KAI_ROOM_LOG_DIR", str(root / "rl"))
    orig = chain.complete

    def complete(tier, system, messages):
        if system.startswith("You read one statement"):
            return json.dumps({"updates": [{"kind": "fact", "project": "alpha", "text": "alpha is admin"}]})
        return orig(tier, system, messages)

    chain.complete = complete
    before = (root / "projects" / "alpha.md").read_text()
    code, data = _run(capsys, "kai", "nah alpha is like admin stuff. smth fun")
    assert code == 0 and data["note"].endswith("Save that for alpha? yes/no")
    assert "Green-light" in data["note"] or data["picked"]  # the room still answered
    assert (root / "projects" / "alpha.md").read_text() == before
    code, data = _run(capsys, "kai", "yes")
    assert "Updated: alpha note" in data["note"] and "alpha is admin" in (root / "projects" / "alpha.md").read_text()


def test_cli_ledger_turn_sets_focus_for_next_turn(room, capsys, monkeypatch):
    from test_cli_managers import _run

    root, chain = room
    monkeypatch.setenv("KAI_LEDGER_DIR", str(root / "led"))
    monkeypatch.setenv("KAI_ROOM_LOG_DIR", str(root / "rl"))
    orig = chain.complete
    seen = []

    def complete(tier, system, messages):
        if system.startswith("You read one statement"):
            seen.append(messages[0].content)
            if "He says: alpha is done" in messages[0].content:
                return json.dumps({"updates": [{"kind": "state", "project": "alpha", "status": "done"}]})
            return json.dumps({"updates": [{"kind": "state", "project": None, "status": "active"}]})
        return orig(tier, system, messages)

    chain.complete = complete
    _run(capsys, "kai", "alpha is done")
    code, data = _run(capsys, "kai", "actually reopen it")
    assert "alpha is active" in data["note"]
    assert "Focus project (it, that, this mean it): alpha" in seen[-1]


def test_decision_with_scope_word_continues_to_the_room(brain):
    (brain / "projects" / "yt-automator-2-0.md").write_text("# yt\n")
    managers.save_manager(brain, managers.Manager(project="yt-automator-2-0"))
    chain = Chain(_reply({"kind": "decision", "project": "yt automator", "text": "sell to AI-channel owners"}))
    (brain / "kai" / "aliases.json").write_text('{"yt automator": "yt-automator-2-0"}')
    r = record.handle_turn(brain, "yt automator, i want to sell it to people with ai channels, scope it",
                           chain, TODAY, "room")
    assert r["applied"] and r["continue"] and r["project"] == "yt-automator-2-0"
    assert "sell to AI-channel owners" in (brain / "projects" / "yt-automator-2-0.md").read_text()


def test_router_sees_dated_headings_as_next_deadline(tmp_path):
    from test_meeting import Chain as MChain

    root = _radar_brain(tmp_path)
    chain = MChain(picks=["masters-27"], answer="Do it.")
    meeting.kai_route(root, "hmm what should i do tonight", chain, T2)
    route_user = next(str(c[2][0].content) for c in chain.calls if c[1] == meeting._ROUTE_SYSTEM)
    assert "masters-27" in route_user and "next: 2026-11-13 TOEFL prep" in route_user


def test_scope_steps_are_cut_at_a_word_edge():
    out = meeting._clip_words("word " * 60, 190)
    assert out.endswith("word...") and len(out) < 200


def test_waiting_text_is_the_waiting_sentence_and_dropped_items_return(tmp_path):
    from agentic_os import radar
    from test_meeting import Chain as MChain

    root = _radar_brain(tmp_path)
    (root / "projects" / "worlds-game.md").write_text(
        "# worlds-game\nUpdate: big long summary of other things. Next 3: 1) User hand-test r17. 2) more.\n")
    w = {x["project"]: x["text"] for x in radar.waiting_items(root, T2)}
    assert w["worlds-game"] == "Next 3: 1) User hand-test r17."
    chain = MChain(answer="Only masters waits.")
    note = meeting.kai_route(root, "which projects are waiting for me to test", chain, T2)["note"]
    assert "worlds-game: Next 3: 1) User hand-test r17." in note  # the model dropped it, code adds it
