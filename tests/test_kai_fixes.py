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


# ---- 1. privacy: work markers in the note header or Path
@pytest.mark.parametrize("header", [
    "# YT\n\n**Path:** ~/YT Automator 2.0\n**Status:** active - work project (PDFs)\n",
    "# X\n**Status:** active, work repo\n",
    "# X\n**Status:** EEN side task\n",
    "# X\n**Path:** ~/Eagle Eye Networks/x\n",
    "# X\n**Path:** ~/Intern Projects/y\n",
    "# X\n**Status:** emergein clone\n",
])
def test_work_marker_in_header_is_work(tmp_path, header):
    _note(tmp_path, "proj-w", header + "\n## State\nfine\n")
    assert managers.is_een(tmp_path, "proj-w")


def test_personal_note_with_long_update_line_is_not_work(tmp_path):
    _note(tmp_path, "agentic-os", "# Agentic OS\n**Path:** ~/agentic-os\n"
          "**Update 2026-08-19:** the EEN watchdog idea\n**Status:** active\n")
    assert not managers.is_een(tmp_path, "agentic-os")


def test_real_yt_automator_line_never_reaches_router(tmp_path):
    root = _brain(tmp_path, ["guitar-app"])
    _note(root, "yt-automator-2-0",
          "# YT Automator 2.0\n\n**Path:** ~/YT Automator 2.0\n"
          "**Status:** active — work project (manager deliverables)\n")
    chain = Chain(picks=["guitar-app"])
    meeting.kai_route(root, "what should i work on", chain, T)
    for c in chain.calls:
        assert "yt-automator" not in c[2][0].content.lower()
