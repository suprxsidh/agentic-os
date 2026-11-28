"""Kai project managers (phase 2, notify only). One human-readable file per project
in ~/brain/kai/managers/<project>.md. A zero-LLM tick finds due managers; only those
call the provider chain. Never stores window titles, URLs or file contents."""
from __future__ import annotations

import contextlib
import fcntl
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

BANDS = ("active", "cooling", "stale", "unknown", "blocked", "completed", "hard_completed")
PINNED_BANDS = ("blocked", "completed", "hard_completed")  # only these beat dates
_MAX_LIST = 8
_KEYS = ("band", "last_contact", "last_reminded", "session_pending", "deferred",
         "deferred_text", "deferred_since", "suggested", "character", "personality",
         "ask", "ask_since", "green_light", "last_notified", "acked")
GREEN_WORDS = ("yes", "stop")
_CHARACTERS = ("🦊", "🐙", "🦉", "🐢", "🦄", "🐝", "🦖", "🐧", "🦋", "🐳", "🦔", "🐸")
_DEADLINE = re.compile(r"^\d{4}-\d{2}-\d{2}(\s|$)")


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
    character: str = ""
    personality: str = ""
    ask: str = ""
    ask_since: date | None = None
    green_light: str = ""  # "", "yes" or "stop"
    deadlines: list[str] = field(default_factory=list)  # "YYYY-MM-DD text"
    last_notified: datetime | None = None  # when the ask last reached his screen
    acked: bool = False  # he has seen the ask: repeats stop (the ask stays in the window)
    status_set: date | None = None  # the day he last gave this project a status (room v2 walk)
    last_session: date | None = None  # last session end seen by a marker (band evidence)


def default_character(project: str) -> str:
    """An emoji picked by a stable hash of the project name (placeholder art)."""
    import hashlib

    h = int(hashlib.md5(project.encode("utf-8")).hexdigest(), 16)
    return _CHARACTERS[h % len(_CHARACTERS)]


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


def _dt(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value.strip())
    except (ValueError, TypeError, AttributeError):
        return None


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
           f"character: {_one_line(m.character)}",
           f"personality: {_one_line(m.personality)}",
           f"ask: {_one_line(m.ask)}",
           f"ask_since: {_fmt_d(m.ask_since)}",
           f"green_light: {m.green_light}",
           f"last_notified: {m.last_notified.isoformat(timespec='seconds') if m.last_notified else 'never'}",
           f"acked: {'yes' if m.acked else 'no'}",
           f"status_set: {_fmt_d(m.status_set)}",
           ]
    if m.last_session:
        out.append(f"last_session: {_fmt_d(m.last_session)}")
    out += ["", "## Pending asks"]
    out += [f"- {_one_line(p)}" for p in m.pending[-_MAX_LIST:]]
    out += ["", "## Notes"]
    out += [f"- {n}" for n in list(dict.fromkeys(_one_line(n) for n in m.notes))[-_MAX_LIST * 4:]]
    out += ["", "## Deadlines"]
    out += [f"- {_one_line(x)}" for x in m.deadlines]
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
        elif section == "deadlines" and line.startswith("- "):
            if _DEADLINE.match(line[2:].strip()) and _d(line[2:12]):
                m.deadlines.append(line[2:].strip())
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
            elif key == "character":
                m.character = val
            elif key == "personality":
                m.personality = val
            elif key == "ask":
                m.ask = val
            elif key == "ask_since":
                m.ask_since = _d(val)
            elif key == "green_light":
                m.green_light = val if val in GREEN_WORDS else ""
            elif key == "last_notified":
                m.last_notified = _dt(val)
            elif key == "acked":
                m.acked = val == "yes"
            elif key == "status_set":
                m.status_set = _d(val)
            elif key == "last_session":
                m.last_session = _d(val)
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
        if not raw:
            raw = _backtick_path(note)
        if raw:
            out[note.stem] = os.path.normpath(os.path.expanduser(raw))
    return out


_BACKTICK_PATH = re.compile(r"^\s*Path:\s*`([^`\n]+)`", re.M)


def _backtick_path(note: Path) -> str | None:
    """Notes that write a backticked Path line instead of the bold form."""
    try:
        m = _BACKTICK_PATH.search("\n".join(note.read_text(errors="replace").splitlines()[:12]))
    except OSError:
        return None
    return m.group(1).strip() if m else None


DEFAULT_FOLDER_NOTES = ("opencode-projects", "coding-projects", "claudecode-projects")


def _alias_file(brain_root: Path) -> dict:
    import json

    try:
        data = json.loads((brain_root / "kai" / "aliases.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def aliases(brain_root: Path) -> dict[str, str]:
    """lowercase nickname -> project, from ~/brain/kai/aliases.json. Keys that start
    with "_" are settings, not aliases."""
    return {str(k).strip().lower(): str(v) for k, v in _alias_file(brain_root).items()
            if not str(k).startswith("_") and isinstance(v, str) and str(k).strip()}


def folder_notes(brain_root: Path) -> set[str]:
    """Notes that stand for a folder of projects, never a project to work on."""
    from .project_list import folder_kind

    extra = _alias_file(brain_root).get("_folders")
    out = set(DEFAULT_FOLDER_NOTES) | {x for x in (extra if isinstance(extra, list) else [])
                                       if isinstance(x, str)}
    for name, path in project_paths(brain_root).items():      # a note whose folder holds projects
        if os.path.isdir(path) and folder_kind(path) == "container":
            out.add(name)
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
        m.last_session = today
        if m.band == "active":
            m.session_pending = True
        save_manager(brain_root, m)
        if project not in touched:
            touched.append(project)
    return touched


# --- reminders and token usage (task 4) --------------------------------------

DAILY_TOKEN_CAP = 200_000
OUTPUT_RESERVE = 150
PLAN_HEAD_LINES = 40
MAX_REMINDER_CHARS = 160
LIVE_DAILY_CAP = 100_000  # live chat tokens a day, apart from the reminder cap
_USAGE_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2}) tokens=(\d+) reminders=(\d+)(?: live=(\d+))?\s*$")

_SYSTEM = ("You write one reminder line for a project manager notification. "
           "Under 120 characters, plain words, no emoji, no quotes. "
           "Use only the text you are given. Say what to ask the owner about the project.")


def est_tokens(text: str) -> int:
    return len(text) // 4 + 1


def _usage_path(brain_root: Path) -> Path:
    return managers_dir(brain_root) / "usage.md"


def _read_usage(brain_root: Path) -> dict[str, tuple[int, int, int]]:
    """date -> (reminder tokens, reminders sent, live chat tokens). Old lines have no live=."""
    try:
        lines = _usage_path(brain_root).read_text().splitlines()
    except (OSError, UnicodeDecodeError, ValueError):
        return {}
    out = {}
    for ln in lines:
        if m := _USAGE_LINE.match(ln):
            out[m.group(1)] = (int(m.group(2)), int(m.group(3)), int(m.group(4) or 0))
    return out


def load_usage(brain_root: Path, today: date) -> tuple[int, int]:
    """(tokens, reminders sent) for today. Live chat tokens are apart: see load_live."""
    t, r, _ = _read_usage(brain_root).get(today.isoformat(), (0, 0, 0))
    return t, r


def load_live(brain_root: Path, today: date) -> int:
    """Live chat tokens used today."""
    return _read_usage(brain_root).get(today.isoformat(), (0, 0, 0))[2]


@contextlib.contextmanager
def usage_lock(brain_root: Path):
    """Exclusive lock for any read-modify-write of usage.md (threads and processes)."""
    p = _usage_path(brain_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p.with_name(p.name + ".lock"), "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _add_usage_unlocked(brain_root: Path, today: date, tokens: int, reminders: int, live: int) -> None:
    data = _read_usage(brain_root)
    t, r, lv = data.get(today.isoformat(), (0, 0, 0))
    data[today.isoformat()] = (max(0, t + tokens), max(0, r + reminders), max(0, lv + live))
    keep = sorted(data)[-60:]
    lines = ["# Manager token usage (estimated, 4 characters per token)",
             f"# cap per day: {DAILY_TOKEN_CAP} (reminders), {LIVE_DAILY_CAP} (live chat)"]
    lines += [f"{d} tokens={data[d][0]} reminders={data[d][1]} live={data[d][2]}" for d in keep]
    p = _usage_path(brain_root)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n")
    os.replace(tmp, p)


def add_usage(brain_root: Path, today: date, tokens: int, reminders: int, live: int = 0) -> None:
    with usage_lock(brain_root):
        _add_usage_unlocked(brain_root, today, tokens, reminders, live)


def reserve_live(brain_root: Path, today: date, need: int, cap: int) -> bool:
    """Check the live cap and reserve `need` tokens in one locked step."""
    with usage_lock(brain_root):
        if load_live(brain_root, today) + need > cap:
            return False
        _add_usage_unlocked(brain_root, today, 0, 0, need)
        return True


# The only work project is EEN (Eagle Eye Networks). Freelance projects are not work.
_WORK_NAMES = {"videosearch", "eagle-eye-networks"}
_WORK_HEADER = re.compile(r"\bEEN\b|eagle eye", re.I)
# Freelance label (no behaviour change yet): project -> state.
# yt-automator-2-0 left this list 2026-11-11: repurposed as an active personal hobby project.
FREELANCE = {"vyoma": "active", "blue-ocean": "done", "emergein-ainvcf-app": "done"}


def freelance_state(project: str) -> str:
    """"active", "done" or "" (not a freelance project)."""
    return FREELANCE.get(project, "")


# A header line that says a project is NOT work ("EEN is the only work project") is no work marker.
_NOT_WORK = re.compile(r"only work project|\bnot (?:an? )?(?:EEN|work)\b|\bwrong\b", re.I)


def _note_header(note: str) -> str:
    """Title, Path and Status lines only (not long update paragraphs)."""
    out: list[str] = []
    for ln in note.splitlines()[:30]:
        t = ln.strip().replace("*", "")
        if t.startswith("# ") or re.match(r"(path|status)\s*:", t, re.I):
            out.append(t[:200])
    return "\n".join(out)


def is_een(brain_root: Path, project: str) -> bool:
    """EEN work project: by name, by folder under Eagle Eye Networks, or a note that
    says EEN or Eagle Eye in its own title, Path or Status line."""
    if project in _WORK_NAMES:
        return True
    path = project_paths(brain_root).get(project, "").lower()
    if "eagle eye" in path:
        return True
    try:
        raw = (brain_root / "projects" / f"{project}.md").read_text(errors="replace")
    except (OSError, ValueError):
        return False
    head = "\n".join(ln for ln in _note_header(raw).splitlines() if not _NOT_WORK.search(ln))
    return bool(_WORK_HEADER.search(head))


ABOUT_CHARS = 1500


def _section(lines: list[str], title: str) -> str:
    for i, ln in enumerate(lines):
        if ln.lstrip().startswith("#") and ln.lstrip("# ").strip().lower() == title:
            out: list[str] = []
            for nxt in lines[i + 1:]:
                if nxt.lstrip().startswith("#"):
                    break
                out.append(nxt)
            return "\n".join(out).strip()
    return ""


def _strip_front(text: str) -> str:
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                lines = lines[i + 1:]
                break
    while lines and (not lines[0].strip() or lines[0].lstrip().startswith("# ")):
        lines = lines[1:]
    return "\n".join(lines).strip()


def about(brain_root: Path, project: str, use_about_dir: bool = True) -> str:
    """What a project IS, never its status. Order: kai/about/<project>.md (skipped when
    use_about_dir is False), the brain note's "What it is" section, a `what:` field, the
    first prose paragraph. At most 1,500 chars. "" for work projects or when nothing is found."""
    try:
        _check_name(project)
        if is_een(brain_root, project):
            return ""
        f = brain_root / "kai" / "about" / f"{project}.md"
        if use_about_dir and f.is_file():
            body = _strip_front(f.read_text(errors="replace"))
            if body:
                return body[:ABOUT_CHARS]
        note_f = brain_root / "projects" / f"{project}.md"
        note = note_f.read_text(errors="replace") if note_f.is_file() else ""
        sec = _section(note.splitlines(), "what it is")
        if sec:
            return sec[:ABOUT_CHARS]
        for src in (managers_dir(brain_root) / f"{project}.md", note_f):
            if not src.is_file():
                continue
            for ln in src.read_text(errors="replace").splitlines():
                m = re.match(r"\s*what\s*:\s*(.+)", ln, re.I)
                if m:
                    return m.group(1).strip()[:ABOUT_CHARS]
        para: list[str] = []
        for ln in note.splitlines():
            t = ln.strip()
            if not t or t.startswith(("#", "-", "*", ">", "|", "---")) or \
                    re.match(r"\**(path|status|blocked on|next 3)\b", t, re.I):
                if para:
                    break
                continue
            para.append(t)
        return " ".join(para)[:ABOUT_CHARS]
    except (OSError, ValueError):
        return ""


# --- project files readers (block A3) -------------------------------------------

NOTE_CAP = 3000  # chars of facts one answer reads
NOTE_HEAD = 700  # chars kept from the top of a long note: title, status, path
_ISO_DATE = re.compile(r"\b(20\d\d-\d\d-\d\d)\b")


def kai_files(brain_root: Path, project: str) -> tuple[str | None, str | None]:
    """(kai.md text, next.md text or None) when kai.md exists and passes the checks.
    (None, None) when kai.md is missing, over a cap or invalid: callers use the brain note."""
    from . import project_files as pf

    try:
        kai = pf.read_kai(brain_root, project)
        if kai is None or pf.validate_kai(kai, project):
            return None, None
        try:
            nxt = pf.read_next(brain_root, project)
            if nxt is not None and pf.validate_next(nxt, project):
                nxt = None
        except (OSError, ValueError):
            nxt = None
        return kai, nxt
    except (OSError, ValueError):
        return None, None


def _file_updated(text: str | None) -> date | None:
    m = re.search(r"^updated: (\d{4}-\d{2}-\d{2})", text or "", re.M)
    return _d(m.group(1)) if m else None


def kai_glance(kai: str) -> str:
    from . import project_files as pf

    _, _, sec = pf._parse_kai(kai)
    return " ".join(" ".join(sec.get("At a glance", [])).split())


def next_open(nxt: str | None) -> list[str]:
    """Texts of the open items of a next.md, in file order."""
    from . import project_files as pf

    out = []
    for ln in (nxt or "").splitlines():
        mi = pf._ITEM.match(ln)
        if mi and mi.group(1) == " ":
            out.append(mi.group(2))
    return out


def note_newest(text: str, cap: int = NOTE_CAP) -> str:
    """A brain note cut to cap chars, keeping the top (title, status) and the NEWEST entries.
    Notes grow at the bottom, so a plain head cut hides the latest entry."""
    body = _strip_front(text)
    if len(body) <= cap:
        return body
    head = body[:min(NOTE_HEAD, cap // 3)]
    mark = "\n[older entries cut]\n"
    tail = body[-max(cap - len(head) - len(mark), 0):]
    nl = tail.find("\n")
    if 0 <= nl < 200:
        tail = tail[nl + 1:]
    return head + mark + tail


def note_as_of(text: str, mtime: date | None, today: date) -> date | None:
    """Newest dated entry in a note (not after today), else the file's date."""
    best = None
    for d in _ISO_DATE.findall(text):
        dd = _d(d)
        if dd and dd <= today and (best is None or dd > best):
            best = dd
    return best or mtime


def project_facts(brain_root: Path, project: str, today: date, cap: int = NOTE_CAP) -> str:
    """What Kai knows about a project, for an answer. kai.md and next.md when they are valid.
    Else the brain note's top and its NEWEST entries (bounded by cap). Starts with the
    'as of' date. Says so when the file is older than the project's last commit.
    '' when there is nothing. Never raises."""
    try:
        _check_name(project)
        folder = _folder_of(brain_root, project)
        commit = _last_commit_date(folder) if folder else None
        kai, nxt = kai_files(brain_root, project)
        if kai is not None:
            from . import project_files as pf

            _, head, sec = pf._parse_kai(kai)
            asof = _file_updated(kai)
            now = "; ".join(b[2:].strip() for b in sec.get("Now", []) if b.strip())
            blocked = " ".join(" ".join(sec.get("Blocked on", [])).split())
            lines = [f"Project file kai.md, as of {asof.isoformat() if asof else 'unknown date'}"
                     f" (kind {head.get('kind', '?')}):",
                     f"At a glance: {kai_glance(kai)}", f"Now: {now}", f"Blocked on: {blocked}"]
            items = next_open(nxt)
            if items:
                nd = _file_updated(nxt)
                lines.append(f"Next steps (next.md, as of {nd.isoformat() if nd else 'unknown date'}): "
                             + " | ".join(items[:5]))
            body = "\n".join(lines)[:cap]
            dates = [x for x in (asof, _file_updated(nxt) if items else None) if x]
            old = min(dates) if dates else None
            what = "kai.md"
        else:
            f = brain_root / "projects" / f"{project}.md"
            raw = f.read_text(errors="replace")
            mt = None
            try:
                from datetime import datetime
                mt = datetime.fromtimestamp(f.stat().st_mtime).date()
            except OSError:
                pass
            old = note_as_of(raw, mt, today)
            body = (f"Brain note, newest entry as of {old.isoformat() if old else 'unknown date'}:\n"
                    + note_newest(raw, cap))
            what = "the note's newest entry"
        if commit and old and old < commit:
            body = (f"WARNING: {what} ({old.isoformat()}) is older than the last commit "
                    f"({commit.isoformat()}). Say it may be out of date. Do not guess.\n" + body)
        return body
    except (OSError, ValueError):
        return ""


def glance(brain_root: Path, project: str) -> str:
    """One plain sentence about what the project is: kai.md, else the note. Never the about/ dir."""
    kai, _ = kai_files(brain_root, project)
    if kai is not None:
        return kai_glance(kai)
    return about(brain_root, project, use_about_dir=False)


def _plan_head(brain_root: Path, project: str, lines: int = PLAN_HEAD_LINES,
               chars: int | None = None) -> str:
    folder = project_paths(brain_root).get(project)
    if not folder:
        return ""
    try:
        with open(os.path.join(folder, "BUILD_PLAN.md"), errors="replace") as f:
            head = "".join(line for _, line in zip(range(lines), f))
            return head if chars is None else head[:chars]
    except OSError:
        return ""


DIGEST_CHARS = 800


def _clip(text: str, n: int) -> str:
    text = _one_line(text.replace("**", "")).strip(" -*\t")
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


_DIRECTION = re.compile(r"^\**Direction[^:\n]*:\**\s*(.+)$", re.M | re.I)
DIRECTION_CHARS = 250
DECISION_CHARS = 300


def direction_lines(brain_root: Path, project: str) -> list[str]:
    """["Direction: ...", "Decisions: ..."] from the project note: the Direction header line
    and the last lines of the end-of-file "## Decisions" section. Each only if it exists."""
    try:
        text = (brain_root / "projects" / f"{project}.md").read_text(errors="replace")
    except (OSError, ValueError):
        return []
    out: list[str] = []
    m = _DIRECTION.search(text)
    if m:
        out.append("Direction: " + _clip(m.group(0).split(":", 1)[1].replace("**", ""), DIRECTION_CHARS))
    body = _section(text.splitlines(), "decisions")
    rows = [ln.strip(" -*\t") for ln in body.splitlines() if ln.strip()]
    if rows:
        keep = " | ".join(_clip(r, 140) for r in rows[-4:])
        out.append("Decisions: " + (keep if len(keep) <= DECISION_CHARS else keep[-DECISION_CHARS:]))
    return out


def digest(brain_root: Path, project: str) -> str:
    """Short no-model summary of a brain note: "What:" (the H1 title), first lines under
    "Current state", the "Blocked on:" line, the "Next 3:" line, cut at 800 chars. The
    Direction header line and the end-of-file Decisions come after, each its own budget.
    Never raises."""
    try:
        text = (brain_root / "projects" / f"{project}.md").read_text(errors="replace")
        lines = text.splitlines()
        what = ""
        for ln in lines:
            if ln.startswith("# "):
                what = "What: " + _one_line(ln[2:])[:120]
                break
        parts: list[str] = []
        for i, ln in enumerate(lines):
            if ln.lstrip().startswith("#") and "current state" in ln.lower():
                for nxt in lines[i + 1:]:
                    if nxt.lstrip().startswith("#"):
                        break
                    if nxt.strip() and len(parts) < 3:
                        parts.append(_clip(nxt, 150))
                break
        flat = text.replace("**", "")
        mb = re.search(r"Blocked on:[^\n]*", flat)
        if mb:
            parts.append(_clip(re.split(r"Next 3\b", mb.group(0))[0], 150))
        mn = re.search(r"Next 3\b[^:\n]*:[^\n]*", flat)
        if mn:
            parts.append(_clip(mn.group(0), 250))
        if parts:
            core = "\n".join(([what] if what else []) + parts)[:DIGEST_CHARS]
        else:
            body = "\n".join(lines[1:] if lines and lines[0].startswith("#") else lines).strip()
            core = "\n".join(([what] if what else []) + ([body] if body else []))[:DIGEST_CHARS]
        extra = direction_lines(brain_root, project)
        if not extra:
            return core
        head, _, rest = core.partition("\n") if core.startswith("What:") else ("", "", core)
        direction = [x for x in extra if x.startswith("Direction:")]
        decisions = [x for x in extra if x.startswith("Decisions:")]
        return "\n".join(filter(None, [head] + direction + [rest] + decisions))
    except (OSError, ValueError):
        return ""


def template_reminder(m: Manager) -> str:
    return {
        "active": f"A session in {m.project} just ended. Anything to record?",
        "stale": f"{m.project} is stale. Still parked, or time to pick it up?",
        "blocked": f"{m.project} is blocked. Is it still blocked?",
        "completed": f"{m.project} is done. Anything to add?",
    }.get(m.band, f"Check in on {m.project}.")


def make_reminder(brain_root: Path, m: Manager, chain, today: date) -> tuple[str | None, int]:
    """(text, tokens spent). EEN projects and provider failures use a template, zero
    tokens. Returns (None, 0) when the daily cap would be crossed (caller skips)."""
    from .providers import ChatMessage

    if is_een(brain_root, m.project):
        return f"Check in on {m.project}.", 0
    user = f"Manager file:\n{render(m)}"
    plan = _plan_head(brain_root, m.project)
    if plan:
        user += f"\nBUILD_PLAN.md (first {PLAN_HEAD_LINES} lines):\n{plan}"
    user += f"\nBand: {m.band}. Write the reminder."
    need = est_tokens(_SYSTEM) + est_tokens(user) + OUTPUT_RESERVE
    if load_usage(brain_root, today)[0] + need > DAILY_TOKEN_CAP:
        return None, 0
    try:
        reply = chain.complete("cheap", _SYSTEM, [ChatMessage("user", user)])
    except Exception:  # any provider failure degrades to the template
        return template_reminder(m), 0
    line = _one_line(str(reply or "").splitlines()[0] if str(reply or "").strip() else "")
    if not line:
        return template_reminder(m), 0
    return line[:MAX_REMINDER_CHARS], est_tokens(_SYSTEM) + est_tokens(user) + est_tokens(line)


# --- delivery, throttle, deferred reminders (task 5) -------------------------

MAX_REMINDERS_PER_DAY = 2
MAX_STALE_NEW_PER_DAY = 2  # new stale-project reminders a day, longest stale first (2026-11-26)


def _log(msg: str) -> None:
    print(f"managers: {msg}", flush=True)


class _LazyChain:
    """Builds the provider chain on the first model call, so a tick with no due nudge stays zero LLM."""

    def __init__(self, get_chain):
        self._get = get_chain
        self._chain = None

    def complete(self, *args, **kwargs):
        if self._chain is None:
            self._chain = self._get()
        return self._chain.complete(*args, **kwargs)


def _nudge_alert(_text: str) -> bool:
    from . import ntfy

    return ntfy.alert("Kai has a reminder")


def _nudge_tick(brain_root: Path, now, get_chain, notify, present_fn, send_card=None) -> None:
    """Smart reminders: send every due nudge. Never raises, never blocks the manager tick."""
    try:
        from . import nudge_send

        nudge_send.send_due(
            brain_root, now, _LazyChain(get_chain),
            send_card=send_card, notify=notify, present=present_fn, alert=_nudge_alert)
    except Exception as exc:
        _log(f"nudges failed: {type(exc).__name__}")


def tick(brain_root: Path, now, get_chain, notify, place_fn, present_fn=None,
         nudge_send_card=None) -> list[str]:
    """One heartbeat. Not present (display asleep or screen locked): do nothing at all,
    managers stay due and the next tick after he returns sends. Zero LLM unless a manager is due. `get_chain()` builds the
    provider chain lazily, `notify(title, body)` shows a notification, `place_fn()`
    returns "home"/"office"/"other" and is only called when something is deferred.
    State is saved before each notification, so a restart never fires twice."""
    if present_fn is None:
        from . import presence

        present_fn = presence.is_present
    # Nudges go first and do not need him present: the phone card is sent anyway,
    # and the Mac banner only shows when present_fn() is true.
    _nudge_tick(brain_root, now, get_chain, notify, present_fn, nudge_send_card)
    if not present_fn():
        return []
    today = now.date()
    try:
        for project, band, _touched in seed(brain_root, today):
            _log(f"new manager for {project} ({band})")
    except Exception as exc:
        _log(f"seed failed: {exc}")
    ingest_markers(brain_root, today)
    items = list_managers(brain_root, today)
    sent_before = load_usage(brain_root, today)[1]
    room = MAX_REMINDERS_PER_DAY - sent_before
    fired: list[str] = []
    if room > 0:
        fired = _send_new(brain_root, now, items, room, get_chain, notify, place_fn)
    _send_repeats(brain_root, now, notify)
    return fired


def is_real_question(text: str) -> bool:
    """A phone alert is for a question he can answer. A plain status line or reminder has no "?"."""
    return "?" in (text or "")


def _ntfy_ask(projects: list[str] | None = None, repeat: bool = False) -> None:
    """Fixed generic phone alert (one per tick), only if the Mac is idle. Never raises."""
    try:
        from . import ntfy
        if projects is None:
            ntfy.alert_ask()
        else:
            ntfy.alert_ask(projects, repeat=repeat)
    except Exception as exc:
        _log(f"ntfy failed: {type(exc).__name__}")


def _send_new(brain_root, now, items, room, get_chain, notify, place_fn) -> list[str]:
    today = now.date()

    cands: list[tuple[date, str, str, Manager]] = []
    for m in items:
        if m.band == "hard_completed":
            continue
        if m.deferred:
            cands.append((m.deferred_since or m.last_contact or today, m.project, "home", m))
        elif (since := due_since(m, today)) is not None:
            if m.band == "stale":  # longest stale (oldest activity) first, not oldest due date
                since = band_evidence(brain_root, m) or m.last_contact or date.min
            cands.append((since, m.project, "remind", m))
    cands.extend(_suggestion_candidates(items, today))
    cands.sort(key=lambda c: (c[0], c[1]))

    stale_left = MAX_STALE_NEW_PER_DAY - sum(
        1 for m in items if m.band == "stale" and m.last_reminded == today)
    at_home: bool | None = None
    chain = None
    chain_tried = False
    fired: list[str] = []
    asked: list[str] = []  # projects whose new text is a real question: one phone alert for the tick
    for _since, project, kind, m in cands:
        if room <= 0:
            break
        tokens = 0
        if kind == "home":
            if at_home is None:
                try:
                    at_home = place_fn() == "home"
                except Exception as exc:
                    _log(f"place read failed: {exc}")
                    at_home = False
            if not at_home:
                continue
            text = m.deferred_text or template_reminder(m)
            m.deferred, m.deferred_text, m.deferred_since = False, "", None
            m.last_reminded = today
        elif kind == "suggest":
            text = _suggestion_text(m, today)
            m.suggested = today
        else:
            if m.band == "stale":
                if stale_left <= 0:
                    continue  # waits for tomorrow
            if not chain_tried and not is_een(brain_root, project):
                chain_tried = True
                try:
                    chain = get_chain()
                except Exception as exc:
                    _log(f"no provider chain: {exc}")
            text, tokens = make_reminder(brain_root, m, chain, today)
            if text is None:
                _log(f"token cap reached, skipping {project}")
                continue
            m.last_reminded = today
            m.session_pending = False
            m.pending.append(f"{today.isoformat()}: {text}")
        save_manager(brain_root, m)
        set_ask(brain_root, project, text, notified=now)  # saved before the banner
        add_usage(brain_root, today, tokens, 1)
        room -= 1
        if kind == "remind" and m.band == "stale":
            stale_left -= 1
        try:
            notify(f"Kai: {project}", text)
            fired.append(project)
            if is_real_question(text):
                asked.append(project)
        except Exception as exc:
            _log(f"notification failed for {project}: {exc}")
    if asked:
        _ntfy_ask(asked)
    return fired


REPEAT_MINUTES = 60
_BANNER_NAMES = 4


def _banner(waiting: list[Manager]) -> tuple[str, str]:
    if len(waiting) == 1:
        return f"Kai: {waiting[0].project}", waiting[0].ask
    names = [m.project for m in waiting]
    shown = ", ".join(names[:_BANNER_NAMES])
    if len(names) > _BANNER_NAMES:
        shown += f" and {len(names) - _BANNER_NAMES} more"
    return "Kai", f"{len(names)} managers are waiting: {shown}"


def _send_repeats(brain_root: Path, now, notify) -> list[str]:
    """Repeat un-acked asks (stored text, zero tokens, not counted in the daily limit).
    One banner for all. State is saved before the banner, so a restart never doubles it."""
    from datetime import timedelta

    today = now.date()
    waiting = [m for m in list_managers(brain_root, today)
               if m.ask and not m.acked and m.last_notified is not None
               and now - m.last_notified >= timedelta(minutes=REPEAT_MINUTES)]
    if not waiting:
        return []
    waiting.sort(key=lambda m: (m.ask_since or date.min, m.project))
    for m in waiting:
        m.last_notified = now
        save_manager(brain_root, m)
    title, body = _banner(waiting)
    try:
        notify(title, body)
    except Exception as exc:
        _log(f"repeat notification failed: {exc}")
        return []
    _ntfy_ask([m.project for m in waiting if is_real_question(m.ask)], repeat=True)
    return [m.project for m in waiting]


SUGGEST_AFTER_DAYS = 25
SUGGEST_REPEAT_DAYS = 7


def _suggestion_candidates(items, today):
    """Active managers with no contact for 25+ days. Kai only asks; the band
    changes when he replies."""
    from datetime import timedelta

    out = []
    for m in items:
        if m.band != "active" or m.deferred or m.session_pending or m.last_contact is None:
            continue
        if (today - m.last_contact).days < SUGGEST_AFTER_DAYS:
            continue
        if m.suggested and (today - m.suggested).days < SUGGEST_REPEAT_DAYS:
            continue
        out.append((m.last_contact + timedelta(days=SUGGEST_AFTER_DAYS), m.project, "suggest", m))
    return out


def _suggestion_text(m, today):
    days = (today - m.last_contact).days
    return (f"No work for {days} days. Move {m.project} to stale? "
            f"Reply: agentic managers reply {m.project} stale")


# --- status (task 7) ---------------------------------------------------------

def next_due_text(m: Manager, today: date) -> str:
    from datetime import timedelta

    if m.band == "hard_completed":
        return "never"
    if m.deferred:
        return "at home"
    if m.band == "active":
        return "due now" if due_since(m, today) else "after next session"
    base = m.last_reminded or m.last_contact
    days = CADENCE_DAYS.get(m.band)
    if base is None or days is None:
        return "unknown"
    when = base + timedelta(days=days)
    return "due now" if when <= today else when.isoformat()


def status_text(brain_root: Path, today: date) -> str:
    items = list_managers(brain_root, today)
    if not items:
        return "no managers yet, run: agentic managers seed"
    rows = [("project", "band", "last contact", "last reminded", "next")]
    for m in items:
        rows.append((m.project, m.band, _fmt_d(m.last_contact), _fmt_d(m.last_reminded),
                     next_due_text(m, today)))
    widths = [max(len(r[i]) for r in rows) for i in range(5)]
    lines = ["  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in rows]
    tokens, sent = load_usage(brain_root, today)
    lines.append("")
    lines.append(f"tokens today: {tokens} of {DAILY_TOKEN_CAP}")
    lines.append(f"reminders today: {sent} of {MAX_REMINDERS_PER_DAY}")
    return "\n".join(lines)


# --- seed and reply (task 9) -------------------------------------------------

STALE_AFTER_DAYS = 30
REPLY_WORDS = ("active", "stale", "blocked", "done", "closed", "home")


def _last_commit_date(folder: str) -> date | None:
    """Date of the last git commit touching the folder, or None (no folder, not a repo)."""
    import subprocess
    from datetime import datetime

    if not os.path.isdir(folder):
        return None
    try:
        r = subprocess.run(["git", "-C", folder, "log", "-1", "--format=%cI", "--", "."],
                           capture_output=True, text=True, timeout=10)
        out = r.stdout.strip()
        return datetime.fromisoformat(out).date() if r.returncode == 0 and out else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _folder_of(brain_root: Path, project: str) -> str:
    """The project's folder: the note's Path line, else the shared resolver. '' when none."""
    folder = project_paths(brain_root).get(project)
    if folder and os.path.isdir(folder):
        return folder
    from . import project_files

    try:
        return project_files.resolve_folder(brain_root, project)
    except (OSError, ValueError):
        return folder or ""


def last_touch(brain_root: Path, project: str) -> date | None:
    """Later of the last git commit and the brain note's modified date."""
    from datetime import datetime

    days: list[date] = []
    try:
        days.append(datetime.fromtimestamp((brain_root / "projects" / f"{project}.md").stat().st_mtime).date())
    except OSError:
        pass
    folder = _folder_of(brain_root, project)
    if folder and (c := _last_commit_date(folder)):
        days.append(c)
    return max(days) if days else None


# --- computed band (block A2) --------------------------------------------------

ACTIVE_DAYS = 14
COOLING_DAYS = 30


def band_for_days(days: int) -> str:
    return "active" if days <= ACTIVE_DAYS else "cooling" if days <= COOLING_DAYS else "stale"


def band_evidence(brain_root: Path, m: Manager) -> date | None:
    """Newest of: last git commit (via the folder resolver), last session end, last build
    start. None when the project has no folder or no dates. Note file dates do not count."""
    folder = _folder_of(brain_root, m.project)
    if not folder:
        return None
    from . import builds

    days: list[date] = []
    if c := _last_commit_date(folder):
        days.append(c)
    if m.last_session:
        days.append(m.last_session)
    try:
        for job in builds.list_jobs(brain_root, m.project):
            if d := _d(job.started[:10]):
                days.append(d)
    except (OSError, ValueError):
        pass
    return max(days) if days else None


def computed_band(brain_root: Path, m: Manager, today: date) -> str | None:
    """The band the dates give, or None when a pin (blocked, completed, hard_completed) wins."""
    if m.band in PINNED_BANDS:
        return None
    touched = band_evidence(brain_root, m)
    return "unknown" if touched is None else band_for_days(max((today - touched).days, 0))


def band_disagreements(brain_root: Path, today: date) -> list[tuple[str, str, str]]:
    """(project, stored band, computed band) for every unpinned manager that disagrees. Read-only."""
    out = []
    for m in list_managers(brain_root, today):
        want = computed_band(brain_root, m, today)
        if want is not None and want != m.band:
            out.append((m.project, m.band, want))
    return out


def refresh_bands(brain_root: Path, today: date) -> list[tuple[str, str, str]]:
    """Write the computed band into each unpinned manager file. Returns the changes."""
    changes = band_disagreements(brain_root, today)
    for project, _old, new in changes:
        m = load_manager(brain_root, project, today)
        if m.band in PINNED_BANDS:
            continue
        m.band = new
        save_manager(brain_root, m)
    return changes


def seed(brain_root: Path, today: date) -> list[tuple[str, str, date]]:
    """One manager file per ~/brain/projects/*.md that has none. More than 30 days since
    the last touch = stale, else active. Hidden projects still get a file. Existing
    files are never overwritten. Returns (project, band, last touch) for new files."""
    out = []
    for note in sorted((brain_root / "projects").glob("*.md")):
        project = note.stem
        try:
            _check_name(project)
        except ValueError:
            continue
        if _path(brain_root, project).exists():
            continue
        touched = last_touch(brain_root, project) or today
        band = "stale" if (today - touched).days > STALE_AFTER_DAYS else "active"
        save_manager(brain_root, Manager(project=project, band=band, last_contact=touched))
        out.append((project, band, touched))
    return out


def reply(brain_root: Path, project: str, word: str, today: date) -> str:
    """Apply his answer. Raises ValueError for an unknown project or word."""
    _check_name(project)
    if word not in REPLY_WORDS:
        raise ValueError(f"unknown word {word!r}, use one of: {', '.join(REPLY_WORDS)}")
    if not (brain_root / "projects" / f"{project}.md").exists() and not _path(brain_root, project).exists():
        raise ValueError(f"no project {project!r}")
    if word in ("done", "closed"):
        from . import builds  # lazy: builds imports managers

        if jobs := builds.open_jobs(brain_root, project):
            raise ValueError(f"{project} has a build job: {jobs[0].request}, "
                             f"{jobs[0].status}, waiting for you.")
    m = load_manager(brain_root, project, today)
    if word == "home":
        if m.band == "hard_completed":
            return f"{project} is closed. Nothing to defer."
        last = m.pending[-1] if m.pending else ""
        text = re.sub(r"^\d{4}-\d{2}-\d{2}:\s*", "", last) or template_reminder(m)
        m.deferred, m.deferred_text, m.deferred_since = True, text, today
        m.ask, m.ask_since, m.acked = "", None, True
        save_manager(brain_root, m)
        return f"{project}: will remind you next time you are home."
    band = {"active": "active", "stale": "stale", "blocked": "blocked",
            "done": "completed", "closed": "hard_completed"}[word]
    m.band = band
    m.status_set = today
    m.pending, m.session_pending, m.ask, m.ask_since = [], False, "", None
    m.acked = True
    m.deferred, m.deferred_text, m.deferred_since = False, "", None
    if band == "active":
        m.last_contact = today
    elif band != "hard_completed":
        m.last_reminded = today  # cadence restarts from his answer
    save_manager(brain_root, m)
    return f"{project}: band is now {band}."


# --- asks, deadlines, green light (meeting room) -----------------------------

def _known(brain_root: Path, project: str) -> None:
    _check_name(project)
    if not (brain_root / "projects" / f"{project}.md").exists() and not _path(brain_root, project).exists():
        raise ValueError(f"no project {project!r}")


def set_ask(brain_root: Path, project: str, text: str, notified: datetime | None = None) -> None:
    """A new ask is un-acked. `notified` is when it is about to reach his screen."""
    m = load_manager(brain_root, project, date.today())
    m.ask = _one_line(text)
    m.ask_since = date.today() if m.ask else None
    if m.ask:
        m.acked, m.last_notified = False, notified
    save_manager(brain_root, m)


def ack_project(brain_root: Path, project: str, today: date) -> bool:
    """Stop repeating this project's ask. The ask text stays. True when it changed."""
    m = load_manager(brain_root, project, today)
    if m.ask and not m.acked:
        m.acked = True
        save_manager(brain_root, m)
        return True
    return False


def ack_all(brain_root: Path, today: date) -> list[str]:
    """Ack every current ask. Returns the projects that changed."""
    return [m.project for m in list_managers(brain_root, today)
            if m.ask and not m.acked and ack_project(brain_root, m.project, today)]


def clear_ask(brain_root: Path, project: str) -> None:
    m = load_manager(brain_root, project, date.today())
    if m.ask:
        m.ask, m.ask_since = "", None
        save_manager(brain_root, m)


def add_deadline(brain_root: Path, project: str, due: date, text: str) -> None:
    m = load_manager(brain_root, project, date.today())
    m.deadlines.append(f"{due.isoformat()} {_one_line(text)}".strip())
    m.deadlines.sort()
    save_manager(brain_root, m)


def green(brain_root: Path, project: str, word: str, today: date) -> str:
    """Record his green light. Yes: note it, clear the ask. Stop: park as blocked.
    Starting a work session is phase 4 and not built. Raises ValueError."""
    _known(brain_root, project)
    if word not in GREEN_WORDS:
        raise ValueError(f"unknown word {word!r}, use yes or stop")
    m = load_manager(brain_root, project, today)
    m.green_light, m.ask, m.ask_since, m.acked = word, "", None, True
    if word == "stop":
        m.band = "blocked"
        m.last_reminded = today
    save_manager(brain_root, m)
    return f"{project}: green light {word}." + (" Parked as blocked." if word == "stop" else "")
