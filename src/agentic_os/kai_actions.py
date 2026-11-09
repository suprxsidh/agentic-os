"""Kai actions: the owner asks Kai in the room to change project bands. One model call
reads the request and names the actions; the code runs them through managers.reply.
Outcomes shown to the owner come only from what the code ran, never from model prose."""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from . import managers, meeting

ACTION_WORDS = managers.REPLY_WORDS  # active stale blocked done closed home
MAX_ACTIONS = 8

_ACTION_RE = re.compile(
    r"\b(close|closed|done|finish|finished|archive|block|blocked|unblock|park|"
    r"reactivate|wake|mark)\b", re.I)

_ACT_SYSTEM = (
    "You are Kai. The owner may ask you to change the state of projects. "
    "Reply with one JSON object only: "
    '{"actions":[{"project":"<name>","word":"<active|stale|blocked|done|closed|home>"}],'
    '"say":"<one or two plain sentences>"}. '
    'Words: "close" means word closed. "done" or "finish" means word done. '
    "Use only the project names given. Act only on projects the owner names or a clear rule. "
    "If the owner does not say which, do not act: leave actions empty, list the candidates "
    "with one line on what each is and ask which. "
    "If the request is not a state change, reply with empty actions and an empty say. "
    "Do not claim any result in say: the system reports results itself.")


def looks_like_action(text: str) -> bool:
    return bool(_ACTION_RE.search(text or ""))


def parse_actions(reply: str, names: list[str]) -> tuple[list[tuple[str, str]], str]:
    """([(project, word)], say). Bad JSON gives ([], ""). Unknown project or word is dropped.
    Project names match ignoring case, spaces and leading emoji."""
    mt = re.search(r"\{.*\}", reply or "", re.S)
    if not mt:
        return [], ""
    try:
        data = json.loads(mt.group(0))
    except (ValueError, TypeError):
        return [], ""
    if not isinstance(data, dict):
        return [], ""
    by_key = {meeting.norm_key(n): n for n in names}
    out: list[tuple[str, str]] = []
    raw = data.get("actions")
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        proj, word = item.get("project"), item.get("word")
        if not isinstance(proj, str) or not isinstance(word, str):
            continue
        name = by_key.get(meeting.norm_key(proj))
        word = word.strip().lower()
        if name and word in ACTION_WORDS and (name, word) not in out:
            out.append((name, word))
    say = data.get("say")
    return out, managers._one_line(say) if isinstance(say, str) else ""


def run_actions(brain_root: Path, actions: list[tuple[str, str]], today: date) -> list[dict]:
    results: list[dict] = []
    for i, (project, word) in enumerate(actions):
        if i >= MAX_ACTIONS:
            results.append({"project": project, "word": word, "ok": False,
                            "message": f"skipped: limit {MAX_ACTIONS}"})
            continue
        try:
            if managers.is_een(brain_root, project):
                raise ValueError(f"{project} is a work project. I do not change it here.")
            msg = managers.reply(brain_root, project, word, today)
            results.append({"project": project, "word": word, "ok": True, "message": msg})
        except ValueError as exc:
            results.append({"project": project, "word": word, "ok": False, "message": str(exc)})
    return results


def summarize(results: list[dict]) -> str:
    """"Closed: A, B. Refused: C (reason)." Built only from what ran."""
    done: dict[str, list[str]] = {}
    refused: list[str] = []
    for r in results:
        if r["ok"]:
            done.setdefault(r["word"], []).append(r["project"])
        else:
            refused.append(f"{r['project']} ({r['message']})")
    parts = [f"{w.capitalize()}: {', '.join(ps)}." for w, ps in done.items()]
    if refused:
        parts.append(f"Refused: {', '.join(refused)}.")
    return " ".join(parts)


def kai_act(brain_root: Path, text: str, chain, today: date) -> dict | None:
    """None when the text is not an action or the model names nothing to say or do.
    Else a kai_route-shaped dict plus "actions"."""
    if not looks_like_action(text):
        return None
    names = meeting.candidates(brain_root, text, today)
    if not names:
        return None
    lines = []
    for n in names:
        m = managers.load_manager(brain_root, n, today)
        lines.append(f"{n} [{m.band}] {managers._one_line(managers.digest(brain_root, n))[:100]}".rstrip())
    user = "Candidates:\n" + "\n".join(lines) + f"\nOwner says: {managers._one_line(text)}"
    reply = meeting._complete(brain_root, chain, _ACT_SYSTEM, user, today)
    shape = {"picked": [], "answers": {}, "ranked": [], "note": "", "actions": []}
    if reply is None:
        return {**shape, "note": meeting.OUT_OF_BUDGET}
    if not reply:
        return None
    actions, say = parse_actions(reply, names)
    if not actions:
        return {**shape, "note": say} if say else None
    results = run_actions(brain_root, actions, today)
    note = summarize(results)
    return {**shape, "note": note, "actions": results}
