"""Kai meeting room engine: live chat with project managers. Files in
~/brain/kai/managers/ are the only state. EEN projects never reach a model.
Live chat has its own daily token cap, apart from the reminder cap."""
from __future__ import annotations

import functools
import json
import os
import re
import subprocess
import threading
import time
from datetime import date, datetime
from pathlib import Path

from . import managers
from .managers import _one_line, _plan_head, est_tokens, is_een

LIVE_DAILY_CAP = managers.LIVE_DAILY_CAP  # 100_000 tokens a day
MAX_SEATS = 6
CHAT_OUTPUT_RESERVE = 300
MAX_REPLY_CHARS = 600
PLAN_LINES = 15
PLAN_CHARS = 1500

OUT_OF_BUDGET = "Out of budget today."
FALLBACK_LINE = "I cannot answer right now. Ask me again later."  # kept for imports; unused
NO_ANSWER_LINE = "No answer came back from the model. Ask again."
NO_FIT_NOTE = "No project fits that. Nobody sits down."
ROUTE_FAIL_NOTE = "I could not route that right now."

_CHAT_SYSTEM = ("You are the manager of one project, speaking to its owner. "
                "Answer in 1 to 3 plain sentences, no emoji. "
                "Use only the project text you are given. If it does not say, say you do not know. "
                "You cannot change, close, build or schedule anything in this chat, except that a "
                "BUILD reply below starts a build. Never say you did any of these things. "
                "When the owner asks to build, fix or change something in the project, reply with "
                "only `BUILD: <one-line brief>`, or `BUILD opus: <one-line brief>` for a redesign, "
                "many files or multi-day work. "
                "If you are unsure whether the owner asks a question or asks you to build "
                "something, ask one short question instead of starting a build.")
_MANY_SYSTEM = ("You voice several project managers for their owner. Each speaks in "
                "1 to 2 plain sentences, no emoji, using only its own digest. If it does "
                "not say, the manager says it does not know. You cannot change, close, build or "
                "schedule anything. Never say you did. Reply with one JSON object "
                'only: {"project": "line", ...} with one key per project.')
_ROUTE_SYSTEM = ("You are Kai. Pick which projects fit the owner's request. "
                 "Reply with one JSON object only: "
                 '{"picked": ["project", ...], "note": "one short sentence"}. '
                 "List the best fit first, at most 6. Use only the project names given. "
                 'If none fit, reply {"picked": [], "note": "..."}.')


# ---- per-turn chat log: one JSON line per turn in ~/brain/kai/room-chats/YYYY-MM-DD.jsonl
_LOG = threading.local()


def _log_dir() -> Path:
    env = os.environ.get("KAI_ROOM_LOG_DIR")
    return Path(env) if env else Path.home() / "brain" / "kai" / "room-chats"


def _write_turn(rec: dict) -> None:
    try:
        d = _log_dir()
        d.mkdir(parents=True, exist_ok=True)
        with open(d / f"{date.today().isoformat()}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    except Exception:  # a log failure must never break the chat
        pass


def _logged(kind: str):
    """Log each outermost chat turn (say, say_many, kai_route). Never alters the result."""
    def deco(fn):
        @functools.wraps(fn)
        def wrap(brain_root, *args, **kw):
            if getattr(_LOG, "depth", 0):
                return fn(brain_root, *args, **kw)
            _LOG.depth, _LOG.ctx = 1, 0
            t0, err, result = time.monotonic(), None, None
            try:
                result = fn(brain_root, *args, **kw)
                return result
            except Exception as exc:
                err = f"{type(exc).__name__}: {exc}"
                raise
            finally:
                try:
                    a = list(args)
                    if kind == "say":
                        project, text = a[0], a[1]
                    else:
                        project, text = None, a[1] if kind == "many" else a[0]
                    chain = a[2] if kind == "say" else a[2] if kind == "many" else a[1]
                    if kind == "many":
                        project = list(a[0])
                    matched = None
                    if kind == "route":
                        matched = candidates(brain_root, text, a[2])
                    if isinstance(result, dict):
                        reply = json.dumps(result.get("answers") or result.get("note"),
                                           ensure_ascii=False) if kind == "many" else \
                            json.dumps({k: result.get(k) for k in ("picked", "answers", "note")},
                                       ensure_ascii=False)
                    else:
                        reply = result
                    fails = getattr(chain, "failures", None)
                    if not err and fails:
                        err = "; ".join(f"{n}: {r}" for n, r in fails)
                    _write_turn({
                        "t": datetime.now().isoformat(timespec="seconds"),
                        "project": project, "user": text, "reply": reply, "error": err,
                        "ms": round((time.monotonic() - t0) * 1000),
                        "provider": getattr(chain, "last_provider", None),
                        "model": getattr(chain, "last_model", None),
                        "context_chars": getattr(_LOG, "ctx", 0),
                        "matched_project": matched,
                    })
                except Exception:
                    pass
                _LOG.depth = 0
        return wrap
    return deco


def norm_key(key: str) -> str:
    """Match model JSON keys to project names: strip spaces and leading emoji, lowercase."""
    k = str(key).strip()
    while k and not k[0].isalnum():
        k = k[1:]
    return k.lower()


EEN_MARK = "is a work project. I do not discuss it here."


def is_een_line(line: str) -> bool:
    return EEN_MARK in line


def een_line(m: managers.Manager) -> str:
    """Fixed text for a work project. Never a model call."""
    nxt = m.deadlines[0] if m.deadlines else ""
    tail = f" Next deadline: {nxt}." if nxt else " No deadline on file."
    return f"{m.project} {EEN_MARK}{tail}"


def many_reserve(n: int) -> int:
    """Output tokens reserved for one batched answer from n managers."""
    return 40 + 60 * n


def _complete(brain_root: Path, chain, system: str, user: str, today: date,
              reserve: int = CHAT_OUTPUT_RESERVE) -> str | None:
    """Reply text, "" on provider failure or empty reply, None when over the live cap.
    Reserves the tokens under a file lock before the call, then settles to the real cost.
    A failed or empty call gives the whole reserve back."""
    from .providers import ChatMessage

    need = est_tokens(system) + est_tokens(user) + reserve
    if not managers.reserve_live(brain_root, today, need, LIVE_DAILY_CAP):
        return None
    text = ""
    _LOG.ctx = getattr(_LOG, "ctx", 0) + len(system) + len(user)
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


NO_POWER_LINE = "I cannot change projects. Ask Kai."


def _honest(owner_text: str, reply: str) -> str:
    """Code, not the model, stops a manager from claiming a state change it cannot make."""
    from . import kai_actions

    if kai_actions.looks_like_action(owner_text) and kai_actions._CLAIM_RE.search(reply):
        return NO_POWER_LINE
    return reply


@_logged("say")
def say(brain_root: Path, project: str, text: str, chain, today: date) -> str:
    """One manager answers. Raises ValueError for an unknown project. Never returns blank."""
    _known(brain_root, project)
    managers.ack_project(brain_root, project, today)  # he is talking to it: stop repeating
    word = text.strip().lower()
    if word in managers.REPLY_WORDS:
        try:
            return managers.reply(brain_root, project, word, today)
        except ValueError as exc:
            return str(exc)
    if word == "ready":
        from . import builds

        try:
            return builds.mark_ready(brain_root, project)
        except (PermissionError, RuntimeError, ValueError) as exc:
            return str(exc)
    m = managers.load_manager(brain_root, project, today)
    if is_een(brain_root, project):
        return een_line(m)
    system = _CHAT_SYSTEM
    if m.personality:
        system += f" Your personality: {_one_line(m.personality)}."
    user = f"Manager file:\n{managers.render(m)}"
    note = managers.digest(brain_root, project)
    if note:
        user += f"\nBrain note digest:\n{note}"
    plan = _plan_head(brain_root, project, PLAN_LINES, PLAN_CHARS)
    if plan:
        user += f"\nBUILD_PLAN.md (first {PLAN_LINES} lines):\n{plan}"
    user += f"\nOwner says: {_one_line(text)}"
    reply = _complete(brain_root, chain, system, user, today)
    if reply is None:
        return OUT_OF_BUDGET
    from . import builds

    if parsed := builds.parse_build(reply):
        model, brief = parsed
        try:
            job = builds.start_job(brain_root, project, brief, model,
                                   datetime.now().isoformat(timespec="seconds"))
        except (PermissionError, RuntimeError, ValueError) as exc:
            return str(exc)
        except subprocess.CalledProcessError as exc:
            lines = str(exc.stderr or "").strip().splitlines()
            return _one_line(lines[0]) if lines else "could not create the build branch"
        except OSError as exc:
            return _one_line(str(exc)) or "could not start the build"
        return f"Build started: {brief} ({job.model}, cap ${job.cap_usd:g})."
    return _honest(text, _one_line(reply)[:MAX_REPLY_CHARS] or FALLBACK_LINE)


def _parse_many(reply: str, live: list[str]) -> dict[str, str]:
    """project -> one capped line, for the projects the reply answers with a usable string."""
    mt = re.search(r"\{.*\}", reply or "", re.S)
    if not mt:
        return {}
    try:
        data = json.loads(mt.group(0))
    except (ValueError, TypeError):
        return {}
    if not isinstance(data, dict):
        return {}
    keyed = {norm_key(k): v for k, v in data.items()}
    out: dict[str, str] = {}
    for p in live:
        v = keyed.get(norm_key(p))
        line = _one_line(v)[:MAX_REPLY_CHARS] if isinstance(v, str) else ""
        if line:
            out[p] = line
    return out


@_logged("many")
def say_many(brain_root: Path, projects: list[str], text: str, chain,
             today: date) -> dict[str, str]:
    """Several managers answer in ONE provider call. EEN projects get their fixed text
    and never appear in the prompt. Over the cap: OUT_OF_BUDGET for the rest. A reply
    that lacks a project triggers one retry for those projects; still missing gives NO_ANSWER_LINE."""
    out: dict[str, str] = {}
    blocks: dict[str, str] = {}
    live: list[str] = []
    for p in dict.fromkeys(projects):
        _known(brain_root, p)
        m = managers.load_manager(brain_root, p, today)
        if is_een(brain_root, p):
            out[p] = een_line(m)
            continue
        live.append(p)
        head = f"## {p}\npersonality: {_one_line(m.personality) or 'plain'}"
        note = managers.digest(brain_root, p)
        blocks[p] = head + (f"\n{note}" if note else "")
    if live:
        owner = f"\n\nOwner says: {_one_line(text)}"
        reply = _complete(brain_root, chain, _MANY_SYSTEM, "\n\n".join(blocks[p] for p in live) + owner,
                          today, many_reserve(len(live)))
        if reply is None:
            for p in live:
                out[p] = OUT_OF_BUDGET
        else:
            found = _parse_many(reply, live)
            missing = [p for p in live if p not in found]
            if missing and not getattr(chain, "failures", None):  # a provider failure is not retried
                retry = _complete(brain_root, chain, _MANY_SYSTEM,
                                  "\n\n".join(blocks[p] for p in missing) + owner,
                                  today, many_reserve(len(missing)))
                if retry is None:
                    for p in missing:
                        out[p] = OUT_OF_BUDGET
                    missing = []
                else:
                    found.update(_parse_many(retry, missing))
            for p in live:
                out.setdefault(p, _honest(text, found[p]) if p in found else NO_ANSWER_LINE)
    return {p: out[p] for p in dict.fromkeys(projects)}


def broadcast(brain_root: Path, text: str, chain, today: date) -> dict[str, str]:
    """Everyone: seat at most 6, one batched call answers for all of them."""
    called = [m.project for m in managers.list_managers(brain_root, today)]
    seated = seat(brain_root, today, called, [])
    return say_many(brain_root, seated, text, chain, today)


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


_WORD = re.compile(r"[a-z0-9]{3,}")


def _stem(word: str) -> str:
    """Plural to singular, so "world" matches "worlds". Only a trailing s."""
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _words(text: str) -> set[str]:
    return {_stem(w) for w in _WORD.findall(text.lower())}


def candidates(brain_root: Path, text: str, today: date, limit: int = 10) -> list[str]:
    """Pre-filter for routing, no model call. EEN and closed projects never appear.
    Score = words shared with name, personality and digest, plus a small boost for a
    manager with an ask. With no overlap at all: the most recently touched."""
    items = [m for m in managers.list_managers(brain_root, today)
             if m.band != "hard_completed" and not is_een(brain_root, m.project)]
    want = _words(text)
    scored = []
    for m in items:
        have = _words(m.project.replace("-", " ").replace("_", " ")) | _words(m.personality) \
            | _words(managers.digest(brain_root, m.project))
        hits = len(want & have)
        if hits:
            scored.append((hits + (0.5 if m.ask else 0), m.project))
    if scored:
        scored.sort(key=lambda t: (-t[0], t[1]))
        return [p for _, p in scored[:limit]]
    recent = sorted(items, key=lambda m: (m.last_contact or date.min), reverse=True)
    return [m.project for m in recent[:limit]]


@_logged("route")
def kai_route(brain_root: Path, text: str, chain, today: date) -> dict:
    """Kai reads the managers, picks those that fit, collects their answers.
    Returns picked, answers, ranked, note. EEN and closed projects are never sent to
    the model. No fit: nobody is seated."""
    from . import kai_actions

    acted = kai_actions.kai_act(brain_root, text, chain, today)  # gates on looks_like_action
    if acted is not None:
        return acted
    names = candidates(brain_root, text, today)
    empty = {"picked": [], "answers": {}, "ranked": [], "note": ""}
    if not names:
        return {**empty, "note": NO_FIT_NOTE}
    lines = []
    for n in names:
        m = managers.load_manager(brain_root, n, today)
        lines.append(f"- {n} [{m.band}] {_one_line(managers.digest(brain_root, n))[:100]}".rstrip())
    user = ("Projects:\n" + "\n".join(lines) + f"\nOwner says: {_one_line(text)}")
    reply = _complete(brain_root, chain, _ROUTE_SYSTEM, user, today)
    if reply is None:
        return {**empty, "note": OUT_OF_BUDGET}
    if not reply:
        return {**empty, "note": ROUTE_FAIL_NOTE}
    picked, note = _parse_picks(reply, names)
    picked = [p for p in dict.fromkeys(picked) if p in names]
    seated = seat(brain_root, today, [], picked, include_asking=False)
    if not seated:
        return {**empty, "note": note or NO_FIT_NOTE}
    answers = say_many(brain_root, seated, text, chain, today)
    return {"picked": seated, "answers": answers, "ranked": list(seated),
            "note": note or "Which one do you green-light?"}
