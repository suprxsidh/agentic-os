# src/agentic_os/actions.py
"""Action registry: every chat-triggerable command is one ActionSpec entry.

Adding a future action (Kai's play_music, B2 scheduling proposals) means
writing a handler and registering it here — chat.py never changes.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable, Literal

from .brain import BrainStore
from .capture import submit_capture


@dataclass
class ActionContext:
    store: BrainStore
    brain_root: Path
    today: date


@dataclass(frozen=True)
class ActionSpec:
    execute: Literal["immediate", "confirm"]
    handler: Callable[[ActionContext, dict], str]
    # confirm-policy only: validate the command (raising ValueError on bad
    # matches) and return the human description shown on the proposal strip.
    propose: Callable[[ActionContext, dict], str] | None = None


def _add_task(ctx: ActionContext, cmd: dict) -> str:
    # submit_capture() writes via BrainStore(config.brain_root()) — the global
    # brain root, not ctx.store. Callers must keep AGENTIC_BRAIN pointed at the
    # same root as ctx.brain_root (same pre-existing property as cli.py's `add`).
    return submit_capture(cmd["text"], today=ctx.today)


def _complete_task(ctx: ActionContext, cmd: dict) -> str:
    task = ctx.store.complete(cmd["category"], cmd["index"])
    return f"completed: {task.text}"


def _save_fact(ctx: ActionContext, cmd: dict) -> str:
    memories_dir = ctx.brain_root / "memories"
    memories_dir.mkdir(parents=True, exist_ok=True)
    path = memories_dir / "chat_facts.md"
    existing = path.read_text() if path.exists() else "# Chat-learned facts\n\n"
    if not existing.endswith("\n"):
        existing += "\n"
    path.write_text(existing + f"- {cmd['content']}\n")
    return f"saved fact: {cmd['content']}"


ACTIONS: dict[str, ActionSpec] = {
    "add_task": ActionSpec("immediate", _add_task),
    "complete_task": ActionSpec("immediate", _complete_task),
    "save_fact": ActionSpec("immediate", _save_fact),
}


def get_spec(cmd: dict) -> ActionSpec:
    action = cmd["action"]
    spec = ACTIONS.get(action)
    if spec is None:
        raise ValueError(f"unknown action: {action!r}")
    return spec


def run_action(ctx: ActionContext, cmd: dict) -> str:
    return get_spec(cmd).handler(ctx, cmd)
