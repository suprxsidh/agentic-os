"""Tests for hands tool project_create. Temp HOME and temp brain only; real git runs inside the temp HOME.
Spec: docs/superpowers/specs/2026-11-26-kai-project-files-design.md
"""
import subprocess
from datetime import date, datetime
from pathlib import Path

import pytest

from agentic_os import hands, hands_brain as hb, hands_create, managers, project_files as pf, record
from agentic_os.hands_store import ArgError, HandsError

NOW = datetime(2026, 11, 26, 10, 0, 0)
IDEA = "A small timer app for cooking. It shows three timers at once."


@pytest.fixture
def env(tmp_path, monkeypatch):
    home, brain = tmp_path / "home", tmp_path / "brain"
    (home / "coding-projects" / "old-one").mkdir(parents=True)
    (brain / "projects").mkdir(parents=True)
    (brain / "projects" / "old-one.md").write_text("# Old one\n\n**Path:** ~/coding-projects/old-one\n")
    (home / ".gitconfig").write_text("[user]\n\tname = Test Person\n\temail = test@example.com\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("GIT_CONFIG_GLOBAL", raising=False)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("KAI_LEDGER_DIR", str(tmp_path / "ledger"))
    monkeypatch.setattr(hb, "NOW", lambda: NOW)
    return home, brain


def git(folder, *a):
    return subprocess.run(["git", "-C", str(folder), *a], capture_output=True, text=True).stdout.strip()


def test_happy_path(env):
    home, brain = env
    out = hands_create.project_create({"name": "Cook Timer", "idea": IDEA})
    first = out.splitlines()[0]
    assert first == "Created cook-timer. Say what to build first."
    assert len(first.split()) <= 12
    folder = home / "coding-projects" / "cook-timer"
    assert str(folder) in out
    for f in ("README.md", "CLAUDE.md", "future_plans.md", ".gitignore"):
        assert (folder / f).is_file()
    assert len((folder / "CLAUDE.md").read_text().splitlines()) <= 20
    assert "never push" in (folder / "CLAUDE.md").read_text().lower()
    assert IDEA in (folder / "README.md").read_text()
    assert git(folder, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert git(folder, "log", "--format=%s%n%an <%ae>") == "init: Cook Timer\nTest Person <test@example.com>"
    assert git(folder, "remote") == ""
    assert git(folder, "status", "--porcelain") == ""
    note = (brain / "projects" / "cook-timer.md").read_text()
    assert "**Path:** ~/coding-projects/cook-timer" in note and "hobby" in note and "local-only" in note.lower()
    assert managers.project_paths(brain)["cook-timer"] == str(folder)


def test_band_active(env):
    home, brain = env
    hands_create.project_create({"name": "Cook Timer", "idea": IDEA})
    assert managers.load_manager(brain, "cook-timer", NOW.date()).band == "active"


def test_kai_and_next_validate(env):
    _, brain = env
    hands_create.project_create({"name": "Cook Timer", "idea": IDEA})
    kai, nxt = pf.read_kai(brain, "cook-timer"), pf.read_next(brain, "cook-timer")
    assert pf.validate_kai(kai, "cook-timer") == [] and pf.validate_next(nxt, "cook-timer") == []
    assert "kind: hobby" in kai and "Just created, nothing built yet." in kai and "nothing known" in kai
    assert nxt.count("- [ ]") == 1 and "size M" in nxt and "Build the first working version of the idea" in nxt
    assert pf.check_projects(brain, "cook-timer")[0] is not None


def test_name_collision(env):
    home, brain = env
    with pytest.raises(ArgError, match="already exists"):
        hands_create.project_create({"name": "Old One", "idea": IDEA})
    hands_create.project_create({"name": "Cook Timer", "idea": IDEA})
    with pytest.raises(ArgError, match="already exists"):
        hands_create.project_create({"name": "cook timer", "idea": IDEA})
    (brain / "projects" / "note-only.md").write_text("# Note only\n")
    with pytest.raises(ArgError, match="already exists"):
        hands_create.project_create({"name": "note only", "idea": IDEA})


@pytest.mark.parametrize("name", ["videosearch", "Eagle Eye", "blue-ocean", "EEN", "my videosearch tool"])
def test_reserved_names(env, name):
    home, brain = env
    with pytest.raises(ArgError, match="reserved"):
        hands_create.project_create({"name": name, "idea": IDEA})
    assert not (home / "coding-projects" / "videosearch").exists()
    assert not list((brain / "projects").glob("een*.md"))


@pytest.mark.parametrize("name", ["../x", "a/b", "..", "~/evil", "a\\b"])
def test_path_escape(env, name):
    home, brain = env
    with pytest.raises(ArgError, match="plain name"):
        hands_create.project_create({"name": name, "idea": IDEA})
    assert sorted(p.name for p in (home / "coding-projects").iterdir()) == ["old-one"]
    assert not (home / "x").exists()


def test_bad_args(env):
    with pytest.raises(ArgError):
        hands_create.project_create({"name": "ok name", "idea": "  "})
    with pytest.raises(ArgError):
        hands_create.project_create({"name": "!", "idea": IDEA})
    with pytest.raises(ArgError, match="too long"):
        hands_create.project_create({"name": "ok name", "idea": "x" * 700})


def test_slug_max_40(env):
    home, _ = env
    out = hands_create.project_create({"name": "a" * 55 + " tail", "idea": IDEA})
    slug = out.split()[1].rstrip(".")
    assert len(slug) <= 40 and (home / "coding-projects" / slug).is_dir()


def test_no_git_identity(env):
    home, brain = env
    (home / ".gitconfig").unlink()
    with pytest.raises(HandsError, match="git has no name or email"):
        hands_create.project_create({"name": "Cook Timer", "idea": IDEA})
    assert not (home / "coding-projects" / "cook-timer").exists()
    assert not (brain / "projects" / "cook-timer.md").exists()


def test_git_failure_rolls_back(env, monkeypatch):
    home, brain = env
    monkeypatch.setattr(hands_create, "_git", lambda *a: (_ for _ in ()).throw(HandsError("git broke")))
    with pytest.raises(HandsError):
        hands_create.project_create({"name": "Cook Timer", "idea": IDEA})
    assert not (home / "coding-projects" / "cook-timer").exists()
    assert not (brain / "projects" / "cook-timer.md").exists()


def test_build_propose_works_afterwards(env):
    """No monkeypatch of the project list or the resolver: the new project is found on its own."""
    home, brain = env
    hands_create.project_create({"name": "Cook Timer", "idea": IDEA})
    out = hb.build_propose({"project": "cook-timer"})
    assert out.startswith("Build plan saved for cook-timer, waiting for your yes.")
    assert "Build the first working version of the idea" in out
    assert git(home / "coding-projects" / "cook-timer", "status", "--porcelain") == ""
    assert "cook-timer" in hb.project_status({"project": "cook-timer"})


def test_registered_in_hands(env):
    spec, fn = hands.REGISTRY["project_create"]
    assert spec == {"name": (str, True), "idea": (str, True)} and fn is hands_create.project_create
    assert hands.MAY_LAUNCH["project_create"] == ()
    assert "project_create makes a brand new" in open(hands.__file__).read()


def test_undo_removes_brain_files(env):
    home, brain = env
    hands_create.project_create({"name": "Cook Timer", "idea": IDEA})
    rows = record.read_ledger(brain)
    assert len(rows) == 1 and rows[0]["kind"] == "create"
    mine = [brain / "projects" / "cook-timer.md", managers._path(brain, "cook-timer"),
            pf.file_path(brain, "cook-timer", "kai.md"), pf.file_path(brain, "cook-timer", "next.md")]
    assert all(p.exists() for p in mine)
    assert record.undo(brain, date(2026, 11, 26)).startswith("Undone")
    assert not any(p.exists() for p in mine)
    assert not pf.file_path(brain, "cook-timer", "kai.md").parent.exists()
    assert (home / "coding-projects" / "cook-timer" / "README.md").exists()  # the folder stays
    assert (brain / "projects" / "old-one.md").exists()
