"""Kai hands v3: plate, tasks and calendar. Handlers write no log row, so no task or event text is logged."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from .brain import BrainStore
from .config import brain_root
from .hands_store import ArgError, HandsError
from .plate import build_plate
from .task_model import CATEGORIES, Task

DENIED = "Calendar access is off for Kai"
TOP = 5


def _read_calendar(start_date: date, days: int) -> list:
    from .calendar_source import fetch_events_range
    return fetch_events_range(start_date, days)


def _create_event(title: str, start: datetime, end: datetime) -> str:
    from .calendar_write import create_event
    return create_event(title, start, end)


CALENDAR_READER = _read_calendar  # tests replace these three
EVENT_CREATOR = _create_event
NOW = datetime.now


def _is_denied(exc: Exception) -> bool:
    return type(exc).__name__ in ("CalendarAccessDenied", "CalendarWriteDenied")


def _clean_text(tool: str, value) -> str:
    text = value.strip() if isinstance(value, str) else ""
    if not text:
        raise HandsError(f"{tool}: text is empty")
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        raise HandsError(f"{tool}: text has control characters")
    return text


def _whole(tool: str, key: str, value, low: int, high: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise HandsError(f"{tool}: {key} must be a whole number from {low} to {high}")
    return value


def _iso(tool: str, value) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise HandsError(f"{tool}: time must be ISO, like 2026-11-20T15:30:00") from None


def _read(start_date: date, days: int) -> list:
    try:
        return CALENDAR_READER(start_date, days)
    except Exception as exc:
        if _is_denied(exc):
            raise HandsError(DENIED) from None
        raise


# ---- plate ----
def _short(text: str, limit: int = 60) -> str:
    """A banner holds about 200 characters, so each task gets one short line."""
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def plate(args: dict) -> str:
    now = NOW()
    store = BrainStore(brain_root())
    try:
        events, events_line = _read(now.date(), 1), None
    except HandsError as exc:
        events, events_line = [], str(exc)
    p = build_plate(store, brain_root(), events, now.date())
    tasks = [_short(t.text) for _, _, t in (p.overdue + p.due_today)[:TOP]]
    if events_line is None:
        ahead = [e for e in p.events if e.end > now]  # finished events drop; one in progress stays
        events_line = "; ".join(f"{e.start:%H:%M} {e.title}" for e in ahead[:TOP]) or "none"
    return f"Tasks: {'; '.join(tasks) or 'none'}\nEvents: {events_line}"


# ---- notes to Kai ----
def note_to_kai(args: dict) -> str:
    """Save feedback or a wish for Kai herself. The log study reads this file."""
    text = _clean_text("note_to_kai", args.get("text"))
    path = brain_root() / "kai" / "notes_to_kai.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(f"- {NOW():%Y-%m-%d %H:%M} {' '.join(text.split())}\n")
    return "Noted for Kai"


# ---- tasks ----
def add_task(args: dict) -> str:
    category = args.get("category")
    if category not in CATEGORIES:
        raise HandsError(f"add_task: category must be one of {', '.join(CATEGORIES)}")
    text = _clean_text("add_task", args.get("text"))
    due = None
    if "due" in args:
        try:
            due = date.fromisoformat(args["due"])
        except (TypeError, ValueError):
            raise HandsError("add_task: due must be a date like 2026-11-20") from None
    BrainStore(brain_root()).add(Task(text=text, due=due), category)
    return f"Added: {text}" + (f" (due {due.isoformat()})" if due else "")


# ---- calendar ----
def next_event(args: dict) -> str:
    days = _whole("next_event", "days", args.get("days"), 1, 7)
    now = NOW()
    events = sorted((e for e in _read(now.date(), days) if e.start >= now), key=lambda e: e.start)
    if not events:
        return f"No events in the next {days} days"
    shown = "\n".join(f"{e.start:%a %H:%M} {e.title}" for e in events[:3])
    more = len(events) - 3
    return shown + (f"\nand {more} more" if more > 0 else "")


def add_event(args: dict) -> str:
    title = _clean_text("add_event", args.get("title"))
    minutes = _whole("add_event", "minutes", args.get("minutes"), 1, 1440)
    start = _iso("add_event", args.get("start"))
    if start.tzinfo is not None or start <= NOW():
        raise HandsError("add_event: start must be in the future")
    try:
        EVENT_CREATOR(title, start, start + timedelta(minutes=minutes))
    except Exception as exc:
        if _is_denied(exc):
            raise HandsError(DENIED) from None
        raise
    return f"Added: {title} {start:%a %H:%M}"


# ---- project files and builds (block A4) ----
# Spec: docs/superpowers/specs/2026-11-26-kai-project-files-design.md. The model picks the tool and the
# project from Data. Code reads the files and writes the reply: no model call, no match on his words.
# The first line of each result is short (12 words or fewer) because the phone speaks only that line.
SPOKEN_WORDS = 12


def _last_commit(folder: str) -> date | None:
    import subprocess

    try:
        r = subprocess.run(["git", "-C", folder, "log", "-1", "--format=%cs"],
                           capture_output=True, text=True, timeout=5)
        return date.fromisoformat(r.stdout.strip()) if r.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


LAST_COMMIT = _last_commit  # tests replace this: folder -> date or None


def _arg_text(tool: str, key: str, value) -> str:
    """Like _clean_text, but a bad value is an ArgError, so hands retries once with the error."""
    try:
        return _clean_text(tool, value)
    except HandsError as exc:
        raise ArgError(str(exc).replace("text", f"arg {key!r}", 1)) from None


def _project(tool: str, args: dict) -> tuple[str, str]:
    """(slug, folder) of a project on Data's list. A name off the list is an ArgError (one retry)."""
    from .hands_tools import _norm, _project as pick
    name, folder = pick(tool, _arg_text(tool, "project", args.get("project")))
    return _norm(name), folder


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value).split()[0])
    except (ValueError, IndexError):
        return None


def _fit(first: str, tail: str) -> str:
    """first + tail when the whole line stays within the spoken limit, else first alone."""
    return f"{first} {tail}" if tail and len((first + " " + tail).split()) <= SPOKEN_WORDS else first


def _band(brain: Path, slug: str, today: date) -> str:
    from . import managers
    try:
        if not managers._path(brain, slug).exists():
            return ""
        return managers.load_manager(brain, slug, today).band.replace("_", " ")
    except (OSError, ValueError):
        return ""


def _read_file(reader, brain: Path, slug: str, name: str) -> tuple[str | None, str]:
    """(text, problem). Text is None when the file is missing or cannot be read."""
    from .project_files import ProjectFileError
    try:
        text = reader(brain, slug)
    except ProjectFileError:
        return None, f"I cannot read {name}: it is over its size limit."
    except OSError:
        return None, f"I cannot read {name}."
    return text, "" if text is not None else f"There is no {name} yet."


def _open_items(text: str) -> list[str]:
    from .project_files import _ITEM
    items = []
    for ln in text.splitlines():
        m = _ITEM.match(ln.strip())
        if m and m.group(1) == " ":
            items.append(f"{m.group(2)} (size {m.group(3)})")
    return items


def project_status(args: dict) -> str:
    """Answer about one project from kai.md and next.md plus its band. Says "as of <date>" and says when a
    file is missing or older than the last commit. No model call."""
    from . import project_files as pf
    slug, folder = _project("project_status", args)
    brain, today = brain_root(), NOW().date()
    if _work_refusal(brain, slug, folder):
        return "work project: no project files"
    band = _band(brain, slug, today)
    kai, kai_problem = _read_file(pf.read_kai, brain, slug, "kai.md")
    nxt, nxt_problem = _read_file(pf.read_next, brain, slug, "next.md")
    commit = LAST_COMMIT(folder) if folder else None
    items = _open_items(nxt) if nxt else []
    if kai is None:
        first = (f"{slug} has no status file yet." if kai_problem.startswith("There is no")
                 else f"{slug}: I cannot read the status file.")
        if band:
            first += f" Band {band}."
        lines = [_fit(first, f"Next: {items[0].rsplit(' (size', 1)[0]}." if items else ""), kai_problem]
    else:
        _, head, sec = pf._parse_kai(kai)
        as_of = _day(head.get("updated", ""))
        first = f"{slug}: {band + ', ' if band else ''}as of {as_of.isoformat() if as_of else 'an unknown date'}."
        old = bool(commit and (as_of is None or as_of < commit))
        if old:
            first = first[:-1] + ", older than the last commit."
        lines = [_fit(first, f"Next: {items[0].rsplit(' (size', 1)[0]}." if items else ""),
                 "Glance: " + " ".join(" ".join(sec.get("At a glance", [])).split()),
                 "Now: " + "; ".join(ln.removeprefix("- ") for ln in sec.get("Now", [])),
                 "Blocked: " + " ".join(" ".join(sec.get("Blocked on", [])).split())]
        if old:
            lines.insert(1, f"Last commit {commit.isoformat()}; the status is from {as_of.isoformat() if as_of else 'an unknown date'}.")
    if nxt is None:
        lines.append(nxt_problem + " No next step listed." if kai is not None else "No next step listed.")
    elif not items:
        lines.append("No open next steps.")
    else:
        n_old = _day(nxt.splitlines()[1].removeprefix("updated:").strip()) if len(nxt.splitlines()) > 1 else None
        tail = f" (next.md as of {n_old.isoformat()}, older than the last commit)" if n_old and commit and n_old < commit else ""
        lines.append("Next: " + "; ".join(items[:3]) + tail)
    return "\n".join(ln for ln in lines if ln.strip() and not ln.endswith(": "))


PLAN_TEXT = "New branch, run the project's tests, never pushed. Sonnet, $5 cap."


def _work_refusal(brain: Path, slug: str, folder: str) -> str:
    """The work-project guard: a plain reason when the project is work (EEN, eagle eye folder, kind work), else ''."""
    from . import managers, project_files as pf
    why = f"{slug} is a work project."
    if managers.is_een(brain, slug) or "eagle eye" in folder.lower():
        return why
    try:
        kai = pf.read_kai(brain, slug)
    except (pf.ProjectFileError, OSError):
        kai = None
    head = pf._parse_kai(kai)[1] if kai else {}
    return why if head.get("kind") == "work" else ""


def _refusal(brain: Path, slug: str, folder: str) -> str:
    """A plain reason this project is never built, else ''."""
    from . import project_files as pf, release, room_router
    if _work_refusal(brain, slug, folder):
        return f"{slug} is a work project. I do not build work projects."
    try:
        kai = pf.read_kai(brain, slug)
    except (pf.ProjectFileError, OSError):
        kai = None
    head = pf._parse_kai(kai)[1] if kai else {}
    if release._skip_path(slug, folder):
        return f"{slug} is on my never-push list. I do not build it."
    if head.get("visibility") == "local-only":
        return f"{slug} is local-only. I do not build it."
    return room_router.cannot_build(brain, slug)


def build_propose(args: dict) -> str:
    """Save a plan as a job waiting for his yes. Nothing runs: no branch, no process, no model call.
    A card and the approval come in block A5. change is optional: left out, the first open next step is used."""
    from . import builds, project_files as pf
    slug, folder = _project("build_propose", args)
    brain = brain_root()
    if why := _refusal(brain, slug, folder):
        return why
    if jobs := builds.open_jobs(brain, slug):
        return f"{slug} already has a build ({jobs[0].status})."
    if "change" in args:
        change = _arg_text("build_propose", "change", args["change"])  # blank is an error, never a guess
    else:
        try:
            nxt = pf.read_next(brain, slug)
        except (pf.ProjectFileError, OSError):
            nxt = None
        items = _open_items(nxt) if nxt else []
        if not items:
            return f"{slug} has no next step listed. Say what to build."
        change = items[0].rsplit(" (size", 1)[0]
    builds.propose_job(brain, slug, " ".join(change.split()), PLAN_TEXT, NOW().isoformat(timespec="seconds"))
    return (f"Build plan saved for {slug}, waiting for your yes.\nChange: {' '.join(change.split())}\n"
            f"Not started. Branch only, ${builds.CAPS['sonnet']} cap, never pushed.")


def build_start(args: dict) -> str:
    """Start the plan waiting for this project (his yes). Same start path as the room's yes."""
    from . import builds, room_router
    slug, _folder = _project("build_start", args)
    brain = brain_root()
    if not builds.waiting_jobs(brain, slug):
        return f"No plan is waiting for {slug}."
    text, _rows = room_router.confirm_project(brain, slug, "yes")
    return text


def _pick_build(tool: str, args: dict, statuses: tuple, what: str, many: str):
    """G3: the job a build_* tool acts on. With a project, that project's jobs. Without one, the only
    project with a matching job. Returns (slug, job, None), or (None, None, reply) for none or several."""
    from . import builds
    brain = brain_root()
    slug = _project(tool, args)[0] if args.get("project") else None
    for p in {j.project for j in builds.list_jobs(brain, slug) if j.status == "running"}:
        builds.open_jobs(brain, p)  # a running job with a dead process becomes failed
    hits = [j for j in builds.list_jobs(brain, slug) if j.status in statuses]
    names = sorted({j.project for j in hits})
    if not hits:
        return None, None, (f"{slug} has no {what}." if slug else f"No {what}.")
    if len(names) > 1:
        return None, None, f"{len(names)} builds {many}: {', '.join(names)}. Which project?"
    return names[0], max(hits, key=lambda j: j.started), None


def build_approve(args: dict) -> str:
    """His yes or no to the command a build asked to run. Uses the same card the phone shows, so the
    command is bound by its sha: if it changed, nothing runs. project is optional (G3)."""
    import time
    from . import builds
    answer = str(args.get("answer", "")).strip().lower()
    if answer not in ("yes", "no"):
        raise ArgError("build_approve: answer must be yes or no")
    slug, job, reply = _pick_build("build_approve", args, (builds.NEEDS_APPROVAL,),
                                  "command waiting for approval", "wait for approval")
    if job is None:
        return reply
    brain = brain_root()
    now = time.time()
    builds.issue_cards(brain, now)  # makes the card if the phone never got one
    cards = builds._load_cards(brain)
    cid = next((k for k, c in cards.items() if c.get("kind") == "build_command" and c.get("job_id") == job.id
                and not c.get("used") and builds._sha(job.pending_command) == c.get("cmd_sha")), None)
    if cid is None:
        return "The command changed. Ask me again."
    ok, line, _say, _spoken = builds.answer_card(brain, cid, answer, NOW().isoformat(timespec="seconds"), now)
    return line


def build_stop(args: dict) -> str:
    """Stop a running build, or close a failed or waiting one. The branch is kept. project is optional."""
    from . import builds
    slug, job, reply = _pick_build("build_stop", args, ("running", "failed", builds.NEEDS_APPROVAL,
                                                        builds.NEEDS_ANSWER),
                                  "build to stop", "can be stopped")
    return reply if job is None else builds.stop_job(brain_root(), slug)


def build_ready(args: dict) -> str:
    """Mark a finished build ready for review. project is optional."""
    from . import builds
    slug, job, reply = _pick_build("build_ready", args, ("finished",), "finished build to mark ready", "are finished")
    return reply if job is None else builds.mark_ready(brain_root(), slug)


def build_merge(args: dict) -> str:
    """Put a Merge card on the phone for a finished or ready build. Never merges: only a tap does."""
    import time
    from . import builds
    slug, job, reply = _pick_build("build_merge", args, ("finished", "ready"), "build to merge", "can be merged")
    if job is None:
        return reply
    brain = brain_root()
    if job.status == "finished":
        msg = builds.mark_ready(brain, slug)
        if "marked ready" not in msg:
            return msg
        job = next((j for j in builds.list_jobs(brain, slug) if j.id == job.id), job)
    card = builds.issue_merge_card(brain, slug, job.id, time.time())
    if card is None:
        return f"{slug} build is not ready to merge."
    return f"I put a Merge card for {slug} on your phone. Nothing merges until you tap."


def build_answer(args: dict) -> str:
    """His typed answer to the question a build asked. project is optional."""
    from . import builds
    text = _arg_text("build_answer", "answer", args.get("answer"))  # blank is an error, never a guess
    slug, job, reply = _pick_build("build_answer", args, (builds.NEEDS_ANSWER,),
                                  "build waiting for an answer", "wait for an answer")
    if job is None:
        return reply
    _ok, line = builds.answer_question(brain_root(), slug, job.id, text)
    return line


def apk_build(args: dict) -> str:
    """Ask for a Gradle build on the Mac: a card on the phone. task is test or apk. Nothing runs before a tap."""
    import time
    task = args.get("task")
    if task not in ("test", "apk"):
        raise ArgError("apk_build: arg 'task' must be test or apk")
    slug, _folder = _project("apk_build", args)
    from . import mac_gradle
    try:
        return mac_gradle.propose(brain_root(), slug, task, time.time())
    except ValueError as exc:
        return str(exc)


_BUILD_WORDS = {"running": "is running", "finished": "finished, not marked ready", "failed": "failed",
                "ready": "is ready", "stopped": "was stopped"}


def _pick_job(jobs: list):
    """Running first, then finished or failed, then a waiting plan, then the newest closed one."""
    rank = {"running": 0, "finished": 1, "failed": 1, "waiting for you": 2}
    newest_first = sorted(jobs, key=lambda j: j.started, reverse=True)  # ISO text sorts by time
    return min(newest_first, key=lambda j: rank.get(j.status, 3))  # min keeps the first of equals


def build_status(args: dict) -> str:
    """State of the current build, else the last one. project is optional."""
    from . import builds
    brain = brain_root()
    slug = _project("build_status", args)[0] if args.get("project") else None
    for p in {j.project for j in builds.list_jobs(brain, slug) if j.status == "running"}:
        builds.open_jobs(brain, p)  # a running job with a dead process becomes failed
    jobs = builds.list_jobs(brain, slug)
    if not jobs:
        return f"No builds for {slug}." if slug else "No builds yet."
    job = _pick_job(jobs)
    if job.status == builds.WAITING:
        first = f"{job.project} has a plan waiting for your yes."
    else:
        first = f"{job.project} build {_BUILD_WORDS.get(job.status, job.status)}."
    lines = [first, f"Request: {job.request.split(' | Plan:')[0][:160]}"]
    if job.branch:
        lines.append(f"Branch: {job.branch}")
    from . import progress
    root = getattr(builds, "status_root", lambda: progress.DEFAULT_ROOT)()
    state = progress.load(root, f"kai-{job.project}-{job.id}")
    if state:
        import time
        lines.append(f"Stage: {progress.display(state, time.time())}")
    if job.summary:
        lines.append(f"Summary: {job.summary[:240]}")
    return "\n".join(lines)
