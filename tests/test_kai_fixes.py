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


# ---- 3. no bluffing


# ---- 4. voice
@pytest.mark.parametrize("raw,fixed", [
    ("Good work finishing the gym, Kai.", "Good work finishing the gym, Suprasidh."),
    ("Kai, when you test it, check the mic.", "Suprasidh, when you test it, check the mic."),
    ("You're right, Kai: nothing blocks it.", "You're right, Suprasidh: nothing blocks it."),
])
def test_scrub_never_calls_him_kai(raw, fixed):
    assert meeting.scrub(raw) == fixed


# ---- 5. ideas


# ---- 6. open


# ---- 7. just do it


def test_no_silent_start_and_pending_drops(tmp_path, monkeypatch):
    from agentic_os import builds
    root = _brain(tmp_path, ["binge-butler"])
    started = []
    monkeypatch.setattr(builds, "start_job", lambda *a, **k: started.append(a))
    meeting.kai_route(root, "binge-butler: just commit it", Chain(), T)
    meeting.kai_route(root, "what is it", Chain(), T)   # other text drops the proposal
    meeting.kai_route(root, "yes", Chain(), T)
    assert not started


# ---- 8. walk
def _walk_brain(tmp_path, n=4):
    root = _brain(tmp_path, [f"p{i}" for i in range(n)], band="stale")
    return root


# ---- 9. picks


def test_future_date_is_still_pickable(tmp_path):
    root = _brain(tmp_path, ["ariana-world"])
    (root / "projects" / "ariana-world.md").write_text("# a\nBirthday is 2026-12-04.\n")
    assert meeting.date_passed(root, "ariana-world", T) == ""
