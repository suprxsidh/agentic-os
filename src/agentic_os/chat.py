from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .brain import BrainStore
from .calendar_types import CalendarEvent
from .capture import submit_capture
from .config import state_dir
from .context_pack import build_context_pack
from .gitops import maybe_commit
from .providers import ChatMessage
from .providers.chain import ProviderChain

_ACTIONS_RE = re.compile(r"```actions\s*\n(.*?)\n```", re.DOTALL)

_SYSTEM_TEMPLATE = """You are Suprasidh's personal assistant, chatting inside his always-on \
menu-bar app. Answer using the context below. Keep replies short.

If (and only if) the user wants to add a task, complete a task, or save a durable fact, \
append a fenced block after your reply:
```actions
[{{"action": "add_task", "text": "task text !YYYY-MM-DD @client #tag"}}]
```
Supported commands:
- {{"action": "add_task", "text": "..."}} — text uses the same capture syntax as the CLI \
(!date, @client, #personal|#work|#freelance tags; no tag defaults to personal).
- {{"action": "complete_task", "category": "personal|work|freelance", "index": 1}} — index \
is the 1-based number shown for that category in the plate/list view.
- {{"action": "save_fact", "content": "the fact to remember"}}
Omit the ```actions block entirely when no action is requested.

Context:
{context}
"""


@dataclass
class ChatResult:
    reply: str
    actions_taken: list[str] = field(default_factory=list)


def handle_chat_message(
    store: BrainStore,
    brain_root: Path,
    chain: ProviderChain,
    events: list[CalendarEvent],
    message: str,
    today: date,
) -> ChatResult:
    context = build_context_pack(store, brain_root, events, today, message)
    system = _SYSTEM_TEMPLATE.format(context=context)
    reply = chain.complete("smart", system, [ChatMessage(role="user", content=message)])

    match = _ACTIONS_RE.search(reply)
    if not match:
        return ChatResult(reply=reply.strip())

    visible_reply = (reply[: match.start()] + reply[match.end() :]).strip()
    actions_taken: list[str] = []
    try:
        commands = json.loads(match.group(1))
        for cmd in commands:
            actions_taken.append(_execute_command(store, brain_root, today, cmd))
    except (KeyError, ValueError, TypeError, IndexError, json.JSONDecodeError) as exc:
        actions_taken.append(f"error executing action: {exc}")

    if actions_taken:
        maybe_commit(
            brain_root, state_dir() / "last_commit", "agentd: chat actions",
            paths=("tasks", "memories"),
        )
    return ChatResult(reply=visible_reply, actions_taken=actions_taken)


def _execute_command(store: BrainStore, brain_root: Path, today: date, cmd: dict) -> str:
    action = cmd["action"]
    if action == "add_task":
        # submit_capture() writes via BrainStore(config.brain_root()) — the global brain
        # root, not the `store`/`brain_root` passed into handle_chat_message. Callers must
        # ensure AGENTIC_BRAIN points at the same root as `brain_root` (same pre-existing
        # property as cli.py's `add` command).
        return submit_capture(cmd["text"], today=today)
    if action == "complete_task":
        task = store.complete(cmd["category"], cmd["index"])
        return f"completed: {task.text}"
    if action == "save_fact":
        _save_fact(brain_root, cmd["content"])
        return f"saved fact: {cmd['content']}"
    raise ValueError(f"unknown action: {action!r}")


def _save_fact(brain_root: Path, content: str) -> None:
    memories_dir = brain_root / "memories"
    memories_dir.mkdir(parents=True, exist_ok=True)
    path = memories_dir / "chat_facts.md"
    existing = path.read_text() if path.exists() else "# Chat-learned facts\n\n"
    if not existing.endswith("\n"):
        existing += "\n"
    path.write_text(existing + f"- {content}\n")
