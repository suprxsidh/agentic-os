"""Kai project managers (phase 2, notify only). One human-readable file per project
in ~/brain/kai/managers/<project>.md. A zero-LLM tick finds due managers; only those
call the provider chain. Never stores window titles, URLs or file contents."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

BANDS = ("active", "stale", "blocked", "completed", "hard_completed")
_MAX_LIST = 8
_KEYS = ("band", "last_contact", "last_reminded", "session_pending", "deferred",
         "deferred_text", "deferred_since", "suggested")


@dataclass
class Manager:
    project: str
    band: str = "active"
    last_contact: date | None = None
    last_reminded: date | None = None
    session_pending: bool = False
    deferred: bool = False
    deferred_text: str = ""
    deferred_since: date | None = None
    suggested: date | None = None
    pending: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def managers_dir(brain_root: Path) -> Path:
    return brain_root / "kai" / "managers"


def _check_name(project: str) -> None:
    if not project or project != Path(project).name or project.startswith("."):
        raise ValueError(f"invalid project name {project!r}")


def _path(brain_root: Path, project: str) -> Path:
    _check_name(project)
    return managers_dir(brain_root) / f"{project}.md"


def _d(value: str) -> date | None:
    try:
        return date.fromisoformat(value.strip())
    except (ValueError, TypeError, AttributeError):
        return None


def _fmt_d(d: date | None) -> str:
    return d.isoformat() if d else "never"


def _one_line(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def render(m: Manager) -> str:
    out = [f"# Manager: {m.project}",
           f"band: {m.band}",
           f"last_contact: {_fmt_d(m.last_contact)}",
           f"last_reminded: {_fmt_d(m.last_reminded)}",
           f"session_pending: {'yes' if m.session_pending else 'no'}",
           f"deferred: {'yes' if m.deferred else 'no'}",
           f"deferred_text: {_one_line(m.deferred_text)}",
           f"deferred_since: {_fmt_d(m.deferred_since)}",
           f"suggested: {_fmt_d(m.suggested)}",
           "", "## Pending asks"]
    out += [f"- {_one_line(p)}" for p in m.pending[-_MAX_LIST:]]
    out += ["", "## Notes"]
    out += [f"- {_one_line(n)}" for n in m.notes[-_MAX_LIST * 4:]]
    return "\n".join(out) + "\n"


def parse(project: str, text: str, today: date) -> Manager | None:
    """None when the text is not a usable manager file (no valid band)."""
    m = Manager(project=project, last_contact=today)
    section = ""
    seen_band = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("## "):
            section = line[3:].strip().lower()
            continue
        if section == "pending asks" and line.startswith("- "):
            m.pending.append(line[2:].strip())
        elif section == "notes" and line.startswith("- "):
            m.notes.append(line[2:].strip())
        elif not section and ":" in line and not line.startswith("#"):
            key, _, val = line.partition(":")
            key, val = key.strip(), val.strip()
            if key == "band":
                if val not in BANDS:
                    return None
                m.band, seen_band = val, True
            elif key == "last_contact":
                m.last_contact = _d(val) or today
            elif key == "last_reminded":
                m.last_reminded = _d(val)
            elif key == "session_pending":
                m.session_pending = val == "yes"
            elif key == "deferred":
                m.deferred = val == "yes"
            elif key == "deferred_text":
                m.deferred_text = val
            elif key == "deferred_since":
                m.deferred_since = _d(val)
            elif key == "suggested":
                m.suggested = _d(val)
    return m if seen_band else None


def save_manager(brain_root: Path, m: Manager) -> None:
    p = _path(brain_root, m.project)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(render(m))
    os.replace(tmp, p)


def load_manager(brain_root: Path, project: str, today: date) -> Manager:
    """Missing file: default Active manager (not written). Corrupt file: keep a
    `.corrupt` copy, write a fresh default, never raise."""
    p = _path(brain_root, project)
    try:
        text = p.read_text()
    except FileNotFoundError:
        return Manager(project=project, last_contact=today)
    except (OSError, UnicodeDecodeError, ValueError):
        text = None
    m = parse(project, text, today) if text is not None else None
    if m is not None:
        return m
    fresh = Manager(project=project, last_contact=today)
    try:
        p.replace(p.with_name(p.name + ".corrupt"))
        save_manager(brain_root, fresh)
    except OSError:
        pass
    return fresh


def list_managers(brain_root: Path, today: date) -> list[Manager]:
    d = managers_dir(brain_root)
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.md")):
        if p.stem == "usage":
            continue
        try:
            out.append(load_manager(brain_root, p.stem, today))
        except ValueError:
            continue
    return out


# --- due logic (pure, zero LLM) ---------------------------------------------

CADENCE_DAYS = {"stale": 4, "blocked": 30, "completed": 45}


def due_since(m: Manager, today: date) -> date | None:
    """The date this manager became due, or None if not due today.
    Hard completed is never due. Deferred managers wait for home."""
    from datetime import timedelta

    if m.band == "hard_completed" or m.deferred:
        return None
    if m.band == "active":
        if m.session_pending and m.last_reminded != today:
            return m.last_contact or today
        return None
    days = CADENCE_DAYS.get(m.band)
    base = m.last_reminded or m.last_contact
    if days is None or base is None:
        return None
    when = base + timedelta(days=days)
    return when if when <= today else None


def due_managers(items: list[Manager], today: date) -> list[Manager]:
    """Due managers, oldest-due first (ties by project name)."""
    rows = [(d, m.project, m) for m in items if (d := due_since(m, today)) is not None]
    rows.sort(key=lambda r: (r[0], r[1]))
    return [r[2] for r in rows]


# --- session markers (task 3) ------------------------------------------------

_MAX_MARKERS = 500


def markers_dir(brain_root: Path) -> Path:
    return managers_dir(brain_root) / "markers"


def project_paths(brain_root: Path) -> dict[str, str]:
    """project stem -> absolute folder, for brain notes with a Path line."""
    from .projects_reader import read_project_path

    out: dict[str, str] = {}
    for note in sorted((brain_root / "projects").glob("*.md")):
        try:
            raw = read_project_path(brain_root, note.stem)
        except (OSError, ValueError):
            continue
        if raw:
            out[note.stem] = os.path.normpath(os.path.expanduser(raw))
    return out


def _project_for_cwd(paths: dict[str, str], cwd: str) -> str | None:
    cwd = os.path.normpath(cwd)
    best, best_len = None, -1
    for name, p in paths.items():
        if (cwd == p or cwd.startswith(p.rstrip("/") + "/")) and len(p) > best_len:
            best, best_len = name, len(p)
    return best


def ingest_markers(brain_root: Path, today: date) -> list[str]:
    """Read and delete SessionEnd markers. Update last contact; for Active managers
    also flag a session-end reminder. Corrupt markers are deleted. Hard completed
    managers are left untouched. Returns the projects touched."""
    import json

    d = markers_dir(brain_root)
    files = sorted(d.glob("*.json"))[:_MAX_MARKERS] if d.is_dir() else []
    if not files:
        return []
    paths = project_paths(brain_root)
    touched: list[str] = []
    for f in files:
        try:
            data = json.loads(f.read_text())
            cwd = data.get("cwd") if isinstance(data, dict) else None
            project = _project_for_cwd(paths, cwd) if isinstance(cwd, str) and cwd else None
        except (OSError, ValueError, TypeError, UnicodeDecodeError):
            project = None
        f.unlink(missing_ok=True)
        if project is None:
            continue
        m = load_manager(brain_root, project, today)
        if m.band == "hard_completed":
            continue
        m.last_contact = today
        if m.band == "active":
            m.session_pending = True
        save_manager(brain_root, m)
        if project not in touched:
            touched.append(project)
    return touched
