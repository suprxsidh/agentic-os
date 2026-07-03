from agentic_os.projects_reader import read_next_actions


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
        ("agentic-os", ["Merge the PR", "Start Phase 4", "Write docs"])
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
    assert read_next_actions(tmp_path) == [("kai-2", ["Absorb Spotify"])]


def test_multiple_projects_sorted_by_filename(tmp_path):
    _write(tmp_path, "zzz-project", "## Next 3 actions\n1. Z action\n")
    _write(tmp_path, "aaa-project", "## Next 3 actions\n1. A action\n")
    assert read_next_actions(tmp_path) == [
        ("aaa-project", ["A action"]),
        ("zzz-project", ["Z action"]),
    ]


def test_no_projects_dir_returns_empty(tmp_path):
    assert read_next_actions(tmp_path) == []


def test_project_with_no_next_actions_section_omitted(tmp_path):
    _write(tmp_path, "no-section", "# Title\n\nJust prose, no heading.\n")
    assert read_next_actions(tmp_path) == []
