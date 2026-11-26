"""start_job uses the same folder resolver as the proposal step (room_router.project_folder)."""
import pytest

from agentic_os import builds, dispatch, phone_link  # noqa: F401

ISO = "2026-11-26T10:00:00"


class _Usage:
    free = 100 * 10**9


@pytest.fixture
def env(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "coding-projects" / "anilist-continue").mkdir(parents=True)
    (home / "elsewhere" / "outside").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    brain = tmp_path / "brain"
    (brain / "projects").mkdir(parents=True)
    (brain / "projects" / "anilist-continue.md").write_text("# anilist-continue\nStatus: active\n")
    monkeypatch.setattr(builds.shutil, "disk_usage", lambda p: _Usage())
    calls = []

    def fake_wt(path, job_id, branch=None):
        calls.append(str(path))
        return path / ".claude" / "wt"

    monkeypatch.setattr(dispatch, "create_dispatch_worktree", fake_wt)
    return brain, home, calls


class _Proc:
    pid = 4242


def _spawn(*a, **k):
    return _Proc()


def test_note_without_path_line_uses_folder_in_allowed_root(env):
    brain, home, calls = env
    job = builds.start_job(brain, "anilist-continue", "add x", "sonnet", ISO, spawn=_spawn)
    assert job.project == "anilist-continue"
    assert calls == [str(home / "coding-projects" / "anilist-continue")]


def test_unknown_project_still_refused(env):
    brain, _, _ = env
    with pytest.raises(ValueError, match="no folder known"):
        builds.start_job(brain, "ghost", "add x", "sonnet", ISO, spawn=_spawn)


def test_work_project_still_refused(env, monkeypatch):
    brain, _, _ = env
    monkeypatch.setattr(builds.managers, "is_een", lambda r, p: True)
    with pytest.raises(PermissionError, match="work project"):
        builds.start_job(brain, "anilist-continue", "add x", "sonnet", ISO, spawn=_spawn)


def test_folder_outside_allowlist_still_refused(env):
    brain, home, _ = env
    (brain / "projects" / "outside.md").write_text(f"# outside\n**Path:** {home / 'elsewhere' / 'outside'}\n")
    with pytest.raises(PermissionError, match="allowlist"):
        builds.start_job(brain, "outside", "add x", "sonnet", ISO, spawn=_spawn)


def test_failed_start_keeps_plan_waiting_and_card_usable(env):
    brain, _, _ = env
    builds.propose_job(brain, "ghost", "add x", builds.CARD_PLAN, ISO)
    card = builds.issue_cards(brain, 1_800_000_000.0)[0]
    ok, line, _, _ = builds.answer_card(brain, card["id"], "yes", ISO, 1_800_000_001.0, spawn=_spawn)
    assert not ok and "no folder" in line
    assert builds.waiting_jobs(brain, "ghost")
    assert builds._load_cards(brain)[card["id"]]["used"] is False
