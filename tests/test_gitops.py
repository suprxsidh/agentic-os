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
