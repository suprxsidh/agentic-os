"""Kai Dispatch v2: propose, start, supervise autonomous coding
session via Anthropic's Managed Agents API (self-hosted sandbox).

See docs/superpowers/specs/2026-08-23-kai-dispatch-v2-design.md for
full design reasoning behind every constraint enforced here.
"""
from __future__ import annotations

import json
from pathlib import Path

import anthropic

from . import config

AGENT_TOOLSET_TYPE = "agent_toolset_20260401"
SYSTEM_PROMPT = (
    "You are a coding agent dispatched by Kai to work autonomously on one "
    "task in one git worktree. You cannot see or affect anything outside "
    "the worktree you started in — `bash` tool is disabled; use "
    "`read`/`write`/`edit`/`glob`/`grep` for file work and custom "
    "`run_command` tool for anything that needs shell (tests, linters, "
    "git). If you hit a genuine product design decision you should not "
    "guess at, call `ask_user` tool with a clear, specific question "
    "and wait for an answer — do not guess, do not stall silently."
)

def _dispatch_config_path() -> Path:
    """Return path to dispatch config, respecting AGENTIC_BRAIN override."""
    return config.brain_root() / "kai" / "dispatch_config.json"


def ensure_agent_and_environment(client: anthropic.Anthropic) -> tuple[str, str]:
    """Ensure agent and environment exist, creating them if needed.

    Returns (agent_id, environment_id) tuple.
    Persists configuration to ~/brain/kai/dispatch_config.json for reuse.
    """
    config_path = _dispatch_config_path()
    if config_path.exists():
        saved = json.loads(config_path.read_text())
        return saved["agent_id"], saved["environment_id"]

    agent = client.beta.agents.create(
        name="Kai Dispatch v2",
        model="claude-opus-5",
        system=SYSTEM_PROMPT,
        tools=[
            {
                "type": AGENT_TOOLSET_TYPE,
                "default_config": {"enabled": True, "permission_policy": {"type": "always_allow"}},
                "configs": [{"name": "bash", "enabled": False}],
            },
            {
                "type": "custom",
                "name": "run_command",
                "description": (
                    "Run shell command. Confined to dispatch's worktree — "
                    "attempting a path outside fails with error."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"command": {"type": "string"}},
                    "required": ["command"],
                },
            },
            {
                "type": "custom",
                "name": "ask_user",
                "description": (
                    "Ask human a question if you hit a genuine decision you "
                    "should not guess at. Pauses session until answered."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {"question": {"type": "string"}},
                    "required": ["question"],
                },
            },
        ],
    )

    environment = client.beta.environments.create(
        name="kai-dispatch-self-hosted", config={"type": "self_hosted"}
    )

    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps({"agent_id": agent.id, "environment_id": environment.id}))
    return agent.id, environment.id
