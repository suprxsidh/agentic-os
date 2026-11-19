"""Kai meeting room engine: live chat with project managers. Files in
~/brain/kai/managers/ are the only state. EEN projects never reach a model.
Live chat has its own daily token cap, apart from the reminder cap."""
from __future__ import annotations

import functools
import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from . import managers
from .managers import _one_line, est_tokens, is_een

LIVE_DAILY_CAP = managers.LIVE_DAILY_CAP  # 100_000 tokens a day
MAX_SEATS = 6
CHAT_OUTPUT_RESERVE = 300
MAX_REPLY_CHARS = 600
HISTORY_TURNS = 6
HISTORY_MINUTES = 30
PLAN_LINES = 15
PLAN_CHARS = 1500

OUT_OF_BUDGET = "Out of budget today."
FALLBACK_LINE = "I cannot answer right now. Ask me again later."  # kept for imports; unused
NO_ANSWER_LINE = "No answer came back from the model. Ask again."

_VOICE_RULES = ("Speak to him in the second person (you). He is Suprasidh. You are Kai: never "
                "call him Kai. Be a little sassy, warm and short, "
                "no emoji. Never invent facts. Never use the words digest, owner, "
                '"the project text" or "my notes say". Never explain how you picked a project. ')
_PROOF_RULE = ("If the text does not prove it, say you do not know and ask him one short "
               "question. Passing unit tests do not prove a live test, a real run or a "
               "release happened. Never answer yes to \"did I test or try X live\" unless "
               "the text says he did it live. ")
_MANY_SYSTEM = ("You voice several project managers to him. " + _VOICE_RULES +
                "Actions (push, commit, update, open, mark, remind, restart) are handled by Kai, not by "
                "the managers: they only answer about their project and never say they cannot push. "
                "Each speaks in 1 to 2 plain sentences, using only its own text. If it does "
                "not say, the manager says it does not know. " + _PROOF_RULE + "You cannot change, close, build or "
                "schedule anything. Never say you did. Reply with one JSON object "
                'only: {"project": "line", ...} with one key per project.')
_VOICE_FALLBACK = ("Warm first, witty second. Dry humor, light teasing. Brief: one to four "
                   "sentences. No filler, no corporate voice. Say his name now and then.")
_VOICE_CHARS = 700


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
              reserve: int = CHAT_OUTPUT_RESERVE, tier: str = "cheap") -> str | None:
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
            reply = chain.complete(tier, system, [ChatMessage("user", user)])
        except Exception:  # any provider failure degrades to a fixed line
            return ""
        text = str(reply or "").strip()
        return text
    finally:
        actual = (est_tokens(system) + est_tokens(user) + est_tokens(text)) if text else 0
        managers.add_usage(brain_root, today, 0, 0, live=actual - need)


# ---- voice: persona.md lines, banned words, chat memory, intent ----------------
def voice_lines(brain_root: Path) -> str:
    """The "## Voice" bullets of ~/brain/kai/persona.md, capped. A fixed line if missing."""
    try:
        text = (brain_root / "kai" / "persona.md").read_text(errors="replace")
        out: list[str] = []
        on = False
        for ln in text.splitlines():
            if ln.startswith("## "):
                on = ln[3:].strip().lower() == "voice"
                continue
            if on and ln.strip():
                out.append(ln.strip())
        got = _one_line(" ".join(out))
        if got:
            return got[:_VOICE_CHARS]
    except OSError:
        pass
    return _VOICE_FALLBACK


_BANNED = re.compile(r"\b(digest|owner|the project text|my notes say)", re.I)


def has_banned(text: str) -> bool:
    return bool(_BANNED.search(text or ""))


def scrub(text: str) -> str:
    """Rewrite banned words by code, so a reply never says digest, owner, the project text
    or my notes say. Keeps the first letter's case."""
    def keep(m: re.Match, new: str) -> str:
        return new[:1].upper() + new[1:] if m.group(0)[:1].isupper() else new

    t = str(text or "")
    for pat, new in (
        (r"\b(?:the )?owner's\b", "your"),
        (r"\bthe owner\b", "you"),
        (r"\bowners?\b", "you"),
        (r"\b(?:my|the) digest\b", "what I have"),
        (r"\bdigests?\b", "notes"),
        (r"\bthe project text\b", "what I have"),
        (r"\bmy notes say(?: that)?\b", "as far as I know,"),
    ):
        t = re.sub(pat, lambda m, n=new: keep(m, n), t, flags=re.I)
    t = re.sub(r"(?<=[,;:!?.] )Kai(?=,)|^\s*Kai(?=,)", "Suprasidh", t)  # "Kai, you ..."
    t = re.sub(r",\s*Kai(?=\s*[.!?:;,]|\s*$)", ", Suprasidh", t)  # "right, Kai:"
    return t


def _now() -> datetime:
    return datetime.now()


def _een_names(brain_root: Path) -> set[str]:
    try:
        return {p for p in (m.project for m in managers.list_managers(brain_root, date.today()))
                if is_een(brain_root, p)} | set(managers._WORK_NAMES)
    except Exception:
        return set()


def recent_turns(brain_root: Path, kai_chars: int = 240) -> list[dict]:
    """Last 6 turns of today's room log, under 30 minutes old, oldest first. Each is
    {user, kai, picked}. A turn that touches a work project is dropped whole."""
    try:
        f = _log_dir() / f"{date.today().isoformat()}.jsonl"
        rows = []
        for ln in f.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(ln))
            except ValueError:
                continue
    except OSError:
        return []
    cutoff = _now().timestamp() - HISTORY_MINUTES * 60
    een = _een_names(brain_root)
    out: list[dict] = []
    for r in rows:
        try:
            if datetime.fromisoformat(r["t"]).timestamp() < cutoff:
                continue
            user, reply, proj = str(r.get("user") or ""), r.get("reply"), r.get("project")
            picked: list[str] = []
            kai = ""
            if isinstance(reply, str) and reply.lstrip().startswith("{"):
                try:
                    d = json.loads(reply)
                    ans = d.get("answers")
                    kai = " ".join(filter(None, [str(d.get("note") or "")] +
                                          ([str(v) for v in ans.values()] if isinstance(ans, dict) else [])))
                    picked = [p for p in (d.get("picked") or []) if isinstance(p, str)]
                except (ValueError, AttributeError):
                    kai = str(reply)
            elif isinstance(reply, str):
                kai = reply
                if isinstance(proj, str):
                    picked = [proj]
            elif reply is not None:
                kai = json.dumps(reply, ensure_ascii=False)
            if isinstance(proj, list):
                picked = [p for p in proj if isinstance(p, str)]
            low = (user + " " + kai).lower()
            if EEN_MARK in kai or any(p in picked for p in een) or \
                    any(p.lower() in low for p in een):
                continue
            out.append({"user": _one_line(user)[:200], "kai": _one_line(kai)[:kai_chars], "picked": picked})
        except (KeyError, ValueError, TypeError):
            continue
    return out[-HISTORY_TURNS:]


def _live_names(brain_root: Path, today: date) -> dict[str, managers.Manager]:
    return {m.project: m for m in managers.list_managers(brain_root, today)
            if m.band != "hard_completed" and not is_een(brain_root, m.project)}


def focus_project(brain_root: Path, turns: list[dict], today: date) -> str:
    """The project last seated in the recent chat. "" if none, or it is gone or closed."""
    live = _live_names(brain_root, today)
    for t in reversed(turns):
        for p in t["picked"]:
            if p in live:
                return p
    return ""


def history_block(turns: list[dict], focus: str) -> str:
    if not turns:
        return ""
    lines = ["Recent chat, oldest first:"]
    for t in turns:
        lines.append(f"He: {t['user']}")
        if t["kai"]:
            lines.append(f"Kai: {t['kai']}")
    if focus:
        lines.append(f"Focus project (the last one discussed): {focus}")
    return "\n".join(lines)


NO_POWER_LINE = "I cannot change projects. Ask Kai."
# A manager has no power to act. A first-person claim of an action in its answer is false.
# This reads the manager's OUTPUT only, never his message.
_CLAIM = re.compile(r"\bI(?:'ve|\s+have|\s+just|\s+now|\s+already)?\s+(?:now\s+|just\s+)?"
                    r"(?:updated|changed|pushed|committed|saved|restarted|reopened|reminded|moved|"
                    r"set|marked|closed|parked|archived|blocked|unblocked|finished|started|"
                    r"scheduled|built|renamed|deleted|merged|queued)\b", re.I)


def honest(reply: str) -> str:
    """Output check on every manager answer: a claim that the manager changed something is
    replaced by one fixed line. Code makes changes, never a manager."""
    return NO_POWER_LINE if _CLAIM.search(reply or "") else reply


def _cap_reply(text: str, sentences: int, chars: int) -> str:
    text = _one_line(text)
    parts = re.split(r"(?<=[.!?])\s+", text)
    text = " ".join(parts[:sentences])
    if len(text) > chars:
        cut = text[:chars]
        end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        text = cut[:end + 1] if end > 0 else cut.rstrip()
    return text


_LIVE_Q = re.compile(
    r"\b(did|have|has|had)\s+(i|we|it|you)\b.*\b(test|tested|try|tried|run|ran|play|played|"
    r"check|checked|use|used|ship|shipped|deploy|deployed|release|released)\b", re.I)


def _proof_hint(text: str) -> str:
    """A reminder line for "did I test X" asks: unit tests are not a live test."""
    if _LIVE_Q.search(text or ""):
        return ("\nCheck: he asks if something really happened. Unit tests or a build are not "
                "a live test. If the text does not say he did it live, say you do not know "
                "and ask him one question.")
    return ""


def _path_line(brain_root: Path, project: str) -> str:
    p = managers.project_paths(brain_root).get(project)
    return f"\nPath: {p}" if p else ""


def _known(brain_root: Path, project: str) -> None:
    managers._check_name(project)
    if not (brain_root / "projects" / f"{project}.md").exists() and \
            not managers._path(brain_root, project).exists():
        raise ValueError(f"no project {project!r}")


# ---- "Asking for you" chips: short text built by code, never the raw manager text -------------
CHIP_MAX = 56
_TRACKER_NOTES = {"opencode-portfolio", "brain"}
_STALE_ASK = re.compile(r"\bstale\b|\bno contact\b|\bnot (?:been )?(?:touched|contacted)\b|"
                        r"\bstatus update\b|\bcurrent status\b|\bstill (?:parked|active)\b", re.I)
_SINCE = re.compile(r"\bsince\s+((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2})", re.I)


def _short_date(d: date | None) -> str:
    return f"{d.strftime('%b')} {d.day}" if d else ""


def chip_text(brain_root: Path, m: managers.Manager) -> str:
    """The chip for a manager that asks him, or "" when it must not show (no ask, done,
    freelance, work, a tracker or folder note). Built by code from the band and dates."""
    if not m.ask or m.band in ("hard_completed", "completed"):
        return ""
    if m.project in _TRACKER_NOTES or m.project in managers.folder_notes(brain_root) \
            or managers.freelance_state(m.project) or is_een(brain_root, m.project):
        return ""
    if m.band == "stale" or _STALE_ASK.search(m.ask):
        sm = _SINCE.search(m.ask)
        when = sm.group(1) if sm else _short_date(m.last_contact or m.ask_since)
        return f"{m.project}: stale since {when}. Revive, park, done?" if when \
            else f"{m.project}: stale. Revive, park, done?"
    first = re.split(r"(?<=[.!?])\s+", _one_line(m.ask))[0]
    first = re.sub(r"^(?:please|reminder:?|kai,?|ask(?: him)?|tell(?: him)?)\s+", "", first, flags=re.I)
    if re.search(r"\bowners?\b|\bcontact\b|\bdigest\b", first, re.I):
        first = ""
    first = scrub(first).strip(" .")
    if not first or has_banned(first):
        first = "needs your answer"
    if len(first) > CHIP_MAX:
        first = first[:CHIP_MAX].rsplit(" ", 1)[0].rstrip(",;:") + "..."
    return f"{m.project}: waiting on you: {first}"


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
             today: date, history: str = "") -> dict[str, str]:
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
        blocks[p] = head + (f"\n{note}" if note else "") + _path_line(brain_root, p)
    if live:
        owner = ((f"\n\n{history}" if history else "") +
                 f"\n\nKai's voice: {voice_lines(brain_root)}" +
                 f"\n\nHe says: {_one_line(text)}{_proof_hint(text)}")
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
                out.setdefault(p, honest(scrub(found[p])) if p in found else NO_ANSWER_LINE)
    return {p: out[p] for p in dict.fromkeys(projects)}


def broadcast(brain_root: Path, text: str, chain, today: date) -> dict[str, str]:
    """Everyone: seat at most 6, one batched call answers for all of them."""
    called = [m.project for m in managers.list_managers(brain_root, today)]
    seated = seat(brain_root, today, called, [])
    return say_many(brain_root, seated, text, chain, today)


# ---- walk-through: Kai asks the state of each project, one at a time ---------------


_BIG = re.compile(r"\b(app|platform|system|engine|pipeline|agent|dashboard|game|backend|"
                  r"full|multi|service)\b", re.I)


def ideas_path(brain_root: Path) -> Path:
    env = os.environ.get("KAI_IDEAS_FILE")
    return Path(env) if env else brain_root / "ideas.md"


def idea_size(text: str) -> str:
    """S, M or L, by code, from length and big words. A guess, not a promise."""
    n = len(text.split())
    if _BIG.search(text) and n > 12:
        return "L"
    return "S" if n <= 14 and not _BIG.search(text) else "M"


def _plain(note: str, project: str = "", **kw) -> dict:
    return {"picked": [project] if project else [], "answers": {}, "ranked": [], "actions": [],
            "note": note, **kw}


def _state_path(brain_root: Path, name: str) -> Path:
    env = os.environ.get("KAI_ROOM_LOG_DIR")
    return (Path(env) if env else brain_root / "kai") / name


SAVE_MAX_MIN = 30


def save_pending_load(brain_root: Path) -> dict | None:
    """The open "Save that? yes/no" ask: {"updates": [...], "quote", "source"}, or None."""
    try:
        d = json.loads(_state_path(brain_root, "pending-save.json").read_text(encoding="utf-8"))
        if datetime.fromisoformat(d["t"]) < _now() - timedelta(minutes=SAVE_MAX_MIN):
            return None
        return d if isinstance(d.get("updates"), list) and d["updates"] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_pending_set(brain_root: Path, d: dict | None) -> None:
    f = _state_path(brain_root, "pending-save.json")
    try:
        if d is None:
            f.unlink(missing_ok=True)
            return
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({**d, "t": _now().isoformat(timespec="seconds")}), encoding="utf-8")
    except OSError:
        pass


SCOPE_MIN, SCOPE_MAX = 3, 5


# ---- work projects: out of scope here, no model, no note text --------------------------------
_EEN_WORD = re.compile(r"\b(een|eagle[\s-]?eye)\b", re.I)
EEN_NOTE = "That is a work project. I stay out of work projects, so I will not discuss it here."


def _een_named(names: list[str], text: str) -> bool:
    """Safety block only: does the text name a work project? Whole words, dashes as spaces.
    It never picks a project for a model. It only keeps work text away from the models."""
    low = re.sub(r"[-_]+", " ", text.lower())
    return any(re.search(rf"(?<![a-z0-9]){re.escape(re.sub(r'[-_]+', ' ', n.lower()))}(?![a-z0-9])", low)
               for n in names)


def een_route(brain_root: Path, text: str) -> dict | None:
    """A question that names a work project (or EEN) gets one fixed line. No model call,
    and nothing from the work notes is read."""
    names = sorted(_een_names(brain_root))
    hit = bool(_EEN_WORD.search(text)) or _een_named(names, text) or \
        any(proj in names and re.search(rf"(?<![a-z0-9]){re.escape(a)}(?![a-z0-9])", text.lower())
            for a, proj in managers.aliases(brain_root).items())
    return _plain(EEN_NOTE) if hit else None


# ---- dates in a project's own note (not his message). The evening card uses this ----
_DATE_KEY = re.compile(
    r"(?:due|birthday|deadline)\b[^.\n]{0,40}?(\d{4}-\d{2}-\d{2})", re.I)


def date_passed(brain_root: Path, project: str, today: date) -> str:
    """The latest past date when every date for the project is behind us, else ""."""
    dates: list[date] = []
    try:
        m = managers.load_manager(brain_root, project, today)
        for d in m.deadlines:
            dates.append(date.fromisoformat(d[:10]))
    except (ValueError, OSError):
        pass
    try:
        note = "\n".join((brain_root / "projects" / f"{project}.md").read_text(
            errors="replace").splitlines()[:15])  # its own head, not later logs
        for mt in _DATE_KEY.finditer(note):
            try:
                dates.append(date.fromisoformat(mt.group(1)))
            except ValueError:
                pass
    except OSError:
        pass
    if dates and all(d < today for d in dates):
        return max(dates).isoformat()
    return ""


def opening(brain_root: Path, now: datetime | None = None, force: bool = False) -> dict:
    """Kai speaks first: the evening card (code only, no model). See evening.py."""
    from . import evening

    return evening.opening(brain_root, now, force)


# ---- inbox: what needs him, answers by text ---------------------------------------------------
_NUM_WORDS = {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six", 7: "Seven",
              8: "Eight", 9: "Nine", 10: "Ten"}
_VERB_PAST = {"merge": "Merged", "keep": "Kept", "approve": "Approved", "reject": "Rejected",
              "ship": "Shipped", "skip": "Skipped", "drop": "Dropped"}


def inbox_count_line(n: int) -> str:
    return f"{n} thing{'s' if n != 1 else ''} need{'s' if n == 1 else ''} you."


def inbox_voice(res: dict) -> str:
    """Kai's one-line reply for an inbox.answer result."""
    if not res.get("ok"):
        return str(res.get("message") or "That did not work.")
    item = res.get("item") or {}
    key = (item.get("answer") or "")
    label = (item.get("options") or {}).get(key)
    if item.get("kind") == "test":
        return "Logged. Thanks for testing."
    if item.get("kind") == "doubt" and not label:
        return "Noted. I use that."
    word = (label or key).strip().lower()
    return f"{_VERB_PAST.get(word, word.capitalize())}. Good call."


def inbox_cards(brain_root: Path) -> list[dict]:
    from . import inbox

    return [inbox.render_card(i) for i in inbox.pending(brain_root)]


def inbox_answer(brain_root: Path, item_id: str, choice: str, via: str = "room") -> dict:
    """{"ok","status","message"}: the shape the room and the CLI both use."""
    from . import inbox

    res = inbox.answer(brain_root, item_id, choice, via)
    return {"ok": bool(res["ok"]), "status": res["status"], "message": inbox_voice(res)}


def inbox_later(brain_root: Path, item_id: str, now: datetime | None = None) -> dict:
    """Snooze a small item's deadline by 24 h. A big item has no deadline and just stays."""
    from datetime import timedelta as _td

    from . import inbox

    t = now or _now()
    with inbox._lock(brain_root):
        item = inbox._state(brain_root).get(str(item_id).strip().lower())
        if item is None:
            return {"ok": False, "status": "unknown_id", "message": f"No inbox item {item_id}."}
        if item["status"] != "pending":
            return {"ok": False, "status": "already_answered",
                    "message": f"{item['id']} is {item['status']}, not pending."}
        if item.get("size") == "small":
            inbox._append(brain_root, {**item, "deadline": inbox._stamp(t + _td(hours=inbox.SMALL_DEADLINE_HOURS))})
            return {"ok": True, "status": "snoozed", "message": "Later, then. Back in 24 hours."}
    return {"ok": True, "status": "snoozed", "message": "Later, then. It stays in your inbox."}


def _inbox_label(item: dict) -> str:
    return f"{item['project']} {item['kind']}"


def inbox_ping_text(items: list[dict]) -> tuple[str, str]:
    """(title, body) for one batched notification."""
    projects = list(dict.fromkeys(i["project"] for i in items))
    title = f"Kai: {projects[0]}" if len(projects) == 1 else "Kai: inbox"
    labels = [_inbox_label(i) for i in items[:3]]
    more = len(items) - len(labels)
    n = len(items)
    head = f"{_NUM_WORDS.get(n, str(n))} thing{'s' if n != 1 else ''} need{'s' if n == 1 else ''} you: "
    return title, head + ", ".join(labels) + (f" and {more} more" if more > 0 else "") + "."


def inbox_ping(brain_root: Path, now: datetime, notify, is_room_open=None) -> list[str]:
    """Scheduler tick. Expire small doubts, then send ONE batched notification when the budget
    (3 a night, 18:00-04:00), the open room and the already-announced list allow. State is
    saved before the notification goes out. Returns the ids announced."""
    from . import inbox

    inbox.expire_due(brain_root, now)
    items = inbox.batch_for_ping(brain_root, now, is_room_open)
    if not items:
        return []
    ids = [i["id"] for i in items]
    if not inbox.register_ping(brain_root, now, is_room_open, item_ids=ids):
        return []
    title, body = inbox_ping_text(items)
    notify(title, body)
    return ids


@_logged("route")
def kai_route(brain_root: Path, text: str, chain, today: date, focus_hint: str = "") -> dict:
    """The one way into the room. The model router reads the message; code runs the items.
    focus_hint = the project whose chat he is in, if any ("it" means that project)."""
    from . import room_router

    return room_router.route(brain_root, text, chain, today, focus=focus_hint)
