"""Room actions that wait for his yes: push, commit, remember. The router (room_router.py)
picks the kind. This file holds only the code that runs them. It never reads his message
to guess a project or a kind. Every one of them asks first and acts only on a router confirm.

Rules kept from the old room:
- push: one branch, the normal way. Never force, never tags. release.push_preflight blocks
  work projects, local-only repos, secrets and boredroom.
- commit: a build job that only commits. It never pushes. It uses the normal build rules.
- remember: a fact, decision, preference or idea. Saved only after yes."""
from __future__ import annotations

import json
import os
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path

from . import builds, managers, meeting, record

PENDING_MIN = 30
SAVE_WHAT = ("fact", "decision", "preference", "idea", "deadline")
COMMIT_BRIEF = "Commit the uncommitted changes with a clear message. Do not push."


# ---- the one push that waits ----------------------------------------------------------------
def _push_file(root: Path) -> Path:
    return meeting._state_path(root, "pending-push.json")


def push_pending(root: Path) -> dict | None:
    try:
        d = json.loads(_push_file(root).read_text(encoding="utf-8"))
        if datetime.fromisoformat(d["t"]) < meeting._now() - timedelta(minutes=PENDING_MIN):
            return None
        return d if d.get("project") and d.get("path") and d.get("branch") else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _push_pending_set(root: Path, d: dict | None) -> None:
    f = _push_file(root)
    try:
        if d is None:
            f.unlink(missing_ok=True)
            return
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({**d, "t": meeting._now().isoformat(timespec="seconds")}),
                     encoding="utf-8")
    except OSError:
        pass


def propose_push(root: Path, project: str) -> str:
    """Check the repo, then ask one yes/no. Nothing is pushed here."""
    from . import release

    pf = release.push_preflight(root, project)
    if not pf["ok"]:
        return pf["reason"]
    if pf["nothing"]:
        return (f"Nothing to push: {project} ({pf['branch']}) is level with origin "
                "(local check, no fetch).")
    _push_pending_set(root, {k: pf[k] for k in ("project", "path", "branch", "ahead", "slug", "dirty")})
    return release.push_confirm_text(pf)


def confirm_push(root: Path, project: str, answer: str) -> tuple[str, list[dict]]:
    """(text, ledger rows). yes pushes the branch he was asked about. no drops the ask."""
    pend = push_pending(root)
    if not pend or pend["project"] != project:
        return f"No push was waiting for {project}.", []
    _push_pending_set(root, None)
    if answer == "no":
        return f"Okay, not pushing {project}.", []
    from . import release

    res = release.push_run(root, pend)
    extra = ""
    row = None
    try:
        row = record.log_event(root, "push", project, f"push {project}", "room", ok=res["ok"],
                               branch=pend["branch"], commits=pend["ahead"], remote=pend["slug"],
                               result=res["message"][:300])
        if res["ok"] and (iid := release.answer_release_item(root, project)):
            extra = f" I answered inbox item {iid} as A."
    except Exception:
        pass
    return res["message"] + extra, [row] if row else []


# ---- commit: a build job that only commits ---------------------------------------------------
def propose_commit(root: Path, project: str, today: date) -> str:
    """Save a commit-only job as a waiting plan. The normal confirm starts it."""
    from . import room_router

    if why := room_router.cannot_build(root, project):
        return why
    if jobs := builds.open_jobs(root, project):
        return f"{project} already has a build ({jobs[0].status}): {jobs[0].request[:80]}"
    plan = (f"I commit the uncommitted changes in {project} with a clear message. "
            "I do not push.")
    builds.propose_job(root, project, COMMIT_BRIEF, plan, datetime.now().isoformat(timespec="seconds"))
    return f"{plan} Waiting for your yes. Branch only, ${builds.CAPS['sonnet']} cap."


# ---- remember: propose, then save on yes ------------------------------------------------------
def propose_remember(root: Path, project: str, what: str, text: str, quote: str,
                     today: date, due: str = "", size: str = "") -> str:
    """Check the item with record.validate, store it as the one pending save, ask yes/no.
    due = YYYY-MM-DD, only for a deadline."""
    if what not in SAVE_WHAT:
        what = "fact"
    ups, asks = record.validate(root, [{"kind": what, "project": project, "text": text,
                                        "date": due, "size": size}], today)
    if not ups:
        return " ".join(asks) or "I have nothing to save from that."
    meeting.save_pending_set(root, {"updates": ups, "quote": quote, "source": "room"})
    return f"Save that for {project}? yes/no"


def confirm_save(root: Path, project: str, answer: str, today: date) -> tuple[str, list[dict]]:
    pend = meeting.save_pending_load(root)
    if not pend or not any(u.get("project") == project for u in pend["updates"]):
        return f"Nothing was waiting to save for {project}.", []
    meeting.save_pending_set(root, None)
    if answer == "no":
        return "Okay, not saved.", []
    try:
        res = record.record(root, pend["updates"], str(pend.get("quote") or ""),
                            str(pend.get("source") or "room"), today)
    except record.Refused as exc:
        return str(exc), []
    if not res["entries"]:
        return "Nothing new to save. Already recorded.", []
    return f"{res['text']}".strip(), res["entries"]


# ---- alias: a nickname for a project, saved after yes ------------------------------------------
def propose_alias(root: Path, project: str, nickname: str, quote: str, today: date) -> str:
    """Check the nickname with record.validate, store it as the one pending save, ask yes/no.
    Writes nothing. The router confirm (what = save) writes aliases.json through record."""
    nick = " ".join((nickname or "").split()).lower()
    if not nick or len(nick) > 40 or any(c in nick for c in "/\\\n{}[]\""):
        return "Which nickname do you want? Give me a short word or two."
    ups, asks = record.validate(root, [{"kind": "alias", "project": project, "alias": nick,
                                        "target": project, "text": ""}], today)
    if not ups:
        return " ".join(asks) or "I have nothing to save from that."
    meeting.save_pending_set(root, {"updates": ups, "quote": quote, "source": "room"})
    return f"Save {nick} as a nickname for {project}? yes/no"


# ---- open a project folder in WezTerm ----------------------------------------------------------
OPEN_WAIT_S = 3


def hub_dir() -> str:
    """Where hobby projects open: the hub folder (env KAI_HUB_DIR, "" = none). "" if missing."""
    d = os.path.expanduser(os.environ.get("KAI_HUB_DIR", "~/opencode-projects/stuff"))
    return d if d and os.path.isdir(d) else ""


def wezterm_launch(path: str, prompt: str = "") -> tuple[bool, str]:
    """Open a WezTerm window in `path` running claude (with `prompt` as its first message).
    (True, "") only if the command ran: exit 0, or still running after 3 s (that process is
    then the window itself)."""
    import shutil

    from . import builds

    stub = os.environ.get("KAI_STUB_BIN", "")  # tests: a stub wezterm, so no real window opens
    exe = (stub and shutil.which("wezterm", path=stub)) or shutil.which("wezterm") \
        or "/opt/homebrew/bin/wezterm"
    try:
        proc = subprocess.Popen([exe, "start", "--cwd", path, "--"] + [builds._claude_binary()]
                                + ([prompt] if prompt else []),
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        return False, exc.strerror or "could not run wezterm"
    try:
        rc = proc.wait(timeout=OPEN_WAIT_S)
    except subprocess.TimeoutExpired:
        return True, ""
    return (True, "") if rc == 0 else (False, f"wezterm exited with code {rc}")


LAUNCHER = wezterm_launch  # tests replace this: no real window in tests


def open_project(root: Path, project: str) -> str:
    """Open the project's folder in WezTerm. The project and the folder must exist. Hobby
    projects open in the hub folder with a first prompt that names the real folder."""
    from . import room_router

    path = room_router.project_folder(root, project)
    if not path:
        return f"I have no folder for {project} in its note. Add a Path line to the note."
    if not os.path.isdir(path):
        return f"The folder {path} is not there. Check the Path line in the {project} note."
    hub = "" if managers.freelance_state(project) else hub_dir()
    prompt = (f"Work on {project}. Its folder is {path}. Its brain note is "
              f"~/brain/projects/{project}.md: read it first, then wait for my instructions.") if hub else ""
    ok, why = LAUNCHER(hub or path, prompt)
    if ok:
        where = f"at {hub}, running claude. I told the session the folder is {path}" if hub \
            else f"at {path}, running claude"
        return f"Opened {project} in a WezTerm window {where}."
    return f"I could not open it ({why}). Run this yourself: cd \"{path}\" && claude"


# ---- what waits, for the router prompt and for confirm -----------------------------------------
def pending_kinds(root: Path, project: str) -> list[str]:
    """Which things wait for his yes in this project: build, push, save."""
    out: list[str] = []
    if builds.waiting_jobs(root, project):
        out.append("build")
    if (p := push_pending(root)) and p["project"] == project:
        out.append("push")
    if (s := meeting.save_pending_load(root)) and any(u.get("project") == project for u in s["updates"]):
        out.append("save")
    return out


def waiting_rows(root: Path) -> list[str]:
    """One line per waiting thing, oldest first (the last line is the newest), for the router
    prompt. Work projects never show."""
    from . import apps

    rows: list[tuple[str, str]] = []
    for j in builds.waiting_jobs(root):
        if not managers.is_een(root, j.project):
            rows.append((j.started or "", f"- {j.project} [build]: {j.request.split(' | Plan:')[0][:120]}"))
    if (p := push_pending(root)) and not managers.is_een(root, p["project"]):
        n = p.get("ahead", 0)
        rows.append((p.get("t", ""), f"- {p['project']} [push]: push {n} commit{'s' if n != 1 else ''} "
                                     f"of branch {p['branch']}"))
    if s := meeting.save_pending_load(root):
        for u in s["updates"]:
            if u.get("project") and not managers.is_een(root, u["project"]):
                what = f"nickname {u['alias']}" if u["kind"] == "alias" else \
                    f"{u['kind']}: {u.get('text', '')[:100]}"
                rows.append((s.get("t", ""), f"- {u['project']} [save]: save this {what}"))
    if (a := apps.pending_load(root)) and (line := apps.waiting_row(root)):
        rows.append((a.get("t", ""), line))
    return [r for _, r in sorted(rows, key=lambda x: x[0])]
