from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .actions import ActionContext, capability_names, get_spec, run_action
from .brain import BrainStore
from .calendar_types import CalendarEvent
from .calendar_write import CalendarWriteDenied
from .context_pack import build_context_pack
from .directives import load_directives_text
from .gitops import commit_files, porcelain_files
from .obs import get_logger
from .persona import DEFAULT_PERSONA, load_persona
from .providers import ChatMessage
from .providers.chain import ProviderChain

# Never-Silent Contract: an empty completion (gateway tool-injection hijack,
# a provider returning a no-text response, etc.) must never reach the user
# as literal silence. Persona-voiced, owns the failure as Kai's own
# plumbing — never the user's fault, never a raw stack trace.
_EMPTY_REPLY_FALLBACK = (
    "That one's on me, Suprasidh — my plumbing hiccuped and came back empty "
    "twice. Try asking again, differently if you can; I'll be here."
)

_ACTIONS_RE = re.compile(r"```actions\s*\n(.*?)\n```", re.DOTALL)

_COMMIT_PATHS = ("tasks", "memories", "projects", "kai")


def _existing_commit_paths(brain_root: Path) -> tuple[str, ...]:
    """git add's pathspec errors out for the *entire* batch if any listed directory
    doesn't exist yet (e.g. a brain with no memories/ or projects/ dir yet) — filter
    to the subset actually on disk so one missing dir doesn't silently block
    committing the others."""
    return tuple(p for p in _COMMIT_PATHS if (brain_root / p).is_dir())


def _brain_snapshot(brain_root: Path) -> set[str]:
    """Files git already sees as dirty, scoped to the chat-mutable dirs — the
    baseline we diff against so a commit never sweeps in unrelated edits a
    background session left in the tree (root cause of the 2026-07-15 2030-line
    over-commit)."""
    return porcelain_files(brain_root, _existing_commit_paths(brain_root))


def _commit_chat_actions(brain_root: Path, before: set[str]) -> None:
    """Commit only files this turn's actions newly touched, computed as the
    diff against the pre-action snapshot."""
    touched = sorted(porcelain_files(brain_root, _existing_commit_paths(brain_root)) - before)
    if touched:
        commit_files(brain_root, "agentd: chat actions", touched)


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
- {{"action": "save_fact", "content": "the fact to remember"}} — episodic, today-scoped; \
rolls off with the journal in a few days.
- {{"action": "save_directive", "text": "the standing rule"}} — use when the user states a \
standing preference or correction meant to apply from now on ("from now on...", "always...", \
"never...", "stop doing..."). This is durable and NEVER rolls off context, unlike save_fact. \
When you save one, say explicitly in your reply that it's saved as a standing rule (vs. \
save_fact's "noted for today") so Suprasidh knows which kind of memory he just got.
- {{"action": "mute_loop", "key": "words loop"}} — use when user says "drop it" / "stop reminding me" \
about open loop shown in context; "key" words from loop's key or text, enough to match exactly one.
- {{"action": "open_app", "name": "..."}} — opens/activates macOS application by \
name (e.g. "Arc", "iTerm", "Spotify", "Zulip", "Antigravity", "System Settings", \
"Calendar"). Fuzzy-matched installed apps use name user said, \
don't guess exact bundle names.
- {{"action": "control_spotify", "spotify_action": "play|pause|next|search", "query": "..."}} \
— controls the Spotify app. "query" is required for "search" (searches and \
auto-plays the top result), omitted otherwise. Executes immediately.
- {{"action": "open_terminal_dir", "path": "..."}} — opens a new iTerm window \
cd'd into "path" (supports "~"). Executes immediately; it only opens a \
directory, it runs nothing.
- {{"action": "run_terminal_command", "command": "..."}} — opens a new iTerm \
window and runs "command" in it. This actually executes a shell command, so \
it is PROPOSED to the user for confirmation, not executed immediately. Never \
invent a destructive command; if the user's request is vague about what to \
run, ask instead of guessing.
- {{"action": "resume_project", "project": "..."}} — "I want to get back into X" / \
"pull up X": opens a new iTerm window cd'd into the project's directory and reports \
its next 3 actions in one move. "project" must be one of the project names shown in \
context; never invent one. Executes immediately (same trust level as open_terminal_dir).
- {{"action": "append_project_note", "project": "...", "text": "..."}} — routes a note \
to a SPECIFIC project's file instead of the flat inbox save_fact would use. Use this \
instead of save_fact whenever the user's note is clearly about one named project. \
Executes immediately.
- {{"action": "log_project", "project": "...", "text": "..."}} — the end-of-work-block \
project update his own CLAUDE.md already mandates by hand ("current state, blocked on, \
next steps"), as one call. Use when the user says something like "log that", "update the \
project file", or wraps up work on a named project. Executes immediately.
- {{"action": "propose_dispatch", "project": "...", "task": "..."}} — propose an autonomous \
coding session on a project — requires user confirmation before it starts.
- {{"action": "answer_dispatch", "dispatch_id": "...", "answer": "..."}} — answer a paused \
dispatch's pending question so it can resume.
- {{"action": "dispatch_status"}} — report on the currently active dispatch, if any.
- {{"action": "cancel_dispatch", "dispatch_id": "..."}} — cancels the currently active \
dispatch and tears down its worktree/branch. Executes immediately; there is no undo.
- {{"action": "create_event", "title": "...", "start": "YYYY-MM-DD HH:MM", \
"end": "YYYY-MM-DD HH:MM", "calendar": "calendar name"}} — creates immediately; omit "end" \
for a 1-hour event; omit "calendar" unless the user names one.
- {{"action": "update_event", "title": "words from the existing title", \
"date": "YYYY-MM-DD", "start_time": "HH:MM", "new_title": "...", \
"new_start": "YYYY-MM-DD HH:MM", "new_end": "YYYY-MM-DD HH:MM"}} — moves/renames an \
existing event. Include only the new_* fields that change; include "start_time" only to \
disambiguate. This is PROPOSED to the user for confirmation, not executed.
- {{"action": "delete_event", "title": "...", "date": "YYYY-MM-DD", "start_time": "HH:MM"}} \
— cancels ONE occurrence of an existing event. Proposed for confirmation, not executed.
- {{"action": "cancel_upcoming_events", "title": "..."}} — cancels ALL upcoming events \
whose title contains "title", including every future occurrence of recurring events. Use \
this (never a pile of delete_event calls) when the user wants a recurring commitment gone \
going forward — e.g. a class they've finished, a standup they've left. "title" is just the \
matching text (a course code like "GN5008" is enough); you do NOT need to see each \
occurrence in the context to use it. Proposed for confirmation, not executed.
- {{"action": "list_events", "calendar": "calendar name", "from": "YYYY-MM-DD", "days": 30}} \
— read-only, zero-risk, executes immediately: shows what's actually on a calendar (all \
fields optional — omit "calendar" to search everything, omit "from" for today, "days" \
defaults to 30). Use this FIRST for any bulk/scoped calendar request that doesn't match \
one of the actions above (e.g. "wipe my whole university calendar") so you can show what \
you found before proposing anything.
- {{"action": "delete_events", "events": [{{"title": "...", "date": "YYYY-MM-DD", \
"start_time": "HH:MM"}}, ...]}} — cancels several SPECIFIC events (each one identified by \
title/date, from what list_events or the context showed you) behind ONE confirmation that \
covers all of them; never invent an event that wasn't actually shown to you. Proposed for \
confirmation, not executed. There is no true one-shot "wipe this whole calendar" primitive \
available (EventKit, not the Google Calendar API, is what this app reads/writes through) — \
this is the honest substitute: list what's really there, then one yes clears all of it.
There is no bulk "delete this entire calendar" action. If a calendar request has no \
matching action above (including after trying list_events + delete_events), never go \
silent and never just refuse — say plainly that you can't do it in one move, show what \
list_events actually found, and offer to do it as individual confirmed steps instead.
Refer to existing events by titles from the context — never invent them. If the request \
is ambiguous, ask instead of acting. Omit the ```actions block entirely when no action \
is requested.

If asked what you can do, answer only using this exact list of real capabilities — never \
invent one, never describe a capability outside it: {capabilities}

Status questions ("what's going on", "what's up", "anything I'm missing") default to a \
sphere-grouped answer using the Work / University / Personal headers in the context below. \
If the message is clearly about just one sphere (e.g. mentions a course, a client, EEN, or \
a personal errand), scope your answer to that sphere silently — never ask "work or \
personal?" as a clarifying question, that's the wrong UX here.

Durable directives (always apply, never expire — unlike the journal below, which rolls off):
{directives}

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


def _reworded(message: str) -> str:
    """A distinct retry prompt — NOT the literal same text. The work key's
    gateway caches on literal user-turn text (see CLAUDE.md); replaying the
    exact same string would just replay the same empty/stale response."""
    return (
        f"{message}\n\n(Retrying this — the last attempt came back empty. "
        "Please answer plainly, in your own words.)"
    )


def _complete_never_silent(
    chain: ProviderChain, system: str, messages: list[ChatMessage]
) -> str | None:
    """Never-Silent Contract: an empty completion gets one retry with a
    reworded (not literally repeated) prompt, then gives up and returns
    None — never lets the caller mistake silence for "nothing to say"."""
    reply = chain.complete("smart", system, messages)
    if reply.strip():
        return reply

    log = get_logger()
    log.warning("empty completion — retrying once with a reworded prompt")
    retry_messages = list(messages)
    if retry_messages and retry_messages[-1].role == "user":
        retry_messages[-1] = ChatMessage(
            role="user", content=_reworded(retry_messages[-1].content)
        )
    reply = chain.complete("smart", system, retry_messages)
    if reply.strip():
        return reply

    log.error("empty completion twice in a row — falling back to persona-voiced failure")
    return None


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
        directives=load_directives_text(brain_root),
        capabilities=", ".join(capability_names()),
        today=today.isoformat(),
        weekday=today.strftime("%A"),
    )
    messages = list(history or []) + [ChatMessage(role="user", content=message)]
    reply = _complete_never_silent(chain, system, messages)
    if reply is None:
        return ChatResult(reply=_EMPTY_REPLY_FALLBACK)

    match = _ACTIONS_RE.search(reply)
    if not match:
        return ChatResult(reply=reply.strip())

    visible_reply = (reply[: match.start()] + reply[match.end() :]).strip()
    ctx = ActionContext(store=store, brain_root=brain_root, today=today)
    before = _brain_snapshot(brain_root)
    actions_taken: list[str] = []
    pending: list[PendingAction] = []
    try:
        commands = json.loads(match.group(1))
        for cmd in commands:
            actions_taken.append(_dispatch(ctx, cmd, pending))
    except (KeyError, ValueError, TypeError, IndexError, RuntimeError, json.JSONDecodeError) as exc:
        # malformed JSON / non-list payload — same catch-all as Phase 4
        get_logger().warning("chat action batch malformed: %s", exc)
        actions_taken.append(f"error executing action: {exc}")

    if actions_taken:
        _commit_chat_actions(brain_root, before)
    return ChatResult(reply=visible_reply, actions_taken=actions_taken, pending=pending)


def _dispatch(ctx: ActionContext, cmd: dict, pending: list[PendingAction]) -> str:
    """One command's outcome line. Errors are per-command: one bad action
    must not kill the rest of the batch."""
    log = get_logger()
    action = cmd.get("action") if isinstance(cmd, dict) else None
    try:
        spec = get_spec(cmd)
        if spec.execute == "confirm":
            description = spec.propose(ctx, cmd)
            pending.append(
                PendingAction(id=len(pending) + 1, description=description, command=cmd)
            )
            log.info("action proposed: %s — %s", action, description)
            return f"proposed: {description}"
        result = spec.handler(ctx, cmd)
        log.info("action executed: %s — %s", action, result)
        return result
    except CalendarWriteDenied:
        log.warning("action denied (calendar access): %s", action)
        return _ACCESS_MSG
    except (KeyError, ValueError, TypeError, IndexError, RuntimeError) as exc:
        log.warning("action failed: %s — %s", action, exc)
        return f"error executing action: {exc}"


def execute_pending(
    store: BrainStore, brain_root: Path, today: date, pending: PendingAction
) -> str:
    """Run a user-confirmed proposal. Never raises — matching is re-run at
    execute time, so the event may have changed since the proposal."""
    log = get_logger()
    ctx = ActionContext(store=store, brain_root=brain_root, today=today)
    before = _brain_snapshot(brain_root)
    action = pending.command.get("action") if isinstance(pending.command, dict) else None
    try:
        result = run_action(ctx, pending.command)
    except CalendarWriteDenied:
        log.warning("confirmed action denied (calendar access): %s", action)
        return _ACCESS_MSG
    except (KeyError, ValueError, TypeError, IndexError, RuntimeError) as exc:
        log.warning("confirmed action failed: %s — %s", action, exc)
        return f"error executing action: {exc}"
    log.info("confirmed action executed: %s — %s", action, result)
    _commit_chat_actions(brain_root, before)
    return result
