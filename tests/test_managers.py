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


def _m(band, **kw):
    kw.setdefault("last_contact", date(2026, 10, 1))
    return managers.Manager(project="p", band=band, **kw)


T = date(2026, 11, 5)


def test_due_active_only_after_session():
    assert managers.due_since(_m("active"), T) is None
    assert managers.due_since(_m("active", session_pending=True), T) is not None


def test_due_active_once_per_day():
    m = _m("active", session_pending=True, last_reminded=T)
    assert managers.due_since(m, T) is None


def test_due_stale_every_4_days():
    assert managers.due_since(_m("stale", last_reminded=date(2026, 11, 2)), T) is None
    assert managers.due_since(_m("stale", last_reminded=date(2026, 11, 1)), T) == date(2026, 11, 5)


def test_due_stale_never_reminded_uses_last_contact():
    assert managers.due_since(_m("stale", last_contact=date(2026, 11, 3)), T) is None
    assert managers.due_since(_m("stale", last_contact=date(2026, 10, 1)), T) == date(2026, 10, 5)


def test_due_blocked_monthly():
    assert managers.due_since(_m("blocked", last_reminded=date(2026, 10, 7)), T) is None
    assert managers.due_since(_m("blocked", last_reminded=date(2026, 10, 6)), T) == date(2026, 11, 5)


def test_due_completed_45_days():
    assert managers.due_since(_m("completed", last_reminded=date(2026, 9, 22)), T) is None
    assert managers.due_since(_m("completed", last_reminded=date(2026, 9, 21)), T) == date(2026, 11, 5)


def test_hard_completed_never_due():
    m = _m("hard_completed", last_contact=date(2020, 1, 1), session_pending=True)
    assert managers.due_since(m, T) is None


def test_deferred_not_regular_due():
    assert managers.due_since(_m("stale", deferred=True), T) is None


def test_due_managers_oldest_first():
    a = managers.Manager("a", "stale", last_contact=date(2026, 10, 10))
    b = managers.Manager("b", "stale", last_contact=date(2026, 9, 1))
    c = managers.Manager("c", "stale", last_contact=date(2026, 11, 4))
    assert [m.project for m in managers.due_managers([a, b, c], T)] == ["b", "a"]


# --- task 3: session markers -------------------------------------------------

import json
import subprocess
from pathlib import Path


def _brain(tmp_path, projects):
    (tmp_path / "projects").mkdir(parents=True, exist_ok=True)
    for name, path in projects.items():
        (tmp_path / "projects" / f"{name}.md").write_text(
            f"# {name}\n\n**Path:** {path}\n" if path else f"# {name}\n")
    return tmp_path


def _marker(root, cwd, name="1-1.json"):
    d = managers.markers_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(json.dumps({"cwd": cwd, "t": "2026-11-05T10:00:00"}))


def test_marker_updates_active_manager(tmp_path):
    root = _brain(tmp_path, {"kai": "/work/kai"})
    _marker(root, "/work/kai/src")
    touched = managers.ingest_markers(root, T)
    assert touched == ["kai"]
    m = managers.load_manager(root, "kai", T)
    assert m.last_contact == T and m.session_pending
    assert list(managers.markers_dir(root).glob("*.json")) == []


def test_marker_longest_path_wins(tmp_path):
    root = _brain(tmp_path, {"outer": "/work", "inner": "/work/inner"})
    _marker(root, "/work/inner/x")
    assert managers.ingest_markers(root, T) == ["inner"]


def test_marker_no_prefix_false_match(tmp_path):
    root = _brain(tmp_path, {"kai": "/work/kai"})
    _marker(root, "/work/kai-other")
    assert managers.ingest_markers(root, T) == []


def test_marker_non_active_only_updates_contact(tmp_path):
    root = _brain(tmp_path, {"kai": "/work/kai"})
    managers.save_manager(root, managers.Manager("kai", "stale", last_contact=date(2026, 9, 1)))
    _marker(root, "/work/kai")
    managers.ingest_markers(root, T)
    m = managers.load_manager(root, "kai", T)
    assert m.last_contact == T and not m.session_pending and m.band == "stale"


def test_marker_hard_completed_untouched(tmp_path):
    root = _brain(tmp_path, {"kai": "/work/kai"})
    m0 = managers.Manager("kai", "hard_completed", last_contact=date(2026, 1, 1))
    managers.save_manager(root, m0)
    _marker(root, "/work/kai")
    assert managers.ingest_markers(root, T) == []
    assert managers.load_manager(root, "kai", T) == m0


def test_corrupt_marker_is_deleted_not_fatal(tmp_path):
    root = _brain(tmp_path, {"kai": "/work/kai"})
    d = managers.markers_dir(root)
    d.mkdir(parents=True)
    (d / "a.json").write_text("[1,2")
    (d / "b.json").write_text('"just a string"')
    (d / "c.json").write_text(json.dumps({"cwd": 5}))
    assert managers.ingest_markers(root, T) == []
    assert list(d.glob("*.json")) == []


def test_hook_script_writes_marker(tmp_path):
    import os, shutil
    hook = Path.home() / ".claude" / "hooks" / "kai-session-end.sh"
    if not hook.exists() or not shutil.which("jq"):
        import pytest
        pytest.skip("hook or jq missing")
    env = {**os.environ, "AGENTIC_BRAIN": str(tmp_path)}
    subprocess.run([str(hook)], input='{"cwd": "/work/kai", "transcript_path": "/x"}',
                   text=True, env=env, check=True)
    files = list(managers.markers_dir(tmp_path).glob("*.json"))
    assert len(files) == 1
    assert json.loads(files[0].read_text())["cwd"] == "/work/kai"
    assert set(json.loads(files[0].read_text())) == {"cwd", "t"}
