from datetime import date

from agentic_os import managers


def test_roundtrip(tmp_path):
    m = managers.Manager(project="kai", band="stale", last_contact=date(2026, 10, 1),
                         last_reminded=date(2026, 10, 20), pending=["ask one"], notes=["note a"])
    managers.save_manager(tmp_path, m)
    text = (tmp_path / "kai" / "managers" / "kai.md").read_text()
    assert "band: stale" in text and "- ask one" in text
    assert managers.load_manager(tmp_path, "kai", date(2026, 11, 5)) == m


def test_missing_file_gives_default_active(tmp_path):
    m = managers.load_manager(tmp_path, "new", date(2026, 11, 5))
    assert m.band == "active" and m.last_contact == date(2026, 11, 5)


def test_corrupt_file_resets_and_keeps_backup(tmp_path):
    d = tmp_path / "kai" / "managers"
    d.mkdir(parents=True)
    (d / "x.md").write_text("\x00garbage band: nonsense\n")
    m = managers.load_manager(tmp_path, "x", date(2026, 11, 5))
    assert m.band == "active"
    assert (d / "x.md.corrupt").exists()
    assert "band: active" in (d / "x.md").read_text()


def test_tolerant_parse_ignores_unknown_and_bad_dates(tmp_path):
    d = tmp_path / "kai" / "managers"
    d.mkdir(parents=True)
    (d / "y.md").write_text("# Manager: y\nband: blocked\nlast_contact: notadate\nfoo: bar\n")
    m = managers.load_manager(tmp_path, "y", date(2026, 11, 5))
    assert m.band == "blocked" and m.last_contact == date(2026, 11, 5)


def test_non_utf8_does_not_crash(tmp_path):
    d = tmp_path / "kai" / "managers"
    d.mkdir(parents=True)
    (d / "z.md").write_bytes(b"\xff\xfe\x00bad")
    assert managers.load_manager(tmp_path, "z", date(2026, 11, 5)).band == "active"


def test_path_traversal_rejected(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        managers.load_manager(tmp_path, "../evil", date(2026, 11, 5))
