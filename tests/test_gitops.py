import subprocess

import pytest

from agentic_os.gitops import DEBOUNCE_SECONDS, maybe_commit


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "t"], check=True)
    (tmp_path / "tasks").mkdir()
    (tmp_path / "tasks" / "personal.md").write_text("# Personal tasks\n")
    return tmp_path


def _log(repo):
    r = subprocess.run(
        ["git", "-C", str(repo), "log", "--oneline"], capture_output=True, text=True
    )
    return r.stdout.strip().splitlines()


def test_commits_when_dirty_and_interval_elapsed(repo, tmp_path):
    state = tmp_path / "state" / "last_commit"
    state.parent.mkdir()
    assert maybe_commit(repo, state, "agentd: test", now=1000.0) is True
    assert len(_log(repo)) == 1
    assert "agentd: test" in _log(repo)[0]
    assert state.read_text() == "1000.0"


def test_debounce_blocks_second_commit(repo, tmp_path):
    state = tmp_path / "state" / "last_commit"
    state.parent.mkdir()
    maybe_commit(repo, state, "agentd: first", now=1000.0)
    (repo / "tasks" / "personal.md").write_text("# Personal tasks\n- [ ] new\n")
    assert maybe_commit(repo, state, "agentd: second", now=1000.0 + DEBOUNCE_SECONDS - 1) is False
    assert maybe_commit(repo, state, "agentd: second", now=1000.0 + DEBOUNCE_SECONDS + 1) is True
    assert len(_log(repo)) == 2


def test_force_bypasses_debounce(repo, tmp_path):
    state = tmp_path / "state" / "last_commit"
    state.parent.mkdir()
    maybe_commit(repo, state, "agentd: first", now=1000.0)
    (repo / "tasks" / "personal.md").write_text("# Personal tasks\n- [ ] new\n")
    assert maybe_commit(repo, state, "agentd: forced", now=1001.0, force=True) is True


def test_clean_tree_no_commit(repo, tmp_path):
    state = tmp_path / "state" / "last_commit"
    state.parent.mkdir()
    maybe_commit(repo, state, "agentd: first", now=1000.0)
    assert maybe_commit(repo, state, "agentd: nothing", now=99999.0) is False


def test_only_scoped_paths_committed(repo, tmp_path):
    state = tmp_path / "state" / "last_commit"
    state.parent.mkdir()
    (repo / "unrelated.md").write_text("user's own uncommitted edit\n")
    assert maybe_commit(repo, state, "agentd: scoped", now=1000.0) is True
    status = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True
    ).stdout
    assert "unrelated.md" in status  # left untouched, uncommitted


def test_not_a_repo_returns_false(tmp_path):
    plain = tmp_path / "plain"
    (plain / "tasks").mkdir(parents=True)
    state = tmp_path / "last_commit"
    assert maybe_commit(plain, state, "agentd: nope", now=1000.0) is False


# --- file-scoped commit (the before/after-diff path chat.py uses) ---------

from agentic_os.gitops import commit_files, porcelain_files  # noqa: E402


def test_porcelain_files_lists_dirty_paths(repo):
    (repo / "tasks" / "personal.md").write_text("# Personal tasks\n- [ ] x\n")
    (repo / "tasks" / "work.md").write_text("# Work\n")
    files = porcelain_files(repo, ("tasks",))
    assert "tasks/personal.md" in files
    assert "tasks/work.md" in files


def test_commit_files_commits_only_named_files(repo):
    # this is the fix: an unrelated dirty file (a background session's edit)
    # must NOT ride along in a chat-action commit
    (repo / "tasks" / "personal.md").write_text("# Personal tasks\n- [ ] mine\n")
    (repo / "unrelated.md").write_text("someone else's uncommitted work\n")
    assert commit_files(repo, "agentd: chat actions", ["tasks/personal.md"]) is True
    status = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True
    ).stdout
    assert "unrelated.md" in status  # untouched
    assert "personal.md" not in status  # committed
    assert len(_log(repo)) == 1


def test_before_after_diff_ignores_preexisting_dirty(repo):
    # simulate chat.py: snapshot -> action writes -> commit only the delta
    (repo / "tasks" / "stale.md").write_text("left dirty by another session\n")
    before = porcelain_files(repo, ("tasks",))
    (repo / "tasks" / "freelance.md").write_text("# Freelance\n- [ ] new from chat\n")
    touched = sorted(porcelain_files(repo, ("tasks",)) - before)
    assert touched == ["tasks/freelance.md"]
    commit_files(repo, "agentd: chat actions", touched)
    status = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True
    ).stdout
    assert "tasks/stale.md" in status  # the other session's edit survives, uncommitted


def test_commit_files_empty_is_noop(repo):
    assert commit_files(repo, "agentd: nothing", []) is False
    assert _log(repo) == []
