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
