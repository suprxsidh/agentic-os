"""Kai room fixes from self-test 1 (branch kai-fixes-1)."""
import json
import subprocess
from datetime import date

import pytest

from agentic_os import managers, meeting
from test_meeting import Chain, T, _brain, logdir  # noqa: F401


def _note(root, name, body):
    (root / "projects").mkdir(parents=True, exist_ok=True)
    (root / "projects" / f"{name}.md").write_text(body)
    managers.save_manager(root, managers.Manager(name, last_contact=T))


# ---- 1. privacy: only EEN is work (header, Path or name)
@pytest.mark.parametrize("header", [
    "# X\n**Status:** active, EEN side task\n",
    "# X\n**Path:** ~/Eagle Eye Networks/x\n",
    "# Eagle Eye thing\n",
])
def test_een_marker_in_header_is_work(tmp_path, header):
    _note(tmp_path, "proj-w", header + "\n## State\nfine\n")
    assert managers.is_een(tmp_path, "proj-w")


@pytest.mark.parametrize("name,header", [
    ("yt-automator-2-0", "# YT\n**Path:** ~/YT Automator 2.0\n**Status:** active, work project\n"),
    ("blue-ocean", "# Blue Ocean\n**Path:** ~/Intern Projects/Blue Ocean\n"),
    ("emergein-ainvcf-app", "# emergein\n**Status:** intern task\n"),
    ("vyoma", "# Vyoma\n**Path:** /Users/x/Vyoma\n"),
])
def test_freelance_is_not_work(tmp_path, name, header):
    _note(tmp_path, name, header)
    assert not managers.is_een(tmp_path, name)


def test_work_names_and_freelance_label(tmp_path):
    _note(tmp_path, "videosearch", "# v\n")
    assert managers.is_een(tmp_path, "videosearch")
    assert managers.freelance_state("vyoma") == "active"
    assert managers.freelance_state("blue-ocean") == "done"
    assert managers.freelance_state("kai") == ""


def test_personal_note_with_long_update_line_is_not_work(tmp_path):
    _note(tmp_path, "agentic-os", "# Agentic OS\n**Path:** ~/agentic-os\n"
          "**Update 2026-08-19:** the EEN watchdog idea\n**Status:** active\n")
    assert not managers.is_een(tmp_path, "agentic-os")


def test_een_line_never_reaches_router(tmp_path):
    root = _brain(tmp_path, ["guitar-app"])
    _note(root, "eagle-eye-networks",
          "# EEN\n**Path:** ~/Eagle Eye Networks/videosearch\n**Status:** active\n")
    chain = Chain(picks=["guitar-app"])
    meeting.kai_route(root, "what should i work on", chain, T)
    for c in chain.calls:
        assert "eagle" not in c[2][0].content.lower()


# ---- helpers
def _seed_turn(root, project, user="status?"):
    from agentic_os.meeting import _write_turn
    from datetime import datetime
    _write_turn({"t": datetime.now().isoformat(timespec="seconds"), "project": [project],
                 "user": user, "reply": json.dumps({"picked": [project], "answers": {project: "ok"}, "note": ""})})


def _brain2(tmp_path, names):
    root = _brain(tmp_path, names)
    for n, path in names.items() if isinstance(names, dict) else []:
        pass
    return root


# ---- 2. corrections, fuzzy names, aliases
def test_correction_picks_named_project_not_focus(tmp_path):
    root = _brain(tmp_path, ["binge-butler", "guitar-app"])
    _seed_turn(root, "binge-butler")
    chain = Chain()
    res = meeting.kai_route(root, "no not binge. GUITAR. fretcoach", chain, T)
    assert res["picked"] == ["guitar-app"]
    assert not any(c[1] == meeting._ROUTE_SYSTEM for c in chain.calls)


def test_alias_file_maps_nickname(tmp_path):
    root = _brain(tmp_path, ["binge-butler", "guitar-app"])
    (root / "kai").mkdir(exist_ok=True)
    (root / "kai" / "aliases.json").write_text(json.dumps(
        {"laziness": "binge-butler", "fretcoach": "guitar-app", "_folders": ["x"]}))
    assert managers.aliases(root) == {"laziness": "binge-butler", "fretcoach": "guitar-app"}
    named, rej = meeting.find_named(root, ["binge-butler", "guitar-app"], "how is fretcoach doing")
    assert named == ["guitar-app"] and rej == []


def test_fuzzy_first_word_and_not_rejects(tmp_path):
    live = ["guitar-app", "binge-butler"]
    named, rej = meeting.find_named(tmp_path, live, "no not binge. GUITAR")
    assert named == ["guitar-app"] and rej == ["binge-butler"]


def test_rejected_focus_is_not_used(tmp_path):
    root = _brain(tmp_path, ["opencode-projects", "guitar-app"])
    _seed_turn(root, "opencode-projects")
    chain = Chain(picks=["guitar-app"])
    res = meeting.kai_route(root, "nah not opencode projects thats the folder. why that one", chain, T)
    router = [c for c in chain.calls if c[1] == meeting._ROUTE_SYSTEM]
    assert router and "NOT the one: opencode-projects" in router[0][2][0].content
    assert "opencode-projects" not in res["picked"]


def test_unblock_it_uses_focus_project(tmp_path):
    root = _brain(tmp_path, ["guitar-app", "gesturejam", "agentic-os"], band="blocked")
    _seed_turn(root, "guitar-app")
    chain = Chain(route_text=None, answer=json.dumps(
        {"actions": [{"project": "guitar-app", "word": "active"}], "say": ""}))
    res = meeting.kai_route(root, "then unblock it", chain, T)
    user = [c for c in chain.calls][0][2][0].content
    assert "gesturejam" not in user and "guitar-app" in user
    assert res["actions"] and res["actions"][0]["project"] == "guitar-app"


# ---- 3. no bluffing
def test_prompts_have_proof_rule_and_hint(tmp_path):
    for sysmsg in (meeting._CHAT_SYSTEM, meeting._MANY_SYSTEM, meeting._ABOUT_SYSTEM):
        assert "Unit tests" in sysmsg or "unit tests" in sysmsg
        assert "do not know" in sysmsg
    root = _brain(tmp_path, ["guitar-app"])
    chain = Chain(picks=["guitar-app"])
    meeting.kai_route(root, "guitar-app. did i test practice mode", chain, T)
    many = [c for c in chain.calls if c[1] == meeting._MANY_SYSTEM][0]
    assert "not a live test" in many[2][0].content


# ---- 4. voice
@pytest.mark.parametrize("raw,fixed", [
    ("Good work finishing the gym, Kai.", "Good work finishing the gym, Suprasidh."),
    ("Kai, when you test it, check the mic.", "Suprasidh, when you test it, check the mic."),
    ("You're right, Kai: nothing blocks it.", "You're right, Suprasidh: nothing blocks it."),
])
def test_scrub_never_calls_him_kai(raw, fixed):
    assert meeting.scrub(raw) == fixed


def test_prompts_name_him_suprasidh():
    assert "never call him Kai" in meeting._ROUTE_SYSTEM
    assert "never call him Kai" in meeting._CHAT_SYSTEM or "never\"" in meeting._CHAT_SYSTEM \
        or "never call him Kai" in meeting._VOICE_RULES.replace("\n", " ")


def test_green_light_line_once_per_ten_turns(tmp_path):
    root = _brain(tmp_path, ["guitar-app"])
    assert meeting._green_line(root) == meeting.GREEN_LINE
    from agentic_os.meeting import _write_turn
    from datetime import datetime
    _write_turn({"t": datetime.now().isoformat(), "user": "x", "reply": meeting.GREEN_LINE})
    assert meeting._green_line(root) == ""
    for _ in range(9):
        _write_turn({"t": datetime.now().isoformat(), "user": "y", "reply": "other"})
    assert meeting._green_line(root) == meeting.GREEN_LINE


# ---- 5. ideas
def test_remember_ideas_saves_with_size_and_project(tmp_path, monkeypatch):
    f = tmp_path / "ideas.md"
    monkeypatch.setenv("KAI_IDEAS_FILE", str(f))
    root = _brain(tmp_path / "b", ["anilist-continue"])
    line = ("2 ideas while im here: a lil widget that shows how many eps i watched this week "
            "from anilist, and something that reads my gym log and roasts me if i skip legs. "
            "remember both for later")
    res = meeting.kai_route(root, line, Chain(), T)
    rows = f.read_text().splitlines()
    assert len(rows) == 2 and "Saved 2 ideas" in res["note"]
    assert "2026-11-05 [" in rows[0] and "(anilist-continue)" in rows[0]
    assert "(" not in rows[1].split("]", 1)[1][:3] and "gym log" in rows[1]
    assert "remember" not in rows[1]


def test_ideas_read_back_and_did_you_save(tmp_path, monkeypatch):
    monkeypatch.setenv("KAI_IDEAS_FILE", str(tmp_path / "ideas.md"))
    root = _brain(tmp_path / "b", ["guitar-app"])
    chain = Chain()
    assert "No ideas" in meeting.kai_route(root, "what ideas do I have", chain, T)["note"]
    meeting.kai_route(root, "note this for later: a gym roast bot that reads my log", chain, T)
    res = meeting.kai_route(root, "what ideas do I have", chain, T)
    assert "gym roast bot" in res["note"] and "1 idea" in res["note"]
    res = meeting.kai_route(root, "kai did u save the idea or not", chain, T)
    assert "gym roast bot" in res["note"]
    assert chain.calls == []  # never a model call


# ---- 6. open
def test_open_it_uses_focus_path_and_stub_launcher(tmp_path, monkeypatch):
    folder = tmp_path / "gt"
    folder.mkdir()
    root = _brain(tmp_path / "b", ["guitar-app"])
    (root / "projects" / "guitar-app.md").write_text(f"# g\n**Path:** {folder}\n")
    _seed_turn(root, "guitar-app")
    seen = []
    monkeypatch.setattr(meeting, "LAUNCHER", lambda p, prompt="": (seen.append(p), (True, ""))[1])
    res = meeting.kai_route(root, "k open it", Chain(), T)
    assert seen == [str(folder)] and res["opened"] and "Opened guitar-app" in res["note"]
    assert res["path"] == str(folder)


def test_open_failure_never_claims_success(tmp_path, monkeypatch):
    folder = tmp_path / "gt"
    folder.mkdir()
    root = _brain(tmp_path / "b", ["guitar-app"])
    (root / "projects" / "guitar-app.md").write_text(f"# g\n**Path:** {folder}\n")
    monkeypatch.setattr(meeting, "LAUNCHER", lambda p, prompt="": (False, "wezterm exited with code 1"))
    res = meeting.kai_route(root, "open guitar-app", Chain(), T)
    assert res["opened"] is False and "Opened" not in res["note"] and "claude" in res["note"]


def test_where_is_it_answers_path(tmp_path):
    root = _brain(tmp_path, ["guitar-app"])
    (root / "projects" / "guitar-app.md").write_text("# g\n**Path:** ~/coding-projects/guitar-app\n")
    _seed_turn(root, "guitar-app")
    res = meeting.kai_route(root, "where is it like the folder", Chain(), T)
    assert "coding-projects/guitar-app" in res["note"]


def test_wezterm_launch_exit_codes(monkeypatch):
    class P:
        def __init__(self, rc): self.rc = rc
        def wait(self, timeout=None): return self.rc
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: P(1))
    assert meeting.wezterm_launch("/x")[0] is False
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: P(0))
    assert meeting.wezterm_launch("/x") == (True, "")


# ---- 7. just do it
def test_just_do_it_proposes_then_one_yes_starts(tmp_path, monkeypatch):
    from agentic_os import builds
    root = _brain(tmp_path, ["binge-butler"])
    started = []

    class J:
        model, cap_usd = "sonnet", 5.0
    monkeypatch.setattr(builds, "start_job", lambda *a, **k: (started.append(a), J())[1])
    chain = Chain()
    res = meeting.kai_route(root, "binge butler has an uncommitted netflix fix right? just commit it for me",
                            chain, T)
    assert not started and "Say yes" in res["note"] and "about $1 on sonnet" in res["note"]
    assert "binge-butler" in res["note"] and res["choices"] == ["Yes", "No"]
    res = meeting.kai_route(root, "yes", chain, T)
    assert len(started) == 1 and started[0][1] == "binge-butler" and "Build started" in res["note"]
    assert chain.calls == []


def test_no_silent_start_and_pending_drops(tmp_path, monkeypatch):
    from agentic_os import builds
    root = _brain(tmp_path, ["binge-butler"])
    started = []
    monkeypatch.setattr(builds, "start_job", lambda *a, **k: started.append(a))
    meeting.kai_route(root, "binge-butler: just commit it", Chain(), T)
    meeting.kai_route(root, "what is it", Chain(), T)   # other text drops the proposal
    meeting.kai_route(root, "yes", Chain(), T)
    assert not started


def test_do_it_without_a_brief_asks_instead_of_cant(tmp_path):
    root = _brain(tmp_path, ["ariana-world"])
    _seed_turn(root, "ariana-world")
    res = meeting.kai_route(root, "the bday already happened lol. can u just do it urself, whatevers left",
                            Chain(), T)
    assert "what should I build" in res["note"] and "can't" not in res["note"].lower()


# ---- 8. walk
def _walk_brain(tmp_path, n=4):
    root = _brain(tmp_path, [f"p{i}" for i in range(n)], band="stale")
    return root


def test_restart_keeps_marked_count_and_how_many_left(tmp_path):
    root = _walk_brain(tmp_path)
    c = Chain()
    meeting.kai_route(root, "go through my projects", c, T)
    meeting.kai_route(root, "active", c, T)
    res = meeting.kai_route(root, "restart, go through my projects from the top", c, T)
    assert meeting.walk_load(root)["marked"] == 1
    res = meeting.kai_route(root, "this is too many. how many left", c, T)
    assert "more after this one" in res["note"] and "marked 1" in res["note"]
    assert meeting.walk_load(root) is not None and c.calls == []
    res = meeting.kai_route(root, "stop", c, T)
    assert "marked 1 project" in res["note"]


# ---- 9. picks
def test_pick_skips_passed_dates_and_folder_notes(tmp_path):
    root = _brain(tmp_path, ["ariana-world", "opencode-projects", "guitar-app"])
    (root / "projects" / "ariana-world.md").write_text(
        "# a\nBirthday is 2026-11-04. Working version due 2026-11-02.\n")
    chain = Chain(picks=["ariana-world", "opencode-projects", "guitar-app"])
    res = meeting.kai_route(root, "im dead tired. just tell me what to do tonight. ONE thing", chain, T)
    router = [c for c in chain.calls if c[1] == meeting._ROUTE_SYSTEM][0][2][0].content
    assert "ariana-world" not in router and "opencode-projects" not in router
    assert res["picked"] == ["guitar-app"]
    assert "ariana-world date passed: close it?" in res["note"]


def test_future_date_is_still_pickable(tmp_path):
    root = _brain(tmp_path, ["ariana-world"])
    (root / "projects" / "ariana-world.md").write_text("# a\nBirthday is 2026-12-04.\n")
    assert meeting.date_passed(root, "ariana-world", T) == ""
