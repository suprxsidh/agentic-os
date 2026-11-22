"""K13: project lists carry a kind; session lists dedupe and include other terminal apps."""
import json
from pathlib import Path

import pytest

from agentic_os import claude_sessions as cs
from agentic_os import hands_tools as ht
from agentic_os import project_list as pl


def _proj(parent: Path, name: str, marker: str = ".git") -> Path:
    d = parent / name
    d.mkdir(parents=True)
    (d / marker).mkdir() if marker == ".git" else (d / marker).write_text("x")
    return d


@pytest.fixture
def roots(tmp_path, monkeypatch):
    root = tmp_path / "all-my-stuff"
    root.mkdir()
    monkeypatch.setenv("HANDS_PROJECT_ROOTS", str(root))
    monkeypatch.setenv("BRAIN_ROOT", str(tmp_path / "brain"))
    monkeypatch.setattr(ht, "brain_root", lambda: str(tmp_path / "brain"))
    return root


def kinds(entries):
    return {e["name"]: e["kind"] for e in entries}


def test_container_folder_is_not_a_project(tmp_path, roots):
    _proj(roots, "alpha")
    _proj(roots, "beta", "package.json")
    _proj(roots, "gamma", "CLAUDE.md")
    (roots / "CLAUDE.md").write_text("notes")             # a bare CLAUDE.md does not make it a project
    k = kinds(ht.project_entries())
    assert k["all-my-stuff"] == "container"
    assert k["alpha"] == k["beta"] == k["gamma"] == "project"
    assert "all-my-stuff" not in ht.project_folders()
    assert set(ht.project_folders()) == {"alpha", "beta", "gamma"}


def test_repo_with_a_few_subrepos_stays_a_project(tmp_path):
    big = tmp_path / "big"
    _proj(big, "sub1")
    _proj(big, "sub2")
    for d in ("docs", "data", "notes"):
        (big / d).mkdir()
    (big / "CLAUDE.md").write_text("x")
    assert pl.folder_kind(big) == "project"


def test_folder_with_git_is_a_project_even_with_children(tmp_path):
    mono = tmp_path / "mono"
    _proj(mono, "a")
    _proj(mono, "b")
    (mono / ".git").mkdir()
    assert pl.folder_kind(mono) == "project"


def test_new_project_appears_without_restart(roots):
    _proj(roots, "one")
    _proj(roots, "two")
    assert "three" not in ht.project_folders()
    _proj(roots, "three")
    assert "three" in ht.project_folders()
    assert ht._project("open", "Three")[0] == "three"


def test_brain_note_for_a_container_is_filtered(tmp_path, roots, monkeypatch):
    _proj(roots, "one")
    _proj(roots, "two")
    monkeypatch.setattr("agentic_os.managers.project_paths", lambda b: {"my-container": str(roots)})
    assert "my-container" not in ht.project_folders()
    assert kinds(ht.project_entries())["my-container"] == "container"


def test_folder_notes_include_container_by_rule(tmp_path):
    from agentic_os import managers
    c = tmp_path / "holder"
    _proj(c, "p1")
    _proj(c, "p2")
    brain = tmp_path / "brain"
    (brain / "projects").mkdir(parents=True)
    (brain / "projects" / "holder-note.md").write_text(f"**Path:** {c}\n")
    assert "holder-note" in managers.folder_notes(brain)


# ---------- sessions ----------

PS = [
    {"pid": 10, "ppid": 1, "tty": "??", "comm": "/Applications/WezTerm.app/Contents/MacOS/wezterm-gui"},
    {"pid": 11, "ppid": 10, "tty": "ttys001", "comm": "claude"},
    {"pid": 20, "ppid": 1, "tty": "??", "comm": "/Applications/Antigravity IDE.app/Contents/MacOS/Electron"},
    {"pid": 21, "ppid": 20, "tty": "ttys009", "comm": "-zsh"},
    {"pid": 22, "ppid": 21, "tty": "ttys009", "comm": "/opt/bin/claude"},
    {"pid": 23, "ppid": 22, "tty": "ttys009", "comm": "claude"},        # same tty again
    {"pid": 30, "ppid": 1, "tty": "??", "comm": "claude"},              # headless: no tty
    {"pid": 40, "ppid": 1, "tty": "??", "comm": "/Applications/Claude.app/Contents/MacOS/Claude"},
]


@pytest.fixture
def sess(monkeypatch, tmp_path):
    panes = [
        {"pane_id": 1, "title": "t", "cwd": "file://h/Users/x/app", "tty_name": "/dev/ttys001"},
        {"pane_id": 1, "title": "t", "cwd": "file://h/Users/x/app", "tty_name": "/dev/ttys001"},   # listed twice
        {"pane_id": 2, "title": "t", "cwd": "file://h/Users/x/app", "tty_name": "/dev/ttys001"},   # same tty
    ]
    monkeypatch.setattr(cs, "_panes", lambda: panes)
    monkeypatch.setattr(cs, "_foreground_commands", lambda tty: ["claude"])
    monkeypatch.setattr(cs, "_process_table", lambda: PS)
    monkeypatch.setattr(cs, "_proc_cwd", lambda pid: f"/work/{pid}")
    monkeypatch.setenv("PHONE_LOG_PATH", str(tmp_path / "log.jsonl"))
    return panes


def test_same_session_twice_gives_one_entry(sess):
    rows = cs.list_sessions()
    assert [r["pane_id"] for r in rows if not r["read_only"]] == [1]
    assert len([r for r in rows if r["terminal"] != "WezTerm"]) == 1      # tty ttys009 once


def test_session_in_second_terminal_app_appears_read_only(sess):
    rows = cs.list_sessions()
    other = [r for r in rows if r["read_only"]]
    assert len(other) == 1
    assert other[0]["terminal"] == "Antigravity IDE"
    assert other[0]["cwd"] == "/work/22"
    with pytest.raises(cs.SessionError, match="read-only"):
        cs.tail(other[0]["pane_id"])


def test_other_terminals_listed_when_wezterm_is_down(sess, monkeypatch):
    def boom():
        raise cs.SessionError("wezterm not running")
    monkeypatch.setattr(cs, "_panes", boom)
    rows = cs.list_sessions()
    assert len(rows) == 2 and all(r["read_only"] for r in rows)
