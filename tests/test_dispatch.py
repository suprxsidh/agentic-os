"""Tests for Kai Dispatch v2 agent provisioning."""

import json
from pathlib import Path

import pytest

from agentic_os import dispatch


class _FakeAgent:
    def __init__(self, id: str):
        self.id = id


class _FakeEnvironment:
    def __init__(self, id: str):
        self.id = id


class _FakeAgents:
    def create(self, **kwargs):
        return _FakeAgent("agent_test123")


class _FakeEnvironments:
    def create(self, **kwargs):
        return _FakeEnvironment("env_test456")


class _FakeBeta:
    def __init__(self):
        self.agents = _FakeAgents()
        self.environments = _FakeEnvironments()


class _FakeClient:
    def __init__(self):
        self.beta = _FakeBeta()


def test_creates_agent_and_environment(tmp_path, monkeypatch):
    """Test that ensure_agent_and_environment creates new agent and environment."""
    config_path = tmp_path / "kai" / "dispatch_config.json"
    monkeypatch.setattr(
        dispatch, "_dispatch_config_path", lambda: config_path
    )

    client = _FakeClient()
    agent_id, environment_id = dispatch.ensure_agent_and_environment(client)

    assert (agent_id, environment_id) == ("agent_test123", "env_test456")

    # Verify config was persisted
    assert config_path.exists()
    saved = json.loads(config_path.read_text())
    assert saved == {"agent_id": "agent_test123", "environment_id": "env_test456"}


def test_reuses_existing_config(tmp_path, monkeypatch):
    """Test that ensure_agent_and_environment reuses existing config."""
    config_path = tmp_path / "kai" / "dispatch_config.json"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        json.dumps({"agent_id": "agent_existing", "environment_id": "env_existing"})
    )

    monkeypatch.setattr(
        dispatch, "_dispatch_config_path", lambda: config_path
    )

    class _ExplodingAgents:
        @staticmethod
        def create(**kwargs):
            raise AssertionError("must not recreate agent if config already exists")

    class _ExplodingEnvironments:
        @staticmethod
        def create(**kwargs):
            raise AssertionError("must not recreate environment if config already exists")

    class _ExplodingBeta:
        agents = _ExplodingAgents()
        environments = _ExplodingEnvironments()

    class _ExplodingClient:
        beta = _ExplodingBeta()

    agent_id, environment_id = dispatch.ensure_agent_and_environment(_ExplodingClient())
    assert (agent_id, environment_id) == ("agent_existing", "env_existing")


def test_is_allowed_project_path_accepts_allowlisted_roots():
    home = Path.home()
    assert dispatch.is_allowed_project_path(home / "opencode-projects" / "FinTrack")
    assert dispatch.is_allowed_project_path(home / "claudecode-projects" / "gesturejam")
    assert dispatch.is_allowed_project_path(home / "coding-projects" / "guitar-app")
    assert dispatch.is_allowed_project_path(home / "agentic-os")


def test_is_allowed_project_path_rejects_work_dirs_even_with_tricky_names():
    home = Path.home()
    assert not dispatch.is_allowed_project_path(home / "Eagle Eye Networks" / "videosearch")
    assert not dispatch.is_allowed_project_path(home / "Intern Projects" / "Blue Ocean")
    # a path that merely CONTAINS an allowed root as a substring, but isn't
    # actually under it, must still be rejected
    assert not dispatch.is_allowed_project_path(home / "not-opencode-projects-at-all")


def test_is_allowed_project_path_rejects_unlisted_root():
    assert not dispatch.is_allowed_project_path(Path.home() / "Masters 27")


def test_create_dispatch_worktree_rejects_disallowed_project(tmp_path):
    with pytest.raises(PermissionError, match="not in the dispatch allowlist"):
        dispatch.create_dispatch_worktree(Path.home() / "Eagle Eye Networks" / "videosearch", "test-id")


def test_create_dispatch_worktree_creates_real_git_worktree(tmp_path, monkeypatch):
    import subprocess

    monkeypatch.setattr(dispatch, "is_allowed_project_path", lambda p: True)
    repo = tmp_path / "sample-project"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
    (repo / "README.md").write_text("hello")
    subprocess.run(["git", "-C", str(repo), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "init"], check=True)

    worktree_path = dispatch.create_dispatch_worktree(repo, "abc123")

    assert worktree_path.exists()
    assert (worktree_path / "README.md").exists()
    branch = subprocess.run(
        ["git", "-C", str(worktree_path), "branch", "--show-current"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert branch == "dispatch-abc123"
