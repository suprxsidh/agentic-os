"""Kai room fixes from self-test 1 (branch kai-fixes-1)."""
import json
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
