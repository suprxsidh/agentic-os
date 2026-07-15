import pytest

from agentic_os.projects_reader import complete_next_action, read_next_actions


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
