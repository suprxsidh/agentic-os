"""Room v2, block B: the project index. One short line per live project, so the router
model can see all projects at once. A model writes each one-sentence summary once per
note change. The summaries are cached in <brain>/kai/index.json (key: note mtime and
content hash). EEN (work) projects get name and band only. Their text is never read
and never sent to a model."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path

from . import managers

VERSION = 2  # bump to rebuild every cached entry (2 = summary plus tags)
BATCH = 8  # notes per summary call
NOTE_CLIP = 1100  # chars of one note sent to the summary model
SUMMARY_CHARS = 95
FIELD_CHARS = 55
LINE_CHARS = 310  # about 75 tokens: 45 projects fit in about 3.5k tokens
MAX_TAGS = 5
TAG_CHARS = 20

_SYSTEM = ("You write one-line project summaries and tags. For each project below, write ONE "
           "plain sentence (at most 14 words): what it is and where it stands. Also write 3 to 5 "
           "short free-form tags (each at most 3 words): its type (for example game, utility, AI "
           "tool, web app, tracker, dev tool), how it was built (only if the text says: for "
           "example hand-written, built with Claude Code, built with Gemini), and its domain "
           "(for example finance, anime, video, music). Use only the text given. Never invent "
           "facts. Reply with one JSON object only: "
           '{"project-name": {"summary": "sentence", "tags": ["tag", ...]}, ...} '
           "with one key per project.")


_WORK_WORDS = re.compile(r"\b(een|eagle[\s-]?eye(?:\s+networks)?|videosearch|eagle-eye-networks)\b", re.I)


def redact(text: str, extra: list[str] | None = None) -> str:
    """Cut work words (EEN, Eagle Eye, work project names) out of text bound for a model."""
    t = _WORK_WORDS.sub("work", text or "")
    for n in extra or []:
        t = re.sub(rf"(?<![a-z0-9-]){re.escape(n)}(?![a-z0-9-])", "work", t, flags=re.I)
    return t


def index_path(brain_root: Path) -> Path:
    return brain_root / "kai" / "index.json"


def _log(msg: str) -> None:
    try:
        from .obs import get_logger

        get_logger().warning("room_index: %s", msg)
    except Exception:  # a log failure must never break the room
        pass


def _load(brain_root: Path) -> dict:
    try:
        data = json.loads(index_path(brain_root).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(brain_root: Path, data: dict) -> None:
    try:
        p = index_path(brain_root)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)
    except OSError:
        pass


def fallback_summary(note: str) -> str:
    """The first sentence that is not a heading, a rule line or a label line."""
    lines = note.splitlines()
    if lines and lines[0].strip() == "---":  # skip front matter
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                lines = lines[i + 1:]
                break
    for ln in lines:
        t = ln.strip().lstrip("-*> ").strip()
        if not t or ln.lstrip().startswith("#") or t.startswith("---"):
            continue
        if re.match(r"\**(path|last touched)\b", t, re.I):
            continue
        t = t.replace("**", "")
        first = re.split(r"(?<=[.!?])\s+", t, maxsplit=1)[0]
        return managers._one_line(first)[:SUMMARY_CHARS]
    return ""


def _section_first(note: str, title: str) -> str:
    """First non-empty line under a heading whose text starts with `title`."""
    lines = note.splitlines()
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith("#") and ln.lstrip("# ").strip().lower().startswith(title):
            for nxt in lines[i + 1:]:
                if nxt.lstrip().startswith("#"):
                    break
                if nxt.strip():
                    return re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", nxt).strip()
    return ""


def _inline_field(note: str, title: str) -> str:
    m = re.search(rf"^\W*{title}\s*:\W*(.+)$", note.replace("**", ""), re.I | re.M)
    return m.group(1).strip() if m else ""


def _blocked(note: str) -> str:
    got = _inline_field(note, "blocked on") or _section_first(note, "blocked on")
    return managers._one_line(got)[:FIELD_CHARS]


def _next(note: str) -> str:
    got = _section_first(note, "next 3") or _section_first(note, "next")
    if not got:
        got = _inline_field(note, "next 3 actions") or _inline_field(note, "next")
    return managers._one_line(got)[:FIELD_CHARS]


def _clean_tags(raw) -> list[str]:
    if isinstance(raw, str):
        raw = raw.split(",")
    out: list[str] = []
    for t in raw if isinstance(raw, list) else []:
        if not isinstance(t, str):
            continue
        t = managers._one_line(redact(t)).strip(" .#").lower()[:TAG_CHARS].strip()
        if t and t not in out:
            out.append(t)
    return out[:MAX_TAGS]


def _parse_batch(reply: str, names: list[str]) -> dict[str, dict]:
    t = (reply or "").strip()
    if t.startswith("```"):
        t = t.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(t)
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    low = {n.lower(): n for n in names}
    out: dict[str, dict] = {}
    for k, v in data.items():
        name = low.get(str(k).strip().lower())
        tags: list[str] = []
        if isinstance(v, dict):  # {"summary": ..., "tags": [...]}
            tags = _clean_tags(v.get("tags"))
            v = v.get("summary")
        if name and isinstance(v, str) and v.strip():
            out[name] = {"summary": managers._one_line(v)[:SUMMARY_CHARS], "tags": tags}
    return out


def _summarize(brain_root: Path, chain, today: date, batch: list[tuple[str, str]]) -> dict[str, dict]:
    """One model call for a batch of (name, note text). {} when no model answered."""
    from . import meeting

    if chain is None:
        return {}
    user = "\n\n".join(f"## {n}\n{redact(managers._one_line(t)[:NOTE_CLIP])}" for n, t in batch)
    try:
        reply = meeting._complete(brain_root, chain, _SYSTEM, user, today,
                                  reserve=40 + 60 * len(batch))
    except Exception:
        return {}
    return _parse_batch(reply or "", [n for n, _ in batch])


def refresh(brain_root: Path, today: date, chain=None) -> dict:
    """Bring the summary cache up to date. Returns the cache. Only changed notes cost a call."""
    cache = _load(brain_root)
    dirty = False
    need: list[tuple[str, str, float, str]] = []  # name, text, mtime, hash
    live = [m.project for m in managers.list_managers(brain_root, today)
            if m.band != "hard_completed" and not managers.is_een(brain_root, m.project)]
    for name in live:
        if managers.kai_files(brain_root, name)[0] is not None:
            continue  # kai.md is the summary: no model call
        f = brain_root / "projects" / f"{name}.md"
        try:
            mtime = f.stat().st_mtime
        except OSError:
            continue
        ent = cache.get(name) or {}
        fresh = ent.get("v") == VERSION or chain is None  # no model: cannot rebuild, keep
        if fresh and ent.get("mtime") == mtime and ent.get("summary") and \
                (ent.get("source") == "model" or chain is None):
            continue
        text = f.read_text(errors="replace")
        h = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()
        if fresh and ent.get("hash") == h and ent.get("summary") and \
                (ent.get("source") == "model" or chain is None):
            if ent.get("mtime") != mtime:
                ent["mtime"] = mtime
                cache[name] = ent
                dirty = True
            continue
        need.append((name, text, mtime, h))
    for i in range(0, len(need), BATCH):
        part = need[i:i + BATCH]
        got = _summarize(brain_root, chain, today, [(n, t) for n, t, _, _ in part])
        for name, text, mtime, h in part:
            if got.get(name):
                cache[name] = {"v": VERSION, "mtime": mtime, "hash": h, "source": "model",
                               "summary": got[name]["summary"], "tags": got[name]["tags"]}
            else:
                _log(f"fallback summary for {name} (no model answer)")
                cache[name] = {"v": VERSION, "mtime": mtime, "hash": h, "source": "fallback",
                               "summary": fallback_summary(text), "tags": []}
            dirty = True
    if dirty:
        _save(brain_root, cache)
    return cache


def _idle(brain_root: Path, name: str, today: date) -> str:
    d = managers.last_touch(brain_root, name)
    return f"idle {max((today - d).days, 0)}d" if d else "idle ?"


_ISO = re.compile(r"\b(20\d\d-\d\d-\d\d)\b")


def _latest_entry(note: str, today: date) -> str:
    """The newest dated entry in the note (not after today), as YYYY-MM-DD, else ''."""
    best = ""
    for d in _ISO.findall(note):
        try:
            if date.fromisoformat(d) <= today and d > best:
                best = d
        except ValueError:
            continue
    return best


def _deadline(m, today: date) -> str:
    """The nearest deadline of a manager: 'due YYYY-MM-DD (Nd): text'. Past ones say overdue."""
    best = None
    for d in getattr(m, "deadlines", None) or []:
        try:
            due = date.fromisoformat(d[:10])
        except ValueError:
            continue
        if best is None or due < best[0]:
            best = (due, managers._one_line(d[10:].strip())[:35])
    if best is None:
        return ""
    n = (best[0] - today).days
    when = f"{n}d left" if n >= 0 else f"overdue {-n}d"
    return f"due {best[0].isoformat()} ({when}): {best[1]}".rstrip(": ")


def _kind(brain_root: Path, project: str, kai: str | None) -> str:
    if kai is not None:
        from . import project_files as pf

        return pf._parse_kai(kai)[1].get("kind", "") or "hobby"
    if managers.is_een(brain_root, project):
        return "work"
    if managers.freelance_state(project):
        return "freelance"
    return "folder" if project in managers.folder_notes(brain_root) else "hobby"


def index_rows(brain_root: Path, today: date) -> list[dict]:
    """The one project index as data: slug, band, kind, path, kai (kai.md is valid). One row
    per project that is not hard completed. Path comes from the note's Path line or the folder
    resolver, '' when none. No model call, no new file."""
    rows = []
    for m in managers.list_managers(brain_root, today):
        if m.band == "hard_completed":
            continue
        kai, _ = managers.kai_files(brain_root, m.project)
        rows.append({"slug": m.project, "band": m.band, "kind": _kind(brain_root, m.project, kai),
                     "path": managers._folder_of(brain_root, m.project), "kai": kai is not None})
    return rows


def build_index(brain_root: Path, today: date, chain=None) -> list[str]:
    """One line per live project (not closed). A work project is name and band only.
    Without a chain the cached summaries are used, or the first-sentence fallback."""
    cache = refresh(brain_root, today, chain)
    lines: list[str] = []
    items = managers.list_managers(brain_root, today)
    work = [m.project for m in items if managers.is_een(brain_root, m.project)]
    for m in items:
        if m.band == "hard_completed":
            continue
        if managers.is_een(brain_root, m.project):
            lines.append(f"{m.project} [{m.band}] (work project)")
            continue
        try:
            note = (brain_root / "projects" / f"{m.project}.md").read_text(errors="replace")
        except OSError:
            note = ""
        kai, nxt = managers.kai_files(brain_root, m.project)
        ent = cache.get(m.project) or {}
        summary = ent.get("summary") or fallback_summary(note)
        if kai is not None:
            summary = managers.kai_glance(kai).split(". ")[0][:SUMMARY_CHARS] or summary
        tags = _clean_tags(ent.get("tags"))
        review = f"status confirmed {m.status_set.isoformat()}" if m.status_set else "unreviewed"
        parts = [f"{m.project} [{m.band}]", _idle(brain_root, m.project, today), review, summary]
        if tags:
            parts.append("tags: " + ", ".join(tags))
        if kai is not None:
            ud = managers._file_updated(kai)
            parts.append(f"kai.md as of {ud.isoformat()}" if ud else "kai.md")
        elif (le := _latest_entry(note, today)):
            parts.append(f"newest entry {le}")
        if dl := _deadline(m, today):
            parts.append(dl)
        if kai is not None:
            from . import project_files as pf

            kb = managers._one_line(" ".join(pf._parse_kai(kai)[2].get("Blocked on", [])))[:FIELD_CHARS]
            if kb and kb.lower() not in ("nothing", "none"):
                parts.append(f"blocked: {kb}")
            if items := managers.next_open(nxt):
                parts.append(f"next: {managers._one_line(items[0])[:FIELD_CHARS]}")
        else:
            if b := _blocked(note):
                parts.append(f"blocked: {b}")
            if n := _next(note):
                parts.append(f"next: {n}")
        lines.append(redact(" | ".join(parts), work)[:LINE_CHARS])
    return lines
