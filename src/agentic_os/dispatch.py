"""Kai Dispatch v2: propose, start, supervise autonomous coding
session via Anthropic's Managed Agents API (self-hosted sandbox).

See docs/superpowers/specs/2026-08-23-kai-dispatch-v2-design.md for
full design reasoning behind every constraint enforced here.
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import asdict, dataclass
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


ALLOWED_PROJECT_ROOTS = (
    "opencode-projects",
    "claudecode-projects",
    "coding-projects",
    "agentic-os",
)


def is_allowed_project_path(path: Path) -> bool:
    """True only if `path` is the allowlisted root itself or genuinely
    nested under one — never a substring/prefix match, and never anything
    under a work directory, unconditionally."""
    home = Path.home()
    resolved = path.expanduser().resolve()
    for root_name in ALLOWED_PROJECT_ROOTS:
        root = (home / root_name).resolve()
        if resolved == root or root in resolved.parents:
            return True
    return False


def create_dispatch_worktree(project_path: Path, dispatch_id: str) -> Path:
    if not is_allowed_project_path(project_path):
        raise PermissionError(f"{project_path} is not in the dispatch allowlist")
    worktree_path = project_path / ".claude" / "worktrees" / f"dispatch-{dispatch_id}"
    branch = f"dispatch-{dispatch_id}"
    subprocess.run(
        ["git", "-C", str(project_path), "worktree", "add", str(worktree_path), "-b", branch],
        check=True, capture_output=True, text=True,
    )
    return worktree_path


ACTIVE_STATUSES = {"running", "paused_needs_input", "paused_budget"}


@dataclass
class DispatchRecord:
    id: str
    project: str
    task_description: str
    session_id: str
    worktree_path: str
    status: str  # proposed | running | paused_needs_input | paused_budget | done | failed
    started_at: str
    pending_question: str | None
    pending_question_event_id: str | None


def _dispatches_registry_path() -> Path:
    return config.brain_root() / "kai" / "dispatches.json"


def _load_all_records() -> dict[str, dict]:
    path = _dispatches_registry_path()
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def save_dispatch_record(record: DispatchRecord) -> None:
    path = _dispatches_registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    all_records = _load_all_records()
    all_records[record.id] = asdict(record)
    path.write_text(json.dumps(all_records, indent=2))


def load_dispatch_record(dispatch_id: str) -> DispatchRecord | None:
    raw = _load_all_records().get(dispatch_id)
    return DispatchRecord(**raw) if raw else None


def active_dispatch() -> DispatchRecord | None:
    for raw in _load_all_records().values():
        if raw["status"] in ACTIVE_STATUSES:
            return DispatchRecord(**raw)
    return None


_CD_PATTERN = re.compile(r"\bcd\s+(\S+)")


def run_confined_command(command: str, worktree_path: Path) -> str:
    worktree_resolved = worktree_path.resolve()
    for cd_target in _CD_PATTERN.findall(command):
        candidate = (worktree_resolved / cd_target).resolve() if not Path(cd_target).is_absolute() \
            else Path(cd_target).resolve()
        if worktree_resolved != candidate and worktree_resolved not in candidate.parents:
            raise PermissionError(f"command escapes the worktree: cd target {cd_target!r}")

    result = subprocess.run(
        command, shell=True, cwd=worktree_resolved,
        capture_output=True, text=True, timeout=300,
    )
    return (result.stdout or "") + (result.stderr or "")
