"""Kai meeting room engine: live chat with project managers. Files in
~/brain/kai/managers/ are the only state. EEN projects never reach a model.
Live chat has its own daily token cap, apart from the reminder cap."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from . import managers
from .managers import _one_line, _plan_head, est_tokens, is_een

LIVE_DAILY_CAP = managers.LIVE_DAILY_CAP  # 100_000 tokens a day
MAX_SEATS = 6
CHAT_OUTPUT_RESERVE = 300
MAX_REPLY_CHARS = 400
NOTE_CHARS = 3000

OUT_OF_BUDGET = "Out of budget today."
FALLBACK_LINE = "I cannot answer right now. Ask me again later."
NO_FIT_NOTE = "No project fits that. Nobody sits down."
ROUTE_FAIL_NOTE = "I could not route that right now."

_CHAT_SYSTEM = ("You are the manager of one project, speaking to its owner. "
                "Answer in 1 to 3 plain sentences, no emoji. "
                "Use only the project text you are given. If it does not say, say you do not know.")
_ROUTE_SYSTEM = ("You are Kai. Pick which projects fit the owner's request. "
                 "Reply with one JSON object only: "
                 '{"picked": ["project", ...], "note": "one short sentence"}. '
                 "List the best fit first, at most 6. Use only the project names given. "
                 'If none fit, reply {"picked": [], "note": "..."}.')


def een_line(m: managers.Manager) -> str:
    """Fixed text for a work project. Never a model call."""
    nxt = m.deadlines[0] if m.deadlines else ""
    tail = f" Next deadline: {nxt}." if nxt else " No deadline on file."
    return f"{m.project} is a work project. I do not discuss it here.{tail}"


def _complete(brain_root: Path, chain, system: str, user: str, today: date) -> str | None:
    """Reply text, "" on provider failure or empty reply, None when over the live cap.
    Reserves the tokens under a file lock before the call, then settles to the real cost.
    A failed or empty call gives the whole reserve back."""
    from .providers import ChatMessage

    need = est_tokens(system) + est_tokens(user) + CHAT_OUTPUT_RESERVE
    if not managers.reserve_live(brain_root, today, need, LIVE_DAILY_CAP):
        return None
    text = ""
    try:
        try:
            reply = chain.complete("cheap", system, [ChatMessage("user", user)])
        except Exception:  # any provider failure degrades to a fixed line
            return ""
        text = str(reply or "").strip()
        return text
    finally:
        actual = (est_tokens(system) + est_tokens(user) + est_tokens(text)) if text else 0
        managers.add_usage(brain_root, today, 0, 0, live=actual - need)


def _brain_note(brain_root: Path, project: str) -> str:
    try:
        return (brain_root / "projects" / f"{project}.md").read_text(errors="replace")[:NOTE_CHARS]
    except OSError:
        return ""


def _known(brain_root: Path, project: str) -> None:
    managers._check_name(project)
    if not (brain_root / "projects" / f"{project}.md").exists() and \
            not managers._path(brain_root, project).exists():
        raise ValueError(f"no project {project!r}")


def seat(brain_root: Path, today: date, called: list[str], picked: list[str],
         include_asking: bool = True) -> list[str]:
    """Who sits at the table, at most 6. Order: managers asking him (oldest ask first,
    by ask_since, none last, then name), then those he called, then those Kai picked.
    Unknown or closed managers never sit."""
    items = {m.project: m for m in managers.list_managers(brain_root, today)}
    asking: list[str] = []
    if include_asking:
        rows = [m for m in items.values() if m.ask and m.band != "hard_completed"]
        rows.sort(key=lambda m: (m.ask_since is None, m.ask_since or date.min, m.project))
        asking = [m.project for m in rows]
    out: list[str] = []
    for name in asking + list(called) + list(picked):
        if name in items and items[name].band != "hard_completed" and name not in out:
            out.append(name)
    return out[:MAX_SEATS]


def say(brain_root: Path, project: str, text: str, chain, today: date) -> str:
    """One manager answers. Raises ValueError for an unknown project. Never returns blank."""
    _known(brain_root, project)
    m = managers.load_manager(brain_root, project, today)
    if is_een(brain_root, project):
        return een_line(m)
    system = _CHAT_SYSTEM
    if m.personality:
        system += f" Your personality: {_one_line(m.personality)}."
    user = f"Manager file:\n{managers.render(m)}"
    note = _brain_note(brain_root, project)
    if note:
        user += f"\nBrain note:\n{note}"
    plan = _plan_head(brain_root, project)
    if plan:
        user += f"\nBUILD_PLAN.md (first {managers.PLAN_HEAD_LINES} lines):\n{plan}"
    user += f"\nOwner says: {_one_line(text)}"
    reply = _complete(brain_root, chain, system, user, today)
    if reply is None:
        return OUT_OF_BUDGET
    return _one_line(reply)[:MAX_REPLY_CHARS] or FALLBACK_LINE


def broadcast(brain_root: Path, text: str, chain, today: date) -> dict[str, str]:
    """Everyone: seat at most 6, each answers. Only seated managers can call a model."""
    called = [m.project for m in managers.list_managers(brain_root, today)]
    seated = seat(brain_root, today, called, [])
    return {p: say(brain_root, p, text, chain, today) for p in seated}


def _parse_picks(reply: str, names: list[str]) -> tuple[list[str], str]:
    """Tolerant: JSON object first, else project names found in the text, in order."""
    note = ""
    picked: list[str] = []
    if mt := re.search(r"\{.*\}", reply, re.S):
        try:
            data = json.loads(mt.group(0))
            if isinstance(data, dict):
                raw = data.get("picked")
                if isinstance(raw, list):
                    picked = [p for p in raw if isinstance(p, str)]
                note = _one_line(str(data.get("note") or ""))
                return picked, note
        except (ValueError, TypeError):
            pass
    found = [(reply.find(n), n) for n in names if n in reply]
    return [n for _, n in sorted(found)], ""


def kai_route(brain_root: Path, text: str, chain, today: date) -> dict:
    """Kai reads the managers, picks those that fit, collects their answers.
    Returns picked, answers, ranked, note. EEN and closed projects are never sent to
    the model. No fit: nobody is seated."""
    items = [m for m in managers.list_managers(brain_root, today)
             if m.band != "hard_completed" and not is_een(brain_root, m.project)]
    empty = {"picked": [], "answers": {}, "ranked": [], "note": ""}
    if not items:
        return {**empty, "note": NO_FIT_NOTE}
    lines = []
    for m in items:
        last = _one_line(m.notes[-1]) if m.notes else ""
        lines.append(f"- {m.project} [{m.band}] {_one_line(m.personality)} {last}"[:200])
    user = ("Projects:\n" + "\n".join(lines) + f"\nOwner says: {_one_line(text)}")
    reply = _complete(brain_root, chain, _ROUTE_SYSTEM, user, today)
    if reply is None:
        return {**empty, "note": OUT_OF_BUDGET}
    if not reply:
        return {**empty, "note": ROUTE_FAIL_NOTE}
    names = [m.project for m in items]
    picked, note = _parse_picks(reply, names)
    picked = [p for p in dict.fromkeys(picked) if p in names]
    seated = seat(brain_root, today, [], picked, include_asking=False)
    if not seated:
        return {**empty, "note": note or NO_FIT_NOTE}
    answers = {p: say(brain_root, p, text, chain, today) for p in seated}
    return {"picked": seated, "answers": answers, "ranked": list(seated),
            "note": note or "Which one do you green-light?"}
