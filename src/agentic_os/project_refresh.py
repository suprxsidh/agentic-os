"""Refresher for Kai project files (spec A6): redraft kai.md (Now, At a glance, Blocked on) and
next.md from checkable facts, so the files Kai answers from do not go stale.

Facts: git log (folder from project_files.resolve_folder), the brain note, builds, open tasks.
One cheap-tier model call per project, and only when a fact is newer than the file. The draft
is validated by project_files, written through write_kai/write_next under a per-file lock, and
logged in the ledger as one undoable row (kind "refresh"). Never touches work or meta projects.
Spec: docs/superpowers/specs/2026-11-26-kai-project-files-design.md."""
from __future__ import annotations

import contextlib
import fcntl
import json
import subprocess
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from . import builds, managers, meeting, project_files as pf, record
from . import room_index, task_model

DAILY_LIMIT = 10          # refresh rows per day, all projects
LOCK_WAIT_S = 10.0
GIT_LINES = 12
NOTE_CHARS = 2500
TIER = "cheap"
REPLY_RESERVE = 600
DONE_BANDS = ("completed", "hard_completed")

_SYSTEM = (
    "You update two small status files for one software project, from the facts given. "
    "Use only the facts. Do not invent. Write plain short sentences, no dashes, no hype. "
    "Reply with one JSON object and nothing else: "
    '{"glance": "what the project is and where it stands, at most 55 words", '
    '"now": ["up to 3 bullets, at most 18 words each, what is happening now"], '
    '"blocked": "one line, at most 25 words, or nothing", '
    '"next": [{"text": "one concrete next step, at most 18 words", "size": "S or M or L"}]} '
    "next has at most 8 items, best first. Keep a step from the current next list while it is "
    "still open and true. Drop steps the facts show are done.")


@dataclass
class Result:
    slug: str
    action: str            # refreshed | created | dry-run | skipped | failed
    reason: str = ""
    tokens: int = 0        # estimated, 4 characters per token
    kai: str = ""
    next: str = ""
    receipt: str = ""


# ---- per-file lock (the one shared helper; chat actions that write kai.md/next.md use it too) --
@contextlib.contextmanager
def file_lock(brain_root: Path, slug: str, name: str):
    """Exclusive lock on one project file (threads and processes). Waits up to LOCK_WAIT_S,
    then raises TimeoutError. The lock file is kai/projects/<slug>/.<name>.lock."""
    p = pf.file_path(brain_root, slug, name)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p.with_name(f".{name}.lock"), "a") as fh:
        end = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > end:
                    raise TimeoutError(f"{slug}/{name} is locked by another writer") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


# ---- eligibility ------------------------------------------------------------------------------
def _note(brain_root: Path, slug: str) -> str:
    try:
        return (brain_root / "projects" / f"{slug}.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def skip_reason(brain_root: Path, slug: str, today: date) -> str:
    """Why this project is never refreshed, else ''."""
    if managers.is_een(brain_root, slug):
        return "work project"
    head = [ln.strip().lower() for ln in _note(brain_root, slug).splitlines()[:3]]
    if "type: meta" in head:
        return "meta note"
    if slug in managers.folder_notes(brain_root):
        return "folder note"
    if managers.load_manager(brain_root, slug, today).band in DONE_BANDS:
        return "done"
    return ""


# ---- facts ------------------------------------------------------------------------------------
def _naive(dt: datetime) -> datetime:
    return dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt


def _git(folder: str, since: date | None) -> list[tuple[datetime, str]]:
    if not folder:
        return []
    argv = ["git", "-C", folder, "log", f"-{GIT_LINES}", "--format=%cI|%h %s"]
    if since:
        argv.append(f"--since={since.isoformat()}T00:00:00")
    try:
        out = subprocess.run(argv, capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows = []
    for ln in out.splitlines():
        when, _, msg = ln.partition("|")
        try:
            rows.append((_naive(datetime.fromisoformat(when)), msg[:120]))
        except ValueError:
            continue
    return rows


def _open_tasks(brain_root: Path, slug: str) -> list[str]:
    out = []
    for f in ("personal", "work", "freelance"):
        try:
            lines = (brain_root / "tasks" / f"{f}.md").read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for ln in lines:
            t = task_model.parse_line(ln)
            if t and not t.done and slug in {x.lower() for x in t.clients + t.tags}:
                out.append(t.text[:100] + (f" (due {t.due})" if t.due else ""))
    return out[:8]


def _builds(brain_root: Path, slug: str) -> list[tuple[datetime | None, str]]:
    rows = []
    for j in builds.list_jobs(brain_root, slug)[-3:]:
        try:
            when = _naive(datetime.fromisoformat(j.started))
        except ValueError:
            when = None
        rows.append((when, f"{j.status}: {j.request[:100]}" + (f" | {j.summary[:160]}" if j.summary else "")))
    return rows


def gather(brain_root: Path, slug: str, since: date | None) -> dict:
    """Facts for one project: commits, note text and date, builds, open tasks, newest fact time."""
    folder = pf.resolve_folder(brain_root, slug)
    commits = _git(folder, since)
    note = _note(brain_root, slug)
    try:
        note_at = datetime.fromtimestamp((brain_root / "projects" / f"{slug}.md").stat().st_mtime)
    except OSError:
        note_at = None
    bl = _builds(brain_root, slug)
    stamps = [c[0] for c in commits] + [b[0] for b in bl if b[0]] + ([note_at] if note_at else [])
    return {"folder": folder, "commits": commits, "note": managers._strip_front(note)[:NOTE_CHARS],
            "builds": bl, "tasks": _open_tasks(brain_root, slug), "newest": max(stamps, default=None)}


def _updated(text: str | None) -> date | None:
    for ln in (text or "").splitlines()[:10]:
        if ln.startswith("updated:"):
            try:
                return date.fromisoformat(ln.split(":", 1)[1].split()[0])
            except (ValueError, IndexError):
                return None
    return None


def changed(facts: dict, updated: date | None, file_mtime: datetime | None) -> bool:
    """A fact is newer than the file: a later day, or the same day but after the file was written."""
    newest = facts["newest"]
    if newest is None:
        return False
    if updated is None:
        return True
    if newest.date() != updated:
        return newest.date() > updated
    return file_mtime is None or newest > file_mtime


# ---- draft ------------------------------------------------------------------------------------
def _prompt(slug: str, kai: str | None, nxt: str | None, facts: dict, work: list[str] | None = None) -> str:
    """The model prompt. Every fact goes through room_index.redact, so work words never leave."""
    parts = [f"Project: {slug}", f"Current kai.md:\n{kai or 'none yet'}",
             f"Current next.md:\n{nxt or 'none yet'}",
             "Recent commits:\n" + ("\n".join(f"{c[0]:%Y-%m-%d} {c[1]}" for c in facts["commits"]) or "none"),
             "Builds:\n" + ("\n".join(b[1] for b in facts["builds"]) or "none"),
             "Open tasks:\n" + ("\n".join(facts["tasks"]) or "none"),
             f"Brain note (session log):\n{facts['note'] or 'none'}"]
    return room_index.redact("\n\n".join(parts), work)


def _work_names(brain_root: Path, today: date) -> list[str]:
    return [m.project for m in managers.list_managers(brain_root, today) if managers.is_een(brain_root, m.project)]


def _words(text, n: int) -> str:
    return " ".join(str(text or "").split()[:n])


def parse_reply(reply: str) -> dict | None:
    """The JSON object in the model reply, trimmed to the file limits, or None."""
    a, b = reply.find("{"), reply.rfind("}")
    try:
        d = json.loads(reply[a:b + 1])
    except ValueError:
        return None
    if not isinstance(d, dict) or not _words(d.get("glance"), 1):
        return None
    now = [_words(x, pf.NOW_MAX_WORDS) for x in (d.get("now") or []) if _words(x, 1)]
    items = []
    for it in d.get("next") or []:
        if isinstance(it, dict) and _words(it.get("text"), 1):
            size = str(it.get("size") or "M").upper()
            items.append((_words(it["text"], 20), size if size in pf.SIZES else "M"))
    return {"glance": _words(d["glance"], pf.GLANCE_MAX_WORDS), "now": now[:pf.NOW_MAX_BULLETS] or ["No change."],
            "blocked": _words(d.get("blocked"), pf.BLOCKED_MAX_WORDS) or "nothing",
            "next": items[:8]}


def _header(brain_root: Path, slug: str, kai: str | None) -> dict:
    """kai.md header fields: kept from the file, else a safe start (private, unknown kind -> hobby)."""
    if kai:
        lines, head, _ = pf._parse_kai(kai)
        return {"name": lines[0][2:].strip(), "kind": head["kind"], "visibility": head["visibility"],
                "path": head["path"]}
    title = next((ln[2:].strip() for ln in _note(brain_root, slug).splitlines() if ln.startswith("# ")), slug)
    return {"name": title.split(":")[0].strip() or slug, "visibility": "private",
            "kind": "freelance" if managers.freelance_state(slug) else "hobby",
            "path": pf.resolve_folder(brain_root, slug) or "none"}


def _next_text(slug: str, today: date, items: list[tuple], old: str | None) -> str:
    """Open items from the draft (keep an old item's added date), then up to 10 ticked old lines."""
    kept, done = {}, []
    for ln in (old or "").splitlines():
        m = pf._ITEM.match(ln)
        if m:
            if m.group(1) == "x":
                done.append(ln)
            else:
                kept[m.group(2).lower()] = date.fromisoformat(m.group(4))
    rows = [(t, s, kept.get(t.lower(), today)) for t, s in items]
    return pf.render_next(slug, today, rows) + "".join(f"{ln}\n" for ln in done[-10:])


# ---- one project --------------------------------------------------------------------------------
def refresh_project(brain_root: Path, slug: str, today: date, chain, dry_run: bool = False,
                    create: bool = False) -> Result:
    pf.check_slug(slug)
    if why := skip_reason(brain_root, slug, today):
        return Result(slug, "skipped", why)
    try:
        kai, nxt = pf.read_kai(brain_root, slug), pf.read_next(brain_root, slug)
    except pf.ProjectFileError as e:
        return Result(slug, "failed", str(e))
    if kai is None and not create:
        return Result(slug, "skipped", "no kai.md yet (name the project to create it)")
    kp = pf.file_path(brain_root, slug, "kai.md")
    try:
        mtime = datetime.fromtimestamp(kp.stat().st_mtime) if kai is not None else None
    except OSError:
        mtime = None
    upd = _updated(kai)
    facts = gather(brain_root, slug, upd)
    if kai is not None and not changed(facts, upd, mtime):
        return Result(slug, "skipped", "no new facts")
    if not dry_run and _today_count(brain_root, today) >= DAILY_LIMIT:
        return Result(slug, "skipped", f"{DAILY_LIMIT} refreshes today already")
    user = _prompt(slug, kai, nxt, facts, _work_names(brain_root, today))
    reply = meeting._complete(brain_root, chain, _SYSTEM, user, today, REPLY_RESERVE, TIER)
    if reply is None:
        return Result(slug, "failed", "out of live token budget")
    tokens = meeting.est_tokens(_SYSTEM) + meeting.est_tokens(user) + meeting.est_tokens(reply)
    draft = parse_reply(reply) if reply else None
    if not draft:
        return Result(slug, "failed", "model gave no usable draft", tokens)
    kai_new = pf.render_kai(today, slug=slug, glance=draft["glance"], now=draft["now"],
                            blocked=draft["blocked"], **_header(brain_root, slug, kai))
    next_new = _next_text(slug, today, draft["next"], nxt)
    problems = pf.validate_kai(kai_new, slug) + pf.validate_next(next_new, slug)
    if problems:
        return Result(slug, "failed", "; ".join(str(p) for p in problems), tokens)
    if dry_run:
        return Result(slug, "dry-run", "", tokens, kai_new, next_new)
    return _commit(brain_root, slug, today, kai, nxt, kai_new, next_new, tokens, facts)


def _today_count(brain_root: Path, today: date) -> int:
    return sum(1 for r in record.read_ledger(brain_root)
               if r.get("kind") == "refresh" and str(r.get("t", "")).startswith(today.isoformat()))


def _commit(brain_root, slug, today, kai, nxt, kai_new, next_new, tokens, facts) -> Result:
    """Write both files under their locks, only if neither changed since the draft was read."""
    ctx = record.Ctx(brain_root, today)
    try:
        with file_lock(brain_root, slug, "kai.md"), file_lock(brain_root, slug, "next.md"):
            if pf.read_kai(brain_root, slug) != kai or pf.read_next(brain_root, slug) != nxt:
                return Result(slug, "failed", "file changed while drafting, left as is", tokens)
            for name, new, old, write in (("kai.md", kai_new, kai, pf.write_kai),
                                          ("next.md", next_new, nxt, pf.write_next)):
                p = pf.file_path(brain_root, slug, name)
                ctx.backup(p)
                write(brain_root, slug, new)
                ctx.add("project_file", p, name, None if old is None else str(_updated(old)), str(today))
    except (TimeoutError, pf.ProjectFileError) as e:
        return Result(slug, "failed", str(e), tokens)
    quote = f"refresher: {len(facts['commits'])} commits, {len(facts['builds'])} builds, {len(facts['tasks'])} tasks"
    row = record.log_changes(brain_root, ctx, "refresh", slug, quote, "project-refresh")
    return Result(slug, "created" if kai is None else "refreshed", "", tokens, kai_new, next_new,
                  record.receipt([row]) if row else "")


# ---- command: agentic project-refresh [slug] [--dry-run] --------------------------------------------
def run(args, brain_root: Path, build_chain) -> int:
    today = date.today()
    slugs = [pf.check_slug(args.slug)] if args.slug else pf.known_slugs(brain_root)
    chain = _LazyChain(build_chain)     # the model chain is built only when a project needs a call
    failed = 0
    for slug in slugs:
        res = refresh_project(brain_root, slug, today, chain, args.dry_run, create=bool(args.slug))
        if res.action == "skipped" and not args.slug:
            continue
        print(f"{res.action:10} {slug}" + (f"  {res.reason}" if res.reason else "")
              + (f"  (~{res.tokens} tokens)" if res.tokens else ""))
        if res.action == "dry-run" and args.slug:
            print(res.kai + res.next)
        if res.receipt:
            print(res.receipt)
        failed += res.action == "failed"
    return 1 if failed else 0


class _LazyChain:
    def __init__(self, factory):
        self._factory, self._chain = factory, None

    def complete(self, tier, system, messages):
        if self._chain is None:
            self._chain = self._factory()
        return self._chain.complete(tier, system, messages)
