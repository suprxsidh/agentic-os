"""Deadline radar. Code scans every live, non-work, non-freelance project for dated items
(manager deadlines, note headings, loops, tasks) and for things waiting on him (a test, a
yes). Code ranks them. The model only words the top few. No model reads a work project."""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from . import loops as loops_mod
from . import managers
from .task_model import parse_line

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DEADLINE_WORD = re.compile(r"(?:exam|due|deadline|demo|by|before|until|submit\w*|launch|ship\w*)\W{0,3}$", re.I)
_WAIT = re.compile(
    r"waiting on (?:his|my|the user|user|you)\b|awaiting (?:his|your)\b|hand-?tests?\b|"
    r"\buser (?:test|hand-?test)|smoke test pending|live (?:guitar |mic )?test|"
    r"needs? (?:his|your) (?:yes|ok|approval|test)", re.I)
MAX_TEXT = 90


def _live(root: Path, today: date) -> list[str]:
    """Live, non-work, non-freelance projects with a brain note."""
    folders = managers.folder_notes(root)
    out = []
    for m in managers.list_managers(root, today):
        if m.band == "hard_completed" or m.project in folders:
            continue
        if managers.is_een(root, m.project) or managers.freelance_state(m.project):
            continue
        if not (root / "projects" / f"{m.project}.md").is_file():
            continue
        out.append(m.project)
    return sorted(out)


def _heading_text(line: str) -> str:
    t = line.lstrip("# ").strip().replace("*", "")
    t = _DATE.sub("", t)
    t = re.sub(r"\(\s*([^)]*?)\s*\)", r"\1", t)
    t = re.sub(r"\s+", " ", t).strip(" ,;:-—")
    return t[:MAX_TEXT]


def _tag_map(root: Path, names: list[str]) -> dict[str, str]:
    out = {}
    for n in names:
        out[n.lower()] = n
        out[n.replace("-", "").lower()] = n
    for a, p in managers.aliases(root).items():
        if p in names:
            out[a.replace(" ", "").replace("-", "")] = p
    return out


def dated_items(root: Path, today: date) -> list[dict]:
    """[{"date", "project", "text"}] for dates today or later, soonest first, one per
    (project, date)."""
    names = _live(root, today)
    seen: dict[tuple[str, str], dict] = {}

    def add(project: str, due: str, text: str) -> None:
        try:
            if date.fromisoformat(due) < today:
                return
        except ValueError:
            return
        seen.setdefault((project, due), {"date": due, "project": project,
                                         "text": managers._one_line(text)[:MAX_TEXT]})

    for p in names:
        m = managers.load_manager(root, p, today)
        for d in m.deadlines:
            add(p, d[:10], d[11:])
    tags = _tag_map(root, names)
    for f in sorted((root / "tasks").glob("*.md")) if (root / "tasks").is_dir() else []:
        try:
            lines = f.read_text(errors="replace").splitlines()
        except OSError:
            continue
        for ln in lines:
            t = parse_line(ln)
            if not t or t.done or not t.due:
                continue
            proj = next((tags[x.lower().replace("-", "")] for x in t.tags + t.clients
                         if x.lower().replace("-", "") in tags), "")
            if proj:
                add(proj, t.due.isoformat(), t.text)
    for l in loops_mod.read_loops(root):
        if l.status == "done" or not l.until:
            continue
        proj = next((n for n in names if l.text.startswith(f"{n}:")), "")
        if proj:
            add(proj, l.until.isoformat(), re.sub(r"^[^:]+:\s*", "", re.sub(r"\s*\(due [^)]*\)", "", l.text)))
    for p in names:
        try:
            lines = (root / "projects" / f"{p}.md").read_text(errors="replace").splitlines()
        except OSError:
            continue
        for ln in lines:
            if not ln.startswith("#"):
                continue
            for mt in _DATE.finditer(ln):
                due = mt.group(0)
                try:
                    d = date.fromisoformat(due)
                except ValueError:
                    continue
                if d > today or (d == today and _DEADLINE_WORD.search(ln[:mt.start()])):
                    add(p, due, _heading_text(ln))
    return sorted(seen.values(), key=lambda i: (i["date"], i["project"]))


def waiting_items(root: Path, today: date) -> list[dict]:
    """[{"project", "text"}]: the last note line per project that says a test or a yes waits
    on him. Newest-edited notes first."""
    out = []
    for p in _live(root, today):
        f = root / "projects" / f"{p}.md"
        try:
            lines = f.read_text(errors="replace").splitlines()
            mtime = f.stat().st_mtime
        except OSError:
            continue
        hit = next((ln for ln in reversed(lines) if _WAIT.search(ln)), "")
        if hit:
            hit = next((x for x in re.split(r"(?<!incl)(?<!e\.g)(?<!i\.e)(?<=[.;])\s+", hit) if _WAIT.search(x)), hit)
            out.append((mtime, {"project": p, "text": managers._clip(hit, 150)}))
    out.sort(key=lambda r: -r[0])
    return [r for _, r in out]


def days_phrase(due: str, today: date) -> str:
    n = (date.fromisoformat(due) - today).days
    return "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} days"


def near_items(root: Path, today: date, within: int = 3) -> list[dict]:
    return [i for i in dated_items(root, today)
            if (date.fromisoformat(i["date"]) - today).days <= within]


def near_line(root: Path, today: date) -> str:
    """One plain line for the closest deadline within 3 days, else ""."""
    items = near_items(root, today)
    if not items:
        return ""
    i = items[0]
    return f"{i['text']} ({i['project']}) is {days_phrase(i['date'], today)}, {i['date']}."
