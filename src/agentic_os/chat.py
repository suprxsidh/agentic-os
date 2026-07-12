from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .actions import ActionContext, get_spec, run_action
from .brain import BrainStore
from .calendar_types import CalendarEvent
from .calendar_write import CalendarWriteDenied
from .config import state_dir
from .context_pack import build_context_pack
from .gitops import maybe_commit
from .persona import DEFAULT_PERSONA, load_persona
from .providers import ChatMessage
from .providers.chain import ProviderChain

_ACTIONS_RE = re.compile(r"```actions\s*\n(.*?)\n```", re.DOTALL)

_COMMIT_PATHS = ("tasks", "memories", "projects", "kai")


def _existing_commit_paths(brain_root: Path) -> tuple[str, ...]:
    """git add's pathspec errors out for the *entire* batch if any listed directory
    doesn't exist yet (e.g. a brain with no memories/ or projects/ dir yet) — filter
    to the subset actually on disk so one missing dir doesn't silently block
    committing the others."""
    return tuple(p for p in _COMMIT_PATHS if (brain_root / p).is_dir())


def _commit_chat_actions(brain_root: Path) -> None:
    """Commit whichever chat-mutated brain directories currently exist."""
    paths = _existing_commit_paths(brain_root)
    if paths:
        maybe_commit(brain_root, state_dir() / "last_commit", "agentd: chat actions", paths=paths)


_ACCESS_MSG = (
    "calendar write access needed — grant Full Calendar Access in "
    "System Settings → Privacy & Security"
)

_SYSTEM_TEMPLATE = """{persona} You are chatting inside Suprasidh's always-on \
menu-bar app. Answer using the context below. Keep replies short. \
Today is {today} ({weekday}); all times are local.

If (and only if) the user wants to act, append a fenced block after your reply:
```actions
[{{"action": "add_task", "text": "task text !YYYY-MM-DD @client #tag"}}]
```
Supported commands:
- {{"action": "add_task", "text": "..."}} — text uses the same capture syntax as the CLI \
(!date, @client, #personal|#work|#freelance tags; no tag defaults to personal).
- {{"action": "complete_task", "category": "personal|work|freelance", "index": 1}} — index \
is the 1-based number shown for that category in the plate/list view.
- {{"action": "complete_project_action", "project": "...", "index": 1}} — marks a \
project's Next 3 actions item done. "project" must be one of the project names shown \
in context (from the Project next actions block); never invent one. "index" is the \
1-based number shown for that project.
- {{"action": "save_fact", "content": "the fact to remember"}}
- {{"action": "mute_loop", "key": "words loop"}} — use when user says "drop it" / "stop reminding me" \
about open loop shown in context; "key" words from loop's key or text, enough to match exactly one.
- {{"action": "create_event", "title": "...", "start": "YYYY-MM-DD HH:MM", \
"end": "YYYY-MM-DD HH:MM", "calendar": "calendar name"}} — creates immediately; omit "end" \
for a 1-hour event; omit "calendar" unless the user names one.
- {{"action": "update_event", "title": "words from the existing title", \
"date": "YYYY-MM-DD", "start_time": "HH:MM", "new_title": "...", \
"new_start": "YYYY-MM-DD HH:MM", "new_end": "YYYY-MM-DD HH:MM"}} — moves/renames an \
existing event. Include only the new_* fields that change; include "start_time" only to \
disambiguate. This is PROPOSED to the user for confirmation, not executed.
- {{"action": "delete_event", "title": "...", "date": "YYYY-MM-DD", "start_time": "HH:MM"}} \
— cancels an existing event. Also proposed for confirmation, not executed.
Refer to existing events by titles from the context — never invent them. If the request \
is ambiguous, ask instead of acting. Omit the ```actions block entirely when no action \
is requested.

Context:
{context}
"""


@dataclass
class PendingAction:
    id: int
    description: str
    command: dict


@dataclass
class ChatResult:
    reply: str
    actions_taken: list[str] = field(default_factory=list)
    pending: list[PendingAction] = field(default_factory=list)


def handle_chat_message(
    store: BrainStore,
    brain_root: Path,
    chain: ProviderChain,
    events: list[CalendarEvent],
    message: str,
    today: date,
    history: list[ChatMessage] | None = None,
    upcoming: list[CalendarEvent] | None = None,
) -> ChatResult:
    context = build_context_pack(store, brain_root, events, today, message, upcoming=upcoming)
    system = _SYSTEM_TEMPLATE.format(
        persona=load_persona(brain_root) or DEFAULT_PERSONA,
        context=context,
        today=today.isoformat(),
        weekday=today.strftime("%A"),
    )
    messages = list(history or []) + [ChatMessage(role="user", content=message)]
    reply = chain.complete("smart", system, messages)

    match = _ACTIONS_RE.search(reply)
    if not match:
        return ChatResult(reply=reply.strip())

    visible_reply = (reply[: match.start()] + reply[match.end() :]).strip()
    ctx = ActionContext(store=store, brain_root=brain_root, today=today)
    actions_taken: list[str] = []
    pending: list[PendingAction] = []
    try:
        commands = json.loads(match.group(1))
        for cmd in commands:
            actions_taken.append(_dispatch(ctx, cmd, pending))
    except (KeyError, ValueError, TypeError, IndexError, json.JSONDecodeError) as exc:
        # malformed JSON / non-list payload — same catch-all as Phase 4
        actions_taken.append(f"error executing action: {exc}")

    if actions_taken:
        _commit_chat_actions(brain_root)
    return ChatResult(reply=visible_reply, actions_taken=actions_taken, pending=pending)


def _dispatch(ctx: ActionContext, cmd: dict, pending: list[PendingAction]) -> str:
    """One command's outcome line. Errors are per-command: one bad action
    must not kill the rest of the batch."""
    try:
        spec = get_spec(cmd)
        if spec.execute == "confirm":
            description = spec.propose(ctx, cmd)
            pending.append(
                PendingAction(id=len(pending) + 1, description=description, command=cmd)
            )
            return f"proposed: {description}"
        return spec.handler(ctx, cmd)
    except CalendarWriteDenied:
        return _ACCESS_MSG
    except (KeyError, ValueError, TypeError, IndexError) as exc:
        return f"error executing action: {exc}"


def execute_pending(
    store: BrainStore, brain_root: Path, today: date, pending: PendingAction
) -> str:
    """Run a user-confirmed proposal. Never raises — matching is re-run at
    execute time, so the event may have changed since the proposal."""
    ctx = ActionContext(store=store, brain_root=brain_root, today=today)
    try:
        result = run_action(ctx, pending.command)
    except CalendarWriteDenied:
        return _ACCESS_MSG
    except (KeyError, ValueError, TypeError, IndexError) as exc:
        return f"error executing action: {exc}"
    _commit_chat_actions(brain_root)
    return result
