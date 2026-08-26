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

from . import calendar_source, calendar_write, iterm, mac_apps, spotify
from . import dispatch as _dispatch_module
from .brain import BrainStore
from .capture import submit_capture
from .directives import append_directive
from .loops import mute_loop
from .projects_reader import (
    append_project_note,
    complete_next_action,
    log_project,
    project_summary,
    read_project_path,
)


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
    return f"Move {match.require_one()} — {changes}. Say the word."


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
    return f"Cancel {match.require_one()} — just say so."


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
    return (
        f"Wipe '{cmd['title']}' off the calendar for good — {len(lines)} upcoming: "
        f"{preview}{more}. One yes and they're all gone."
    )


def _cancel_upcoming(ctx: ActionContext, cmd: dict) -> str:
    removed = calendar_write.cancel_upcoming_events(cmd["title"], datetime.now())
    return f"cancelled {len(removed)} upcoming '{cmd['title']}' event(s)/series"


def _list_events(ctx: ActionContext, cmd: dict) -> str:
    """Read-only, zero-risk: shows what's actually on a calendar so Kai can
    answer bulk/scoped calendar questions honestly (see decision doc) even
    when there's no matching bulk-delete-style action for the request."""
    calendar_name = cmd.get("calendar")
    days = int(cmd.get("days", 30))
    start = _parse_date(cmd["from"]) if cmd.get("from") else ctx.today
    events = calendar_source.fetch_events_range(start, days=days)
    if calendar_name:
        needle = calendar_name.strip().lower()
        events = [e for e in events if needle in e.calendar_name.lower()]
    if not events:
        scope = f" on '{calendar_name}'" if calendar_name else ""
        return f"found 0 events{scope} in the next {days} days"
    lines = [
        f"- {e.start:%Y-%m-%d %a %H:%M} {e.title} ({e.calendar_name})"
        for e in sorted(events, key=lambda e: e.start)
    ]
    return f"found {len(lines)} events:\n" + "\n".join(lines)


def _event_descriptors(cmd: dict) -> list[dict]:
    events = cmd.get("events")
    if not events:
        raise ValueError("delete_events needs a non-empty 'events' list")
    return events


def _propose_delete_events(ctx: ActionContext, cmd: dict) -> str:
    """One proposal covering many specific events — matching is re-run at
    execute time (see _delete_events), same as every other confirm-gated
    calendar action; never guesses across ambiguous matches."""
    events = _event_descriptors(cmd)
    labels = []
    for ev in events:
        match = calendar_write.find_event(
            ev["title"], _parse_date(ev["date"]), _parse_time(ev.get("start_time"))
        )
        labels.append(match.require_one())
    return (
        f"Cancel {len(labels)} events — " + "; ".join(labels) + ". "
        "One yes covers all of them."
    )


def _delete_events(ctx: ActionContext, cmd: dict) -> str:
    """Executes as individual EventKit removals under the hood (there is no
    native bulk-delete primitive at the EventKit layer), then re-queries to
    report a verified count rather than trusting the proposal blindly."""
    events = _event_descriptors(cmd)
    removed = 0
    for ev in events:
        calendar_write.delete_event(
            ev["title"], _parse_date(ev["date"]), _parse_time(ev.get("start_time"))
        )
        removed += 1
    still_there = []
    for ev in events:
        match = calendar_write.find_event(
            ev["title"], _parse_date(ev["date"]), _parse_time(ev.get("start_time"))
        )
        if match.status != "none":
            still_there.append(ev.get("title", "?"))
    if still_there:
        return (
            f"deleted {removed} events, but re-checked and these are still there: "
            + ", ".join(still_there)
        )
    return f"gone — {removed} events, re-checked, it's clean"


def _mute_loop(ctx: ActionContext, cmd: dict) -> str:
    text = mute_loop(ctx.brain_root, cmd["key"])
    return f"muted: {text}"


def _save_directive(ctx: ActionContext, cmd: dict) -> str:
    """Correction-shaped statements ("from now on...", "always...", "stop
    doing...") land here instead of save_fact — durable, never rolls off
    context like the journal does."""
    text = cmd["text"]
    append_directive(ctx.brain_root, text, when=ctx.today)
    return f"saved durably: {text.strip()}"


def _open_app(ctx: ActionContext, cmd: dict) -> str:
    return mac_apps.open_app(cmd["name"])


def _control_spotify(ctx: ActionContext, cmd: dict) -> str:
    return spotify.control(cmd["spotify_action"], cmd.get("query"))


def _open_terminal_dir(ctx: ActionContext, cmd: dict) -> str:
    return iterm.open_dir(cmd["path"])


def _propose_run_terminal_command(ctx: ActionContext, cmd: dict) -> str:
    command = cmd.get("command")
    if not command:
        raise ValueError("run_terminal_command needs a non-empty 'command'")
    return f"Run in a new iTerm window: {command}"


def _run_terminal_command(ctx: ActionContext, cmd: dict) -> str:
    return iterm.run_command(cmd["command"])


def _resume_project(ctx: ActionContext, cmd: dict) -> str:
    """Kai's answer to "I find it easier to just do it myself": cd + reopen
    brain notes + re-read next actions, composed into one verb. Opening a
    directory is the same low-risk AppleScript as open_terminal_dir, so
    this executes immediately rather than confirm-gated."""
    project = cmd["project"]
    title, next_actions = project_summary(ctx.brain_root, project)
    path = read_project_path(ctx.brain_root, project)
    parts = [f"resumed {title}"]
    parts.append(iterm.open_dir(path) if path else "no Path: line in project file — nothing to cd into")
    parts.append("next: " + "; ".join(next_actions) if next_actions else "no next actions listed")
    return " — ".join(parts)


def _append_project_note(ctx: ActionContext, cmd: dict) -> str:
    """Routes a note to a specific project file instead of the flat brain
    inbox — same trust level as save_fact/add_task, so immediate."""
    text = append_project_note(ctx.brain_root, cmd["project"], cmd["text"], when=ctx.today)
    return f"noted on {cmd['project']}: {text}"


def _log_project(ctx: ActionContext, cmd: dict) -> str:
    """The end-of-work-block project-file update CLAUDE.md already mandates
    by hand, made a one-call action."""
    text = log_project(ctx.brain_root, cmd["project"], cmd["text"], when=ctx.today)
    return f"logged on {cmd['project']}: {text}"


def _propose_dispatch(ctx: ActionContext, cmd: dict) -> str:
    project = cmd.get("project")
    task = cmd.get("task")
    if not project or not task:
        raise ValueError("propose_dispatch needs non-empty 'project' and 'task'")
    return f"Dispatch a coding session on {project}: {task}"


def _start_dispatch_action(ctx: ActionContext, cmd: dict) -> str:
    import anthropic

    project_name = cmd["project"]
    project_path = read_project_path(ctx.brain_root, project_name)
    if project_path is None:
        raise ValueError(f"project {project_name!r} has no Path: line in project file")
    project_path = Path(project_path).expanduser()
    record = _dispatch_module.start_dispatch(anthropic.Anthropic(), project_path, cmd["task"])
    return f"dispatch {record.id} on {cmd['project']}: {record.status}"


def _answer_dispatch(ctx: ActionContext, cmd: dict) -> str:
    import anthropic

    _dispatch_module.answer_dispatch(anthropic.Anthropic(), cmd["dispatch_id"], cmd["answer"])
    return f"answered dispatch {cmd['dispatch_id']}"


def _dispatch_status(ctx: ActionContext, cmd: dict) -> str:
    record = _dispatch_module.active_dispatch()
    if record is None:
        return "No active dispatch."
    # The id has to appear here: cancel_dispatch(dispatch_id) needs it, and
    # this is the only thing that surfaces it back into the conversation once
    # the original start_dispatch reply has scrolled out of context.
    status_line = f"dispatch {record.id} on {record.project}: {record.status}"
    if record.pending_question:
        status_line += f" — waiting on you: {record.pending_question}"
    return status_line


def _cancel_dispatch_action(ctx: ActionContext, cmd: dict) -> str:
    record = _dispatch_module.cancel_dispatch(cmd["dispatch_id"])
    return f"cancelled dispatch {record.id}"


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
    "list_events": ActionSpec("immediate", _list_events),
    "delete_events": ActionSpec(
        "confirm", _delete_events, propose=_propose_delete_events
    ),
    "mute_loop": ActionSpec("immediate", _mute_loop),
    "save_directive": ActionSpec("immediate", _save_directive),
    "open_app": ActionSpec("immediate", _open_app),
    "control_spotify": ActionSpec("immediate", _control_spotify),
    "open_terminal_dir": ActionSpec("immediate", _open_terminal_dir),
    "run_terminal_command": ActionSpec(
        "confirm", _run_terminal_command, propose=_propose_run_terminal_command
    ),
    "resume_project": ActionSpec("immediate", _resume_project),
    "append_project_note": ActionSpec("immediate", _append_project_note),
    "log_project": ActionSpec("immediate", _log_project),
    "propose_dispatch": ActionSpec("confirm", _start_dispatch_action, propose=_propose_dispatch),
    "answer_dispatch": ActionSpec("immediate", _answer_dispatch),
    "dispatch_status": ActionSpec("immediate", _dispatch_status),
    "cancel_dispatch": ActionSpec("immediate", _cancel_dispatch_action),
}


def get_spec(cmd: dict) -> ActionSpec:
    action = cmd["action"]
    spec = ACTIONS.get(action)
    if spec is None:
        raise ValueError(f"unknown action: {action!r}")
    return spec


def capability_names() -> list[str]:
    """Sorted list of every real action name, straight from the live
    registry — used to ground the system prompt's "what can you do" answer
    so it can never drift stale or hallucinate a capability that doesn't
    exist (see chat.py's system template)."""
    return sorted(ACTIONS)


def run_action(ctx: ActionContext, cmd: dict) -> str:
    return get_spec(cmd).handler(ctx, cmd)
