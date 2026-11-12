"""Kai speaks first: the evening card (module 7). Code only, 0 model calls.

One card when he opens the room on a weekday evening: greeting, last night, 3 ranked picks
with a 10-minute first step, the inbox count, one stale project (graveyard minute).
Weekends get a short card with no graveyard. A weekday before 18:00 gets a short greeting.

Files (all under ~/brain/kai, env overrides for tests):
  evening.json   KAI_EVENING_STATE   {shown, opened, nudged, stale:{project,t,answered}}
  schedule.json  KAI_SCHEDULE_FILE   {nudge_enabled, nudge_start, nudge_end, evening_from}
  KAI_NOW        fake clock (ISO local time) for tests and live checks

Public API:
  opening(root, now=None, force=False) -> dict   the card; show=False when already shown
  route(root, text, today) -> dict | None         "what's tonight" and the stale-project buttons
  is_evening_turn(root, text, today) -> bool      True when route() would take this line
  nudge(root, now=None, notify=None, is_room_open=None) -> bool   one ping, shares the inbox budget
  next_step(note_lines) -> str                    first step from the note's "Next 3" block, or ""
Nothing is invented: every pick step comes from the notes. Nothing is deleted: Kill closes."""
from __future__ import annotations

import fcntl
import json
import os
import re
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Callable

from . import inbox, kai_actions, managers, meeting, radar, record

CHOICES = ["Revive", "Park", "Done", "Kill"]
_WORD = {"revive": "active", "park": "stale", "done": "done", "kill": "closed"}
PICKS = 3
STEP_CHARS = 90
STALE_REPLY_HOURS = 12
DEFAULT_SCHEDULE = {"nudge_enabled": True, "nudge_start": "21:00", "nudge_end": "23:30",
                    "evening_from": "18:00"}
NO_STEP = "No next step in my notes, want to define one?"

_GREET = {
    "weekday-evening": [
        "Evening, Suprasidh. The projects held a meeting without you.",
        "Suprasidh. Your shift starts now, so I made a list.",
        "Evening, Suprasidh. I touched nothing while you were gone. Someone had to be responsible.",
        "Welcome back, Suprasidh. The list is short. Try to keep it that way.",
        "Evening, Suprasidh. Same chaos as last night, but sorted.",
        "Suprasidh. You came, I counted, here is the plan.",
    ],
    "weekday-day": [
        "Early, Suprasidh. Tonight's list, ahead of time.",
        "Daytime visit, Suprasidh. The picks are ready anyway.",
        "Suprasidh. Not night yet, but the list does not mind.",
    ],
    "weekend": [
        "{day}, Suprasidh. Short card, no graveyard. You earned it.",
        "{day}, Suprasidh. Three picks and no guilt.",
        "{day} night, Suprasidh. Pick one thing, or none. I do not judge. Much.",
    ],
}


# ---- clock, files, state -----------------------------------------------------------------
def now() -> datetime:
    env = os.environ.get("KAI_NOW")
    try:
        return datetime.fromisoformat(env) if env else datetime.now()
    except ValueError:
        return datetime.now()


def _kai(root: Path) -> Path:
    return Path(root) / "kai"


def state_path(root: Path) -> Path:
    env = os.environ.get("KAI_EVENING_STATE")
    return Path(env) if env else _kai(root) / "evening.json"


def schedule_path(root: Path) -> Path:
    env = os.environ.get("KAI_SCHEDULE_FILE")
    return Path(env) if env else _kai(root) / "schedule.json"


def load_schedule(root: Path) -> dict:
    """Defaults merged with the file. A missing file is created with the defaults."""
    p = schedule_path(root)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            d = {}
    except (OSError, ValueError):
        d = {}
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(DEFAULT_SCHEDULE, indent=1), encoding="utf-8")
        except OSError:
            pass
    return {**DEFAULT_SCHEDULE, **d}


def _hm(text: str, fallback: str) -> time:
    for s in (text, fallback):
        try:
            h, m = str(s).split(":")
            return time(int(h), int(m))
        except (ValueError, TypeError):
            continue
    return time(0, 0)


@contextmanager
def _lock(root: Path):
    p = state_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p.with_name(p.name + ".lock"), "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def load_state(root: Path) -> dict:
    try:
        d = json.loads(state_path(root).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(root: Path, st: dict) -> None:
    p = state_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(st, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)


# ---- which evening is it -------------------------------------------------------------------
def evening_day(t: datetime) -> date:
    """The evening a time belongs to: 00:00 to 03:59 still counts as the evening before."""
    return t.date() - timedelta(days=1) if t.hour < 4 else t.date()


def phase(root: Path, t: datetime) -> str:
    start = _hm(load_schedule(root)["evening_from"], "18:00")
    return "day" if time(4, 0) <= t.time() < start else "eve"


def variant(root: Path, t: datetime) -> str:
    if evening_day(t).weekday() >= 5:
        return "weekend"
    return "weekday-day" if phase(root, t) == "day" else "weekday-evening"


def _shown_key(root: Path, t: datetime) -> str:
    return f"{evening_day(t).isoformat()}:{phase(root, t)}"


# ---- text helpers ----------------------------------------------------------------------------
def _plain(s: str) -> str:
    s = re.sub(r"~~.*?~~", "", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = s.replace("`", "").replace("**", "")
    s = re.sub(r"\s*[—–]\s*", ", ", s).replace("→", " to ").replace("->", " to ")
    s = re.sub(r"^\(\s*user\s*\)\s*:?\s*", "", s.strip(), flags=re.I)
    s = re.sub(r"\s*\([^()]{20,}\)", "", s)
    s = re.sub(r"\bhis\b", "your", s)
    s = re.sub(r"\bhim\b", "you", s)
    return re.sub(r"\s+", " ", s).strip(" ,;:")


def _clip(s: str, n: int) -> str:
    if len(s) <= n:
        return s
    return s[:n].rsplit(" ", 1)[0].rstrip(" ,;:-") + "..."


_IRREGULAR = {"does": "do", "goes": "go", "has": "have", "undoes": "undo"}
_SUBJECT = re.compile(r"^(?:user|suprasidh)\s+", re.I)
_NEEDS_TO = re.compile(r"^(?:needs?|has|have)\s+to\s+", re.I)


def _imperative(step: str) -> str:
    """Third-person note line to a command: "User flips X" -> "Flip X". Code only."""
    s = _SUBJECT.sub("", step.strip(), count=1)
    if s == step.strip():
        return step
    s = _NEEDS_TO.sub("", s, count=1)
    word, _, rest = s.partition(" ")
    low = word.lower()
    if low in _IRREGULAR:
        word = _IRREGULAR[low]
    elif low.endswith("s") and not low.endswith(("ss", "us", "is")) and len(low) > 2:
        word = word[:-2] if re.search(r"(?:ss|sh|ch|x|z)es$", low) else word[:-1]
    return (word[:1].upper() + word[1:] + (" " + rest if rest else "")).strip()


def _sentence(s: str) -> str:
    return re.split(r"(?<=[.!?])\s+(?=[A-Z(])", s)[0].rstrip(".")


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


# ---- note parsing ------------------------------------------------------------------------------
def _lines(root: Path, project: str) -> list[str]:
    try:
        return (Path(root) / "projects" / f"{project}.md").read_text(errors="replace").splitlines()
    except OSError:
        return []


_NEXT_HDR = re.compile(r"^[#>\s]*\**\s*(?:blocked on\s*/\s*)?next\s*3\b", re.I)
_NEXT_STRIP = re.compile(r"^[#>\s]*\**[^:\n]*?next\s*3[^:\n]*:?\**:?\s*", re.I)
_ITEM = re.compile(r"(?:^|\s)\(?(\d)[.)]\)?\s+(.+?)(?=\s\(?\d[.)]\)?\s|\Z)", re.S)


def next_step(lines: list[str]) -> str:
    """The first open item of the note's LAST "Next 3 actions" block, in plain words, or ""."""
    idx = None
    for i, ln in enumerate(lines):
        if _NEXT_HDR.match(ln):
            idx = i
    if idx is None:
        return ""
    parts = [_NEXT_STRIP.sub("", lines[idx], count=1)]
    for ln in lines[idx + 1: idx + 9]:
        if ln.lstrip().startswith("#"):
            break
        if not ln.strip():
            if " ".join(parts).strip():
                break
            continue
        parts.append(ln.strip())
    blob = " ".join(p for p in parts if p).strip()
    items = [t.strip() for _, t in _ITEM.findall(blob)]
    pick = next((t for t in items if t and not t.startswith("~~")), "")
    if not items and blob and not re.search(r"not set yet|^none\b|^nothing\b", blob, re.I):
        pick = blob
    if not pick:
        return ""
    step = _sentence(_plain(pick))
    step = re.sub(r"^[A-Z][A-Za-z ]{2,24}:\s+(?=\S)", "", step)  # "Publication track: get ..."
    for sep in ("; ", " + "):
        head = step.split(sep)[0]
        if len(head) >= 25:
            step = head
    return _clip(_imperative(step.rstrip(".")), STEP_CHARS)


def _field(lines: list[str], name: str) -> str:
    for ln in lines[:25]:
        m = re.match(rf"^\**{name}\b\**\s*:\**\s*(.*)", ln, re.I)
        if m:
            return m.group(1).strip()
    return ""


_TEST_WAIT = re.compile(r"(?:awaiting|waiting (?:on|for))\b.{0,30}\b(?:user|his|you)|user-witnessed|"
                        r"smoke[- ]test|hand-?test|live (?:guitar |mic )?test", re.I)


def _blocked_text(lines: list[str]) -> str:
    idx = None
    for i, ln in enumerate(lines):
        if re.match(r"^[#>\s]*\**\s*blocked on\b", ln, re.I):
            idx = i
    if idx is None:
        return ""
    first = re.sub(r"^[#>\s]*\**\s*blocked on[^:\n]*:?\**:?\s*", "", lines[idx], flags=re.I)
    body = [first] + [x for x in lines[idx + 1: idx + 4] if not x.lstrip().startswith("#")]
    return " ".join(body).strip()


def _blocked_on_him(lines: list[str]) -> bool:
    text = _blocked_text(lines).lower()
    if not text or re.match(r"(nothing|none|no active|n/a)", text):
        return False
    return bool(re.search(r"\b(user|suprasidh|him|you|your|human)\b", text))


_BY_CHOICE = re.compile(r"\b(paused|parked|on hold|deferred|deliberate\w*|by choice|shelved)\b", re.I)
_DEAD = re.compile(r"^(?:freelance|done|dropped|complete\w*|closed|killed|abandon\w*)\b|"
                   r"\b(?:dropped|abandoned|killed)\b", re.I)


def _touch(root: Path, m: managers.Manager, lines: list[str]) -> date | None:
    ds = [m.last_contact] if m.last_contact else []
    mt = re.match(r"(\d{4}-\d{2}-\d{2})", _field(lines, "last touched"))
    if mt:
        try:
            ds.append(date.fromisoformat(mt.group(1)))
        except ValueError:
            pass
    return max(ds) if ds else managers.last_touch(root, m.project)


# ---- candidates and picks -------------------------------------------------------------------------
def _eligible(root: Path, today: date) -> tuple[dict[str, dict], list[tuple[str, str]]]:
    """({project: info} that may be picked or graveyarded, [(project, passed date)]).
    Out: work, freelance, done, dropped, stale-by-choice, folder and marker notes."""
    live = set(radar._live(root, today))
    out: dict[str, dict] = {}
    passed: list[tuple[str, str]] = []
    for m in managers.list_managers(root, today):
        p = m.project
        if p not in live or m.band in ("hard_completed", "completed"):
            continue
        lines = _lines(root, p)
        status = _field(lines, "status")
        if _DEAD.search(status[:80]) or _BY_CHOICE.search(status[:120]):
            continue
        if (d := meeting.date_passed(root, p, today)):
            passed.append((p, d))
            continue
        out[p] = {"manager": m, "lines": lines, "touch": _touch(root, m, lines)}
    return out, passed


def _rank(root: Path, today: date, info: dict[str, dict]) -> list[dict]:
    first_date: dict[str, dict] = {}
    for i in radar.dated_items(root, today):
        first_date.setdefault(i["project"], i)
    waiting = {w["project"]: w["text"] for w in radar.waiting_items(root, today)}
    rows = []
    for p, d in info.items():
        score, reason, why = 0.0, "", ""
        if p in first_date:
            it = first_date[p]
            days = (date.fromisoformat(it["date"]) - today).days
            if days <= 3:
                score += 1000 - 100 * days + (300 if re.search(r"exam", it["text"], re.I) else 0)
            elif days <= 14:
                score += 500 - 20 * days
            else:
                score += 100
            reason = f"{_plain(it['text']) or 'deadline'} {radar.days_phrase(it['date'], today)} ({it['date']})"
            why = "dated"
        waits_test = p in waiting and bool(re.search(r"test", waiting[p], re.I))
        head = _field(d["lines"], "status") + " " + _blocked_text(d["lines"])
        if not waits_test and _TEST_WAIT.search(head):
            waits_test = True
            waiting.setdefault(p, head)
        if p in waiting:
            score += 300
            if not reason:
                reason = "a test is waiting on you" if re.search(r"test", waiting[p], re.I) \
                    else "something is waiting on you"
                why = "test" if "test" in reason else "waiting"
        blocked = _blocked_on_him(d["lines"])
        if blocked:
            score += 150
            if not reason:
                reason, why = "blocked on you", "blocked"
        days_idle = (today - d["touch"]).days if d["touch"] else 0
        score += min(days_idle, 90) / 3
        if not reason:
            reason = f"untouched for {days_idle} days" if days_idle >= 7 else "still warm, last touched " + \
                ("today" if days_idle == 0 else f"{days_idle} days ago")
            why = "touch"
            if d["manager"].band == "stale":
                score -= 60
        step = next_step(d["lines"])
        n = len(step.split())
        score += (20 if n <= 15 else 10) if step else -20
        rows.append({"project": p, "reason": reason, "why": why, "step": step, "test": waits_test,
                     "score": round(score, 1)})
    rows.sort(key=lambda r: (-r["score"], r["project"]))
    return rows


_NOT_HOBBY = {"opencode-portfolio", "opencode-projects", "coding-projects", "brain",
              "claude-code-setup", "usage", "markers"}
_TRACKER_HDR = re.compile(r"\b(?:tracker|marker)s?\b", re.I)


def _hobby(root: Path, p: str, d: dict) -> bool:
    """False for tracker, folder-marker and portfolio notes, freelance and closed projects."""
    if p in _NOT_HOBBY or d["manager"].band in ("hard_completed", "freelance"):
        return False
    if managers.freelance_state(p) or p in managers.folder_notes(root):
        return False
    return not _TRACKER_HDR.search(managers._note_header("\n".join(d["lines"])))


def _graveyard(root: Path, today: date, info: dict[str, dict], skip: set[str]) -> dict | None:
    stale = [(d["touch"] or date.min, p) for p, d in info.items()
             if d["manager"].band == "stale" and p not in skip and _hobby(root, p, d)]
    if not stale:
        return None
    t, p = min(stale)
    about = _clip(_sentence(_plain(managers.about(root, p))), 110)
    days = (today - t).days if t != date.min else None
    return {"project": p, "since": t.isoformat() if t != date.min else "", "days": days, "about": about}


# ---- last night ----------------------------------------------------------------------------------------
_KIND_PHRASE = {"decision": "logged a decision on {p}", "deadline": "set a date on {p}",
                "idea": "saved an idea for {p}", "answer": "answered a {p} question"}
_BAND_WORD = {"hard_completed": "closed", "completed": "done"}


def last_night(root: Path, day: date) -> str:
    """One line for the window 18:00 the evening before `day` to 06:00 of `day`, or ""."""
    start = datetime.combine(day - timedelta(days=1), time(18))
    end = datetime.combine(day, time(6))
    een = meeting._een_names(root)
    marks: list[tuple[str, str]] = []  # (project, phrase)
    for r in record.read_ledger(root):
        try:
            t = datetime.fromisoformat(str(r.get("t")))
        except ValueError:
            continue
        p = r.get("project")
        if not (start <= t < end) or r.get("undone") or not p or p in een:
            continue
        kind = r.get("kind")
        if kind == "state":
            band = next((c.get("new") for c in r.get("changes", []) if c.get("field") == "band"), None)
            phrase = f"marked {p} {_BAND_WORD.get(band, band)}" if band else f"updated {p}"
        elif kind in _KIND_PHRASE:
            phrase = _KIND_PHRASE[kind].format(p=p)
        else:
            continue
        marks.append((p, phrase))
    named = {p for p, _ in marks}
    talked: list[str] = []
    for d in (day - timedelta(days=1), day):
        try:
            rows = (meeting._log_dir() / f"{d.isoformat()}.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for ln in rows:
            try:
                r = json.loads(ln)
                t = datetime.fromisoformat(str(r["t"]))
            except (ValueError, KeyError):
                continue
            if not (start <= t < end):
                continue
            projs: list = []
            pr = r.get("project")
            projs += pr if isinstance(pr, list) else [pr]
            rep = r.get("reply")
            if isinstance(rep, str) and rep.lstrip().startswith("{"):
                try:
                    projs += json.loads(rep).get("picked") or []
                except (ValueError, AttributeError):
                    pass
            blob = (str(r.get("user")) + str(rep)).lower()
            if any(e.lower() in blob for e in een):
                continue
            for p in projs:
                if isinstance(p, str) and p and p not in een and p not in named and p not in talked:
                    talked.append(p)
    phrases = list(dict.fromkeys(ph for _, ph in marks))[:2] + [f"talked about {p}" for p in talked[:2]]
    phrases = phrases[:3]
    return f"Last night: you {_join(phrases)}." if phrases else ""


# ---- the card --------------------------------------------------------------------------------------------
def _greeting(root: Path, t: datetime) -> str:
    v = variant(root, t)
    pool = _GREET[v]
    day = evening_day(t)
    return pool[day.toordinal() % len(pool)].format(day=day.strftime("%A"))


def _pick_line(i: int, r: dict) -> str:
    tail = f"10 min: {r['step']}{'' if r['step'].endswith('.') else '.'}" if r["step"] else NO_STEP
    return f"{i}. {r['project']}: {r['reason']}. {tail}"


def build(root: Path, t: datetime) -> dict:
    """The card for time t. Reads files, writes nothing."""
    root = Path(root)
    today, v = evening_day(t), variant(root, t)
    info, passed = _eligible(root, today)
    ranked = _rank(root, today, info)
    picks = ranked[:PICKS]
    weekend = v == "weekend"
    grave = None if weekend else _graveyard(root, today, info, {r["project"] for r in picks})
    lines = [_greeting(root, t)]
    last = "" if weekend else last_night(root, today)
    if last:
        lines.append(last)
    if picks:
        lines.append("Tonight:")
        lines += [_pick_line(i, r) for i, r in enumerate(picks, 1)]
    else:
        lines.append("Nothing ranks tonight. Tell me what you want to do.")
    for p, d in passed[:2]:
        lines.append(f"{p}: its date ({d}) passed. Close it?")
    n = len(inbox.pending(root))
    if n:
        lines.append(f"{meeting.inbox_count_line(n)} The cards are below.")
    choices: list[str] = []
    if grave:
        age = f"untouched {grave['days']} days, since {grave['since']}" if grave["days"] is not None \
            else "no touch date on file"
        about = f" {grave['about']}." if grave["about"] else ""
        lines.append(f"Graveyard minute: {grave['project']}, {age}.{about} Revive, park, done or kill?")
        choices = list(CHOICES)
    return {"variant": v, "text": "\n".join(lines), "picks": picks, "stale": (grave or {}).get("project", ""),
            "choices": choices, "inbox_count": n, "passed": [p for p, _ in passed],
            "inbox": [inbox.render_card(i) for i in inbox.pending(root)]}


def _empty(v: str) -> dict:
    return {"show": False, "variant": v, "text": "", "picks": [], "stale": "", "choices": [],
            "inbox_count": 0, "passed": [], "inbox": []}


def opening(root: Path, t: datetime | None = None, force: bool = False) -> dict:
    """The card, once per evening phase. Every call stamps "opened today" (for the nudge).
    force=True always returns the card and never uses up the evening's one showing."""
    root, t = Path(root), t or now()
    key = _shown_key(root, t)
    # Only the evening card (18:00 on) and the weekend card use up their slot. A weekday
    # daytime card is the short greeting and can show again.
    spends = not force and (phase(root, t) == "eve" or variant(root, t) == "weekend")
    with _lock(root):
        st = load_state(root)
        st["opened"] = t.date().isoformat()
        if spends and st.get("shown") == key:
            save_state(root, st)
            return _empty(variant(root, t))
        card = build(root, t)
        if spends:
            st["shown"] = key
        prev = st.get("stale") or {}
        if card["stale"]:
            if force and prev.get("project") == card["stale"] and not prev.get("answered"):
                pass  # keep the original offer time
            else:
                st["stale"] = {"project": card["stale"], "t": t.isoformat(timespec="seconds"), "answered": False}
        elif not force:
            st.pop("stale", None)
        save_state(root, st)
    return {"show": True, **card}


# ---- explicit ask and the stale-project buttons ---------------------------------------------------------
_TONIGHT = re.compile(
    r"^\W*(?:kai\W+)?(?:so\W+)?(?:what(?:'s|s| is)\s+(?:on\s+)?tonight|tonight|"
    r"(?:show\s+(?:me\s+)?)?(?:the\s+)?tonight(?:'s)?\s+(?:picks|list|card)|my\s+picks)\W*$", re.I)
_BUTTON = re.compile(r"^\W*(revive|park|done|kill)\W*$", re.I)


def _open_stale(root: Path, t: datetime) -> dict | None:
    s = load_state(root).get("stale") or {}
    try:
        age = t - datetime.fromisoformat(s["t"])
    except (KeyError, ValueError, TypeError):
        return None
    if s.get("answered") or not s.get("project") or age > timedelta(hours=STALE_REPLY_HOURS):
        return None
    return s


def is_evening_turn(root: Path, text: str, today: date) -> bool:
    t = meeting._one_line(text)
    if _TONIGHT.match(t):
        return True
    return bool(_BUTTON.match(t)) and meeting.walk_load(root) is None and _open_stale(root, now()) is not None


def _apply_button(root: Path, project: str, word: str, today: date) -> dict:
    status = _WORD[word]
    res = kai_actions.run_actions(root, [(project, status)], today)
    if not res[0]["ok"]:
        return {"ok": False, "message": res[0]["message"]}
    note = {"active": f"active ({today.isoformat()}), revived from the evening card",
            "stale": f"stale, parked on purpose ({today.isoformat()})",
            "done": f"done ({today.isoformat()})",
            "closed": f"killed ({today.isoformat()}), notes kept"}[status]
    try:
        record.record(root, [{"kind": "state", "project": project, "status": status, "text": "",
                              "status_text": note}], f"Kai's evening card: {word} {project}", "room", today)
    except record.Refused as exc:
        return {"ok": False, "message": str(exc)}
    say = {"revive": f"{project} is active again. Do not make me regret this.",
           "park": f"Parked {project} on purpose. I stop asking about it.",
           "done": f"{project} is done. Good run.",
           "kill": f"{project} is killed. Closed, with the notes kept. Nothing deleted."}[word]
    return {"ok": True, "message": say}


def route(root: Path, text: str, today: date) -> dict | None:
    """kai_route-shaped dict, or None when the line is not for the evening card."""
    root, t = Path(root), meeting._one_line(text)
    base = {"picked": [], "answers": {}, "ranked": [], "actions": [], "inbox": [], "choices": []}
    if _TONIGHT.match(t):
        card = opening(root, now(), force=True)
        return {**base, "note": card["text"], "choices": card["choices"]}
    m = _BUTTON.match(t)
    if not m or meeting.walk_load(root) is not None:
        return None
    stale = _open_stale(root, now())
    if not stale:
        return None
    word = m.group(1).lower()
    r = _apply_button(root, stale["project"], word, today)
    if r["ok"]:
        with _lock(root):
            st = load_state(root)
            if (st.get("stale") or {}).get("project") == stale["project"]:
                st["stale"]["answered"] = True
                save_state(root, st)
        return {**base, "note": r["message"]}
    return {**base, "note": f"{r['message']} Say skip, or pick another word.", "choices": list(CHOICES)}


# ---- the nudge ---------------------------------------------------------------------------------------------------
def _opened_today(root: Path, t: datetime) -> bool:
    if load_state(root).get("opened") == t.date().isoformat():
        return True
    try:
        return (meeting._log_dir() / f"{t.date().isoformat()}.jsonl").stat().st_size > 0
    except OSError:
        return False


def nudge_text(root: Path, picks: list[dict], pending_n: int) -> tuple[str, str]:
    n = len(picks)
    body = f"{meeting._NUM_WORDS.get(n, str(n))} pick{'s' if n != 1 else ''} ready."
    test = next((r for r in picks if r.get("test")), None)
    body += f" {test['project'].capitalize()} test is waiting." if test else f" Top one: {picks[0]['project']}."
    if pending_n:
        body += f" {meeting.inbox_count_line(pending_n)}"
    return "Kai: tonight", body


def nudge(root: Path, t: datetime | None = None, notify: Callable[[str, str], None] | None = None,
          is_room_open: Callable[[], bool] | None = None) -> bool:
    """On a weekday in the allowed window, when he has not opened the room today: ONE ping
    "Kai: tonight". It spends one ping of the inbox budget (3 a night, none while the room is
    open) and carries any inbox items not yet announced. Never raises for a quiet tick."""
    root, t = Path(root), t or now()
    sch = load_schedule(root)
    if not sch["nudge_enabled"] or t.weekday() >= 5:
        return False
    if not (_hm(sch["nudge_start"], "21:00") <= t.time() <= _hm(sch["nudge_end"], "23:30")):
        return False
    if _opened_today(root, t) or load_state(root).get("nudged") == t.date().isoformat():
        return False
    if not inbox.can_ping(root, t, is_room_open):
        return False
    picks = build(root, t)["picks"]
    if not picks:
        return False
    items = inbox.batch_for_ping(root, t, is_room_open)
    if not inbox.register_ping(root, t, is_room_open, item_ids=[i["id"] for i in items]):
        return False
    with _lock(root):
        st = load_state(root)
        st["nudged"] = t.date().isoformat()
        save_state(root, st)
    title, body = nudge_text(root, picks, len(items))
    (notify or _default_notify)(title, body)
    return True


def _default_notify(title: str, body: str) -> None:
    from . import digest

    digest.send_notification(title, body)
