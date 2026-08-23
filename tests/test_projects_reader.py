from datetime import date

import pytest

from agentic_os.projects_reader import (
    append_project_note,
    complete_next_action,
    log_project,
    project_summary,
    read_next_actions,
    read_project_path,
)


def _write(tmp_path, name, body):
    projects = tmp_path / "projects"
    projects.mkdir(exist_ok=True)
    (projects / f"{name}.md").write_text(body)


def test_extracts_numbered_items_under_heading(tmp_path):
    _write(
        tmp_path,
        "agentic-os",
        "# Agentic OS\n\n## Current state\nsome text\n\n"
        "## Next 3 actions\n1. Merge the PR\n2. Start Phase 4\n3. Write docs\n",
    )
    assert read_next_actions(tmp_path) == [
        ("agentic-os", "Agentic OS", ["Merge the PR", "Start Phase 4", "Write docs"])
    ]


def test_skips_placeholder_and_empty_items(tmp_path):
    _write(
        tmp_path,
        "boardom",
        "## Next 3 actions\n1. (update from latest session)\n2.\n3.\n",
    )
    assert read_next_actions(tmp_path) == []


def test_stops_at_next_heading(tmp_path):
    _write(
        tmp_path,
        "kai-2",
        "## Next 3 actions\n1. Absorb Spotify\n\n## Standing constraints\n1. Not a next action\n",
    )
    assert read_next_actions(tmp_path) == [("kai-2", "kai-2", ["Absorb Spotify"])]


def test_multiple_projects_sorted_by_filename(tmp_path):
    _write(tmp_path, "zzz-project", "## Next 3 actions\n1. Z action\n")
    _write(tmp_path, "aaa-project", "## Next 3 actions\n1. A action\n")
    assert read_next_actions(tmp_path) == [
        ("aaa-project", "aaa-project", ["A action"]),
        ("zzz-project", "zzz-project", ["Z action"]),
    ]


def test_no_projects_dir_returns_empty(tmp_path):
    assert read_next_actions(tmp_path) == []


def test_project_with_no_next_actions_section_omitted(tmp_path):
    _write(tmp_path, "no-section", "# Title\n\nJust prose, no heading.\n")
    assert read_next_actions(tmp_path) == []


def test_complete_removes_and_renumbers_middle_item(tmp_path):
    _write(
        tmp_path,
        "agentic-os",
        "# Agentic OS\n\n## Next 3 actions\n1. First\n2. Second\n3. Third\n",
    )
    removed = complete_next_action(tmp_path, "agentic-os", 2)
    assert removed == "Second"
    assert read_next_actions(tmp_path) == [("agentic-os", "Agentic OS", ["First", "Third"])]


def test_complete_last_item_writes_placeholder(tmp_path):
    _write(tmp_path, "solo", "## Next 3 actions\n1. Only thing\n")
    removed = complete_next_action(tmp_path, "solo", 1)
    assert removed == "Only thing"
    assert read_next_actions(tmp_path) == []
    text = (tmp_path / "projects" / "solo.md").read_text()
    assert "1. (update from latest session)" in text


def test_complete_unknown_project_raises_value_error(tmp_path):
    with pytest.raises(ValueError, match="no project file"):
        complete_next_action(tmp_path, "does-not-exist", 1)


def test_complete_index_out_of_range_raises_value_error(tmp_path):
    _write(tmp_path, "agentic-os", "## Next 3 actions\n1. Only one\n")
    with pytest.raises(ValueError, match="out of range"):
        complete_next_action(tmp_path, "agentic-os", 2)
    with pytest.raises(ValueError, match="out of range"):
        complete_next_action(tmp_path, "agentic-os", 0)


def test_complete_no_section_raises_value_error(tmp_path):
    _write(tmp_path, "no-section", "# Title\n\nJust prose.\n")
    with pytest.raises(ValueError, match="no '## Next 3 actions' section"):
        complete_next_action(tmp_path, "no-section", 1)


def test_complete_preserves_surrounding_sections(tmp_path):
    _write(
        tmp_path,
        "kai-2",
        "## Next 3 actions\n1. Absorb Spotify\n2. Ship UI\n\n"
        "## Standing constraints\n1. Not a next action\n",
    )
    complete_next_action(tmp_path, "kai-2", 1)
    text = (tmp_path / "projects" / "kai-2.md").read_text()
    assert "## Standing constraints\n1. Not a next action" in text
    assert read_next_actions(tmp_path) == [("kai-2", "kai-2", ["Ship UI"])]


def test_complete_rejects_path_traversal_in_project_name(tmp_path):
    with pytest.raises(ValueError, match="invalid project name"):
        complete_next_action(tmp_path, "../../etc/passwd", 1)
    with pytest.raises(ValueError, match="invalid project name"):
        complete_next_action(tmp_path, "/etc/passwd", 1)


def test_complete_preserves_blank_line_before_next_heading(tmp_path):
    _write(
        tmp_path, "kai-2",
        "## Next 3 actions\n1. Absorb Spotify\n2. Ship UI\n\n## Standing constraints\n1. X\n",
    )
    complete_next_action(tmp_path, "kai-2", 1)
    text = (tmp_path / "projects" / "kai-2.md").read_text()
    assert text == "## Next 3 actions\n1. Ship UI\n\n## Standing constraints\n1. X\n"


def test_reader_returns_h1_title_with_emoji(tmp_path):
    _write(
        tmp_path,
        "agentic-os",
        "# 🚀 Agentic OS\n\n## Next 3 actions\n1. Merge the PR\n",
    )
    assert read_next_actions(tmp_path) == [
        ("agentic-os", "🚀 Agentic OS", ["Merge the PR"])
    ]


def test_reader_title_falls_back_to_stem_without_h1(tmp_path):
    _write(tmp_path, "deck", "## Next 3 actions\n1. Ship it\n")
    assert read_next_actions(tmp_path) == [("deck", "deck", ["Ship it"])]


# --- read_project_path -------------------------------------------------


def test_read_project_path_extracts_value(tmp_path):
    _write(tmp_path, "agentic-os", "# ⚙️ Agentic OS\n\n**Path:** ~/agentic-os\n\nbody\n")
    assert read_project_path(tmp_path, "agentic-os") == "~/agentic-os"


def test_read_project_path_none_when_missing(tmp_path):
    _write(tmp_path, "deck", "# Deck\n\nno path line here\n")
    assert read_project_path(tmp_path, "deck") is None


def test_read_project_path_unknown_project_raises(tmp_path):
    (tmp_path / "projects").mkdir()
    with pytest.raises(ValueError):
        read_project_path(tmp_path, "nope")


# --- project_summary -----------------------------------------------------


def test_project_summary_title_and_actions(tmp_path):
    _write(tmp_path, "agentic-os", "# 🚀 Agentic OS\n\n## Next 3 actions\n1. Ship it\n")
    assert project_summary(tmp_path, "agentic-os") == ("🚀 Agentic OS", ["Ship it"])


def test_project_summary_no_actions_section_returns_empty_list(tmp_path):
    _write(tmp_path, "deck", "# Deck\n\nno actions section\n")
    assert project_summary(tmp_path, "deck") == ("Deck", [])


def test_project_summary_unknown_project_raises(tmp_path):
    (tmp_path / "projects").mkdir()
    with pytest.raises(ValueError):
        project_summary(tmp_path, "nope")


# --- append_project_note --------------------------------------------------


def test_append_project_note_creates_notes_section(tmp_path):
    _write(tmp_path, "vyoma", "# Vyoma\n\n## Next 3 actions\n1. Revive it\n")
    result = append_project_note(tmp_path, "vyoma", "  check domain renewal  ", when=date(2026, 8, 23))
    assert result == "check domain renewal"
    text = (tmp_path / "projects" / "vyoma.md").read_text()
    assert "## Notes" in text
    assert "- check domain renewal (added 2026-08-23)" in text


def test_append_project_note_appends_inside_existing_section(tmp_path):
    _write(
        tmp_path, "vyoma",
        "# Vyoma\n\n## Notes\n- old note (added 2026-08-01)\n\n## Next 3 actions\n1. x\n",
    )
    append_project_note(tmp_path, "vyoma", "new note", when=date(2026, 8, 23))
    text = (tmp_path / "projects" / "vyoma.md").read_text()
    lines = text.splitlines()
    notes_idx = lines.index("## Notes")
    assert lines[notes_idx + 1] == "- old note (added 2026-08-01)"
    assert lines[notes_idx + 2] == "- new note (added 2026-08-23)"
    assert "## Next 3 actions" in text  # later section untouched


def test_append_project_note_rejects_blank_text(tmp_path):
    _write(tmp_path, "vyoma", "# Vyoma\n")
    with pytest.raises(ValueError):
        append_project_note(tmp_path, "vyoma", "   ")


def test_append_project_note_unknown_project_raises(tmp_path):
    (tmp_path / "projects").mkdir()
    with pytest.raises(ValueError):
        append_project_note(tmp_path, "nope", "text")


# --- log_project -----------------------------------------------------------


def test_log_project_inserts_after_path_line(tmp_path):
    _write(
        tmp_path, "agentic-os",
        "# ⚙️ Agentic OS\n\n**Path:** ~/agentic-os\n\n**Update 2026-08-20: old update**\n",
    )
    result = log_project(tmp_path, "agentic-os", "shipped the panel port", when=date(2026, 8, 23))
    assert result == "shipped the panel port"
    text = (tmp_path / "projects" / "agentic-os.md").read_text()
    new_idx = text.index("**Update 2026-08-23: shipped the panel port**")
    old_idx = text.index("**Update 2026-08-20: old update**")
    assert new_idx < old_idx  # newest-first, matching hand-written entries
    path_idx = text.index("**Path:**")
    assert path_idx < new_idx  # Path line stays above every update


def test_log_project_inserts_after_h1_when_no_path_line(tmp_path):
    _write(tmp_path, "deck", "# Deck\n\nsome body text\n")
    log_project(tmp_path, "deck", "first log entry", when=date(2026, 8, 23))
    text = (tmp_path / "projects" / "deck.md").read_text()
    lines = text.splitlines()
    assert lines[0] == "# Deck"
    assert "**Update 2026-08-23: first log entry**" in text
    assert text.index("**Update") < text.index("some body text")


def test_log_project_rejects_blank_text(tmp_path):
    _write(tmp_path, "deck", "# Deck\n")
    with pytest.raises(ValueError):
        log_project(tmp_path, "deck", "  ")


def test_log_project_unknown_project_raises(tmp_path):
    (tmp_path / "projects").mkdir()
    with pytest.raises(ValueError):
        log_project(tmp_path, "nope", "text")
