# src/agentic_os/actions.py
"""Action registry: every chat-triggerable command is one ActionSpec entry.

Adding a future action (Kai's play_music, B2 scheduling proposals) means
writing a handler and registering it here — chat.py never changes.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable, Literal

from . import calendar_write, mac_apps
from .brain import BrainStore
from .capture import submit_capture
from .loops import mute_loop
from .projects_reader import complete_next_action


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


def _complete_project_action(ctx: ActionContext, cmd: dict) -> str:
    removed = complete_next_action(ctx.brain_root, cmd["project"], int(cmd["index"]))
    return f"removed from {cmd['project']} next actions: {removed}"


def _save_fact(ctx: ActionContext, cmd: dict) -> str:
    memories_dir = ctx.brain_root / "memories"
    memories_dir.mkdir(parents=True, exist_ok=True)
    path = memories_dir / "chat_facts.md"
    existing = path.read_text() if path.exists() else "# Chat-learned facts\n\n"
    if not existing.endswith("\n"):
        existing += "\n"
    path.write_text(existing + f"- {cmd['content']}\n")
    return f"saved fact: {cmd['content']}"


def _parse_dt(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d %H:%M")


def _parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def _parse_time(value: str | None) -> time | None:
    return None if value is None else datetime.strptime(value, "%H:%M").time()


def _create_event(ctx: ActionContext, cmd: dict) -> str:
    start = _parse_dt(cmd["start"])
    end = _parse_dt(cmd["end"]) if cmd.get("end") else start + timedelta(hours=1)
    return calendar_write.create_event(cmd["title"], start, end, cmd.get("calendar"))


def _update_changes(cmd: dict) -> str:
    changes = []
    if cmd.get("new_title"):
        changes.append(f"rename to '{cmd['new_title']}'")
    if cmd.get("new_start"):
        changes.append(f"move to {cmd['new_start']}")
    if cmd.get("new_end"):
        changes.append(f"end at {cmd['new_end']}")
    if not changes:
        raise ValueError("update_event needs new_title, new_start, or new_end")
    return ", ".join(changes)


def _propose_update(ctx: ActionContext, cmd: dict) -> str:
    changes = _update_changes(cmd)  # validate before touching EventKit
    match = calendar_write.find_event(
        cmd["title"], _parse_date(cmd["date"]), _parse_time(cmd.get("start_time"))
    )
    return f"Update {match.require_one()}: {changes}"


def _update_event(ctx: ActionContext, cmd: dict) -> str:
    new_start = cmd.get("new_start")
    new_end = cmd.get("new_end")
    return calendar_write.update_event(
        cmd["title"],
        _parse_date(cmd["date"]),
        start_time=_parse_time(cmd.get("start_time")),
        new_title=cmd.get("new_title"),
        new_start=_parse_dt(new_start) if new_start else None,
        new_end=_parse_dt(new_end) if new_end else None,
    )


def _propose_delete(ctx: ActionContext, cmd: dict) -> str:
    match = calendar_write.find_event(
        cmd["title"], _parse_date(cmd["date"]), _parse_time(cmd.get("start_time"))
    )
    return f"Cancel {match.require_one()}"


def _delete_event(ctx: ActionContext, cmd: dict) -> str:
    return calendar_write.delete_event(
        cmd["title"], _parse_date(cmd["date"]), _parse_time(cmd.get("start_time"))
    )


def _propose_cancel_upcoming(ctx: ActionContext, cmd: dict) -> str:
    planned = calendar_write.find_upcoming_events(cmd["title"], datetime.now())
    if not planned:
        raise ValueError(f"no upcoming events matching {cmd['title']!r}")
    lines = [
        label + (" and all later occurrences" if span == "future" else "")
        for label, _event, span in planned
    ]
    preview = "; ".join(lines[:4])
    more = "" if len(lines) <= 4 else f" (+{len(lines) - 4} more)"
    return f"Cancel all upcoming '{cmd['title']}' ({len(lines)}): {preview}{more}"


def _cancel_upcoming(ctx: ActionContext, cmd: dict) -> str:
    removed = calendar_write.cancel_upcoming_events(cmd["title"], datetime.now())
    return f"cancelled {len(removed)} upcoming '{cmd['title']}' event(s)/series"


def _mute_loop(ctx: ActionContext, cmd: dict) -> str:
    text = mute_loop(ctx.brain_root, cmd["key"])
    return f"muted: {text}"


def _open_app(ctx: ActionContext, cmd: dict) -> str:
    return mac_apps.open_app(cmd["name"])


ACTIONS: dict[str, ActionSpec] = {
    "add_task": ActionSpec("immediate", _add_task),
    "complete_task": ActionSpec("immediate", _complete_task),
    "complete_project_action": ActionSpec("immediate", _complete_project_action),
    "save_fact": ActionSpec("immediate", _save_fact),
    "create_event": ActionSpec("immediate", _create_event),
    "update_event": ActionSpec("confirm", _update_event, propose=_propose_update),
    "delete_event": ActionSpec("confirm", _delete_event, propose=_propose_delete),
    "cancel_upcoming_events": ActionSpec(
        "confirm", _cancel_upcoming, propose=_propose_cancel_upcoming
    ),
    "mute_loop": ActionSpec("immediate", _mute_loop),
    "open_app": ActionSpec("immediate", _open_app),
}


def get_spec(cmd: dict) -> ActionSpec:
    action = cmd["action"]
    spec = ACTIONS.get(action)
    if spec is None:
        raise ValueError(f"unknown action: {action!r}")
    return spec


def run_action(ctx: ActionContext, cmd: dict) -> str:
    return get_spec(cmd).handler(ctx, cmd)
