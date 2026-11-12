"""Kai approval inbox: an append-only queue of questions Kai asks Suprasidh.

File: ~/brain/kai/inbox.jsonl (folder override: env KAI_INBOX_DIR). One JSON line per event;
the state of an item is its LAST row. Hobby projects only: EEN and freelance are refused.

Item fields: id, project, run, kind (approve|test|decide|doubt), size (small|big), question,
options ({"A": "merge", "B": "keep"}), default, deadline, created, status
(pending|answered|expired|cancelled), answer, answered_via (room|phone|system).
Times are naive local ISO strings (seconds). `root` is the brain folder (Path).

Public API (signatures are stable):
  add(root, project, kind, question, options=None, default=None, size=None, run=None,
      deadline=None, now=None) -> str          new pending item id; raises Refused
  pending(root) -> list[dict]                  pending items, oldest first
  get(root, id) -> dict | None                 current state of one item
  answer(root, id, choice, via, now=None) -> dict
        {"ok": bool, "status": "answered"|"already_answered"|"unknown_id"|"bad_option"|
         "cancelled", "message": str, "item": dict|None}. First answer wins (2nd = 409-style
        "already_answered"). Option key or option text matches; doubts also take free text.
        Writes an `answer` ledger row.
  cancel(root, id) -> dict                     same result shape; only pending items cancel
  expire_due(root, now=None) -> list[dict]     small doubts past deadline take their default
        (answered_via "system", ledger note); big items never auto-answer
  reopen(root, id) -> dict | None              answered/expired -> pending (used by record.undo)
  text_form(item) -> str                       "deck a1b2: Merge? A merge, B keep (default B)" < 280
  parse_reply(text) -> (id, choice) | None     "a1b2 A"
  render_card(item) -> dict                    plain dict for the room card
  ping_budget(root, now=None) -> int           unasked pings left tonight (0 outside 18:00-04:00)
  can_ping(root, now=None, is_room_open=None) -> bool
  batch_for_ping(root, now=None, is_room_open=None) -> list[dict]
        pending items not yet pinged, [] when no budget or the room is open
  register_ping(root, now=None, is_room_open=None, item_ids=()) -> bool
        count one ping (False = refused); item_ids marks items as pinged (batching)
Constants: MAX_PINGS_NIGHT=3, SMALL_DEADLINE_HOURS=24, KINDS, SIZES.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from . import managers, record

KINDS = ("approve", "test", "decide", "doubt")
SIZES = ("small", "big")
MAX_PINGS_NIGHT = 3
SMALL_DEADLINE_HOURS = 24
NIGHT_START, NIGHT_END = 18, 4  # local hours: 18:00 to 04:00
TEXT_MAX = 280
_FMT = "%Y-%m-%dT%H:%M:%S"


class Refused(Exception):
    """add() for an EEN or freelance project, or bad input."""


# ---- paths, file io ----------------------------------------------------------------
def inbox_dir(root: Path) -> Path:
    env = os.environ.get("KAI_INBOX_DIR")
    return Path(env) if env else Path(root) / "kai"


def inbox_path(root: Path) -> Path:
    return inbox_dir(root) / "inbox.jsonl"


@contextmanager
def _lock(root: Path):
    d = inbox_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    with open(d / ".inbox.lock", "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _rows(root: Path) -> list[dict]:
    out: list[dict] = []
    try:
        for ln in inbox_path(root).read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if isinstance(d, dict) and d.get("id"):
                out.append(d)
    except OSError:
        pass
    return out


def _state(root: Path) -> dict[str, dict]:
    st: dict[str, dict] = {}
    for r in _rows(root):
        st[r["id"]] = r
    return st


def _append(root: Path, item: dict) -> None:
    p = inbox_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(item, ensure_ascii=False) + "\n")


def _now(now: datetime | None) -> datetime:
    return now or datetime.now()


def _stamp(d: datetime) -> str:
    return d.strftime(_FMT)


def _parse(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s) if s else None
    except ValueError:
        return None


# ---- queue ---------------------------------------------------------------------------
def add(root: Path, project: str, kind: str, question: str, options: dict | None = None,
        default: str | None = None, size: str | None = None, run: str | None = None,
        deadline: str | datetime | None = None, now: datetime | None = None) -> str:
    """Queue one question. approve/test/decide are always big; a doubt is small unless
    size="big". Small items get a 24 h deadline, big items none (an explicit deadline is kept)."""
    if kind not in KINDS:
        raise Refused(f"unknown kind: {kind}")
    if not question or not question.strip():
        raise Refused("empty question")
    if managers.is_een(root, project) or project in managers.FREELANCE:
        raise Refused(f"{project} is a work or freelance project. The inbox is for hobby projects.")
    if size not in (None, *SIZES):
        raise Refused(f"unknown size: {size}")
    size = "small" if kind == "doubt" and size != "big" else "big"
    opts = {str(k).upper(): str(v) for k, v in (options or {}).items()}
    dflt = default.upper() if default and default.upper() in opts else (default if kind == "doubt" else None)
    if default and dflt is None:
        raise Refused(f"default {default} is not an option")
    t = _now(now)
    if isinstance(deadline, datetime):
        deadline = _stamp(deadline)
    if deadline is None and size == "small":
        deadline = _stamp(t + timedelta(hours=SMALL_DEADLINE_HOURS))
    with _lock(root):
        st = _state(root)
        n = 4
        while True:
            iid = uuid.uuid4().hex[:n]
            if iid not in st:
                break
            n = min(n + 1, 12)
        _append(root, {"id": iid, "project": project, "run": run, "kind": kind, "size": size,
                       "question": question.strip(), "options": opts, "default": dflt,
                       "deadline": deadline, "created": _stamp(t), "status": "pending",
                       "answer": None, "answered_via": None})
    return iid


def get(root: Path, item_id: str) -> dict | None:
    return _state(root).get(str(item_id).strip().lower())


def pending(root: Path) -> list[dict]:
    return sorted((i for i in _state(root).values() if i.get("status") == "pending"),
                  key=lambda i: i.get("created") or "")


def _resolve(item: dict, choice: str) -> str | None:
    """Option key for a choice (key or option text, case-insensitive); a doubt keeps free text."""
    c = (choice or "").strip()
    if not c:
        return None
    opts = item.get("options") or {}
    if c.upper() in opts:
        return c.upper()
    for k, v in opts.items():
        if v.strip().lower() == c.lower():
            return k
    return c if item.get("kind") == "doubt" else None


def _res(ok: bool, status: str, message: str, item: dict | None) -> dict:
    return {"ok": ok, "status": status, "message": message, "item": item}


def _ledger(root: Path, item: dict, choice: str, via: str, auto: bool = False) -> None:
    opts = item.get("options") or {}
    shown = f"{choice}: {opts[choice]}" if choice in opts else choice
    note = " (auto: default at deadline, undo to reopen)" if auto else ""
    record.log_event(root, "answer", item.get("project"),
                     f"{item['question']} -> {shown}{note}", via, item=item["id"], choice=choice)


def answer(root: Path, item_id: str, choice: str, via: str, now: datetime | None = None) -> dict:
    """First answer wins. A second one gets status "already_answered" (a 409)."""
    with _lock(root):
        item = _state(root).get(str(item_id).strip().lower())
        if item is None:
            return _res(False, "unknown_id", f"No inbox item {item_id}.", None)
        if item["status"] == "cancelled":
            return _res(False, "cancelled", f"{item['id']} was cancelled.", item)
        if item["status"] != "pending":
            who = item.get("answered_via") or "someone"
            return _res(False, "already_answered",
                        f"{item['id']} already answered ({item.get('answer')}, via {who}).", item)
        key = _resolve(item, choice)
        if key is None:
            opts = ", ".join(item.get("options") or {}) or "none"
            return _res(False, "bad_option", f"{choice!r} is not an option for {item['id']} ({opts}).", item)
        new = {**item, "status": "answered", "answer": key, "answered_via": via,
               "answered_at": _stamp(_now(now))}
        _append(root, new)
    _ledger(root, new, key, via)
    return _res(True, "answered", f"{new['id']}: {key}.", new)


def cancel(root: Path, item_id: str) -> dict:
    with _lock(root):
        item = _state(root).get(str(item_id).strip().lower())
        if item is None:
            return _res(False, "unknown_id", f"No inbox item {item_id}.", None)
        if item["status"] != "pending":
            return _res(False, item["status"], f"{item['id']} is {item['status']}, not pending.", item)
        new = {**item, "status": "cancelled"}
        _append(root, new)
    return _res(True, "cancelled", f"{new['id']} cancelled.", new)


def expire_due(root: Path, now: datetime | None = None) -> list[dict]:
    """Past-deadline SMALL items: take the default (answered_via "system", ledger row so it can
    be undone); with no default they become "expired". Big items never auto-answer."""
    t = _now(now)
    done: list[dict] = []
    with _lock(root):
        for item in pending(root):
            dl = _parse(item.get("deadline"))
            if item.get("size") != "small" or dl is None or dl > t:
                continue
            d = item.get("default")
            if d:
                new = {**item, "status": "answered", "answer": d, "answered_via": "system",
                       "answered_at": _stamp(t)}
            else:
                new = {**item, "status": "expired"}
            _append(root, new)
            done.append(new)
    for new in done:
        if new["status"] == "answered":
            _ledger(root, new, new["answer"], "system", auto=True)
    return done


def reopen(root: Path, item_id: str) -> dict | None:
    """Answered/expired -> pending again, deadline cleared so it does not auto-answer a 2nd time."""
    with _lock(root):
        item = _state(root).get(str(item_id).strip().lower())
        if item is None or item["status"] not in ("answered", "expired"):
            return None
        new = {**item, "status": "pending", "answer": None, "answered_via": None,
               "answered_at": None, "deadline": None}
        _append(root, new)
    return new


# ---- text and card ---------------------------------------------------------------------
def text_form(item: dict) -> str:
    """One line for SMS or push, under 280 chars: `deck a1b2: Merge? A merge, B keep (default B)`."""
    opts = item.get("options") or {}
    head = f"{item['project']} {item['id']}: "
    if opts:
        tail = " " + ", ".join(f"{k} {v}" for k, v in opts.items())
        if item.get("default"):
            tail += f" (default {item['default']})"
    else:
        tail = f" (reply {item['id']} <text>)"
    q = " ".join(str(item["question"]).split())
    room = TEXT_MAX - len(head) - len(tail)
    if len(q) > room:
        q = q[:max(room - 3, 1)].rstrip() + "..."
    return (head + q + tail)[:TEXT_MAX]


_REPLY = re.compile(r"^\s*([0-9a-f]{4,12})\s+(.+?)\s*$", re.I | re.S)


def parse_reply(text: str) -> tuple[str, str] | None:
    m = _REPLY.match(text or "")
    return (m.group(1).lower(), m.group(2)) if m else None


def render_card(item: dict) -> dict:
    opts = item.get("options") or {}
    return {"id": item["id"], "project": item["project"], "kind": item["kind"],
            "size": item["size"], "question": item["question"], "default": item.get("default"),
            "deadline": item.get("deadline"), "run": item.get("run"),
            "buttons": [{"key": k, "label": v, "default": k == item.get("default")}
                        for k, v in opts.items()],
            "free_text": item["kind"] == "doubt", "later": True}


# ---- ping budget -------------------------------------------------------------------------
def _night(now: datetime) -> str | None:
    """Night id (its evening's date) when now is inside 18:00-04:00, else None."""
    if now.hour >= NIGHT_START:
        return now.date().isoformat()
    if now.hour < NIGHT_END:
        return (now.date() - timedelta(days=1)).isoformat()
    return None


def _ping_file(root: Path) -> Path:
    return inbox_dir(root) / "pings.json"


def _ping_state(root: Path, night: str) -> dict:
    try:
        d = json.loads(_ping_file(root).read_text(encoding="utf-8"))
        if d.get("night") == night:
            d.setdefault("pinged", [])
            return d
        return {"night": night, "count": 0, "pinged": []}
    except (OSError, ValueError, AttributeError):
        return {"night": night, "count": 0, "pinged": []}


def ping_budget(root: Path, now: datetime | None = None) -> int:
    n = _night(_now(now))
    if n is None:
        return 0
    return max(MAX_PINGS_NIGHT - int(_ping_state(root, n)["count"]), 0)


def can_ping(root: Path, now: datetime | None = None,
             is_room_open: Callable[[], bool] | None = None) -> bool:
    if is_room_open is not None and is_room_open():
        return False
    return ping_budget(root, now) > 0


def batch_for_ping(root: Path, now: datetime | None = None,
                   is_room_open: Callable[[], bool] | None = None) -> list[dict]:
    """One ping covers all pending items it has not announced yet."""
    t = _now(now)
    if not can_ping(root, t, is_room_open):
        return []
    done = set(_ping_state(root, _night(t))["pinged"])
    return [i for i in pending(root) if i["id"] not in done]


def register_ping(root: Path, now: datetime | None = None,
                  is_room_open: Callable[[], bool] | None = None,
                  item_ids=()) -> bool:
    """Count one ping. False (nothing counted) when over budget, outside the night window,
    or the room is open."""
    t = _now(now)
    with _lock(root):
        if not can_ping(root, t, is_room_open):
            return False
        st = _ping_state(root, _night(t))
        st["count"] += 1
        st["pinged"] = sorted(set(st["pinged"]) | {str(i) for i in item_ids})
        f = _ping_file(root)
        tmp = f.with_name(f.name + ".tmp")
        tmp.write_text(json.dumps(st), encoding="utf-8")
        os.replace(tmp, f)
    return True
