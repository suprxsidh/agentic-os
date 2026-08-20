from agentic_os.spheres import (
    SPHERES,
    read_sphere_map,
    sphere_for_calendar,
    sphere_for_task_category,
    sphere_for_text,
)


def test_read_sphere_map_missing_file_returns_empty_lists(tmp_path):
    mapping = read_sphere_map(tmp_path)
    assert set(mapping) == set(SPHERES)
    assert all(v == [] for v in mapping.values())


def test_read_sphere_map_parses_lines(tmp_path):
    (tmp_path / "kai").mkdir()
    (tmp_path / "kai" / "spheres.md").write_text(
        "# guess\n"
        "work: (none found — please assign)\n"
        "university: ch22b109@smail.iitm.ac.in\n"
        "personal: Suprasidh, Suprasidh.extra@gmail.com\n"
    )
    mapping = read_sphere_map(tmp_path)
    assert mapping["work"] == []
    assert mapping["university"] == ["ch22b109@smail.iitm.ac.in"]
    assert mapping["personal"] == ["Suprasidh", "Suprasidh.extra@gmail.com"]


def test_read_sphere_map_strips_parenthetical_prose_with_embedded_commas(tmp_path):
    (tmp_path / "kai").mkdir()
    (tmp_path / "kai" / "spheres.md").write_text(
        "work: (none found — please assign a calendar, or tell Kai)\n"
        "personal: Suprasidh (primary), Suprasidh.extra@gmail.com\n"
    )
    mapping = read_sphere_map(tmp_path)
    assert mapping["work"] == []
    assert mapping["personal"] == ["Suprasidh", "Suprasidh.extra@gmail.com"]


def test_read_sphere_map_ignores_unparseable_lines(tmp_path):
    (tmp_path / "kai").mkdir()
    (tmp_path / "kai" / "spheres.md").write_text("just some prose\nnot: a sphere\n")
    mapping = read_sphere_map(tmp_path)
    assert all(v == [] for v in mapping.values())


def test_sphere_for_calendar_uses_explicit_mapping_first(tmp_path):
    mapping = {"work": ["Suprasidh"], "university": [], "personal": []}
    assert sphere_for_calendar(mapping, "Suprasidh") == "work"


def test_sphere_for_calendar_falls_back_to_keyword_heuristic():
    empty = {"work": [], "university": [], "personal": []}
    assert sphere_for_calendar(empty, "Work") == "work"
    assert sphere_for_calendar(empty, "Personal") == "personal"
    assert sphere_for_calendar(empty, "IITM classes") == "university"


def test_sphere_for_text_keyword_matches():
    assert sphere_for_text("een standup prep") == "work"
    assert sphere_for_text("iitm masters coursework") == "university"
    assert sphere_for_text("vyoma blocked on api schema") == "personal"


def test_sphere_for_task_category():
    assert sphere_for_task_category("work") == "work"
    assert sphere_for_task_category("freelance") == "work"
    assert sphere_for_task_category("personal") == "personal"
    assert sphere_for_task_category("unknown") == "personal"
