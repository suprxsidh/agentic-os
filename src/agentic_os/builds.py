"""Kai build jobs. One `key: value` file per job in <brain_root>/kai/builds/
named <project>-<id>.md. Open jobs (running, finished, failed) block Kai from
saying a project is done. No network."""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import uuid
from dataclasses import dataclass, fields
from pathlib import Path

from agentic_os import dispatch, managers
from agentic_os.managers import _check_name

WAITING = "waiting for you"  # a plan he has not said yes to; no branch, no process
STATUSES = ("running", "finished", "failed", "ready", "stopped", WAITING)
OPEN_STATUSES = ("running", "finished", "failed")
_BUILD = re.compile(r"^\s*BUILD(?:\s+(sonnet|opus))?\s*:\s*(\S.*?)\s*$", re.I | re.S)


@dataclass
class Job:
    id: str
    project: str
    request: str
    status: str
    model: str = "sonnet"
    cap_usd: float = 0.0
    branch: str = ""
    worktree: str = ""
    pid: int = 0
    started: str = ""
    summary: str = ""


def builds_dir(brain_root: Path) -> Path:
    return brain_root / "kai" / "builds"


def _one_line(text: object) -> str:
    return re.sub(r"\s+", " ", str(text if text is not None else "")).strip()


def _path(brain_root: Path, project: str, job_id: str) -> Path:
    _check_name(project)
    _check_name(job_id)
    return builds_dir(brain_root) / f"{project}-{job_id}.md"


def render(j: Job) -> str:
    lines = [f"# Build: {j.project}-{j.id}"]
    lines += [f"{f.name}: {_one_line(getattr(j, f.name))}" for f in fields(Job)]
    return "\n".join(lines) + "\n"


def parse(text: str) -> Job | None:
    """None when the text is not a usable job file."""
    vals: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#") or ":" not in line:
            continue
        key, _, val = line.partition(":")
        vals[key.strip()] = val.strip()
    try:
        if vals.get("status") not in STATUSES or not vals.get("id") or not vals.get("project"):
            return None
        return Job(id=vals["id"], project=vals["project"], request=vals.get("request", ""),
                   status=vals["status"], model=vals.get("model", "sonnet"),
                   cap_usd=float(vals.get("cap_usd") or 0), branch=vals.get("branch", ""),
                   worktree=vals.get("worktree", ""), pid=int(vals.get("pid") or 0),
                   started=vals.get("started", ""), summary=vals.get("summary", ""))
    except ValueError:
        return None


def save_job(brain_root: Path, job: Job) -> None:
    p = _path(brain_root, job.project, job.id)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(render(job))
    os.replace(tmp, p)


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _corrupt(p: Path, why: str) -> Job:
    stem = p.stem
    project, _, job_id = stem.rpartition("-")
    return Job(id=job_id or stem, project=project or stem, request="", status="failed",
               summary=f"unreadable job file {p.name}: {why}")


def _load(p: Path) -> Job:
    try:
        job = parse(p.read_text())
    except (OSError, UnicodeDecodeError, ValueError) as e:
        return _corrupt(p, type(e).__name__)
    return job if job is not None else _corrupt(p, "bad format")


def list_jobs(brain_root: Path, project: str | None = None) -> list[Job]:
    """All jobs, oldest file name first. A corrupt file comes back as a failed job."""
    if project is not None:
        _check_name(project)
    d = builds_dir(brain_root)
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.md")):
        job = _load(p)
        if project is None or job.project == project:
            out.append(job)
    return out


def open_jobs(brain_root: Path, project: str) -> list[Job]:
    """Jobs that block "done". A running job with a dead pid becomes failed (saved)."""
    out = []
    for job in list_jobs(brain_root, project):
        if job.status == "running" and not _alive(job.pid):
            job.status = "failed"
            job.summary = job.summary or "build process died"
            try:
                save_job(brain_root, job)
            except (OSError, ValueError):
                pass
        if job.status in OPEN_STATUSES:
            out.append(job)
    return out


def parse_build(reply: str) -> tuple[str, str] | None:
    """`BUILD: text` or `BUILD opus: text` -> (model, request). Else None."""
    m = _BUILD.match(reply or "")
    if not m:
        return None
    return (m.group(1) or "sonnet").lower(), _one_line(m.group(2))


CAPS = {"sonnet": 5, "opus": 10}
MAX_RUNNING = 2
MIN_FREE_BYTES = 20 * 10**9
ALLOWED_TOOLS = ("Read", "Edit", "Write", "Glob", "Grep", "Bash(git *)", "Bash(uv run pytest*)",
                 "Bash(python3 -m pytest*)", "Bash(npm test*)", "Bash(swift test*)")
# `git -c k=v push`, `git --exec-path=.. ...`, `git -C x push` all put an option
# before the subcommand and dodge a plain `git push*` deny, so every
# option-first form is denied, plus any command line that names push at all.
DENIED_TOOLS = ("Bash(git -*)", "Bash(git *push*)", "Bash(git config*)", "Bash(git remote*)",
                "Bash(git push*)", "Bash(git checkout main*)", "Bash(git switch main*)",
                "Bash(git branch -f*)", "Bash(git reset --hard*)", "Bash(git worktree*)",
                "Bash(rm -rf*)")
RULES = ("Rules: work only on the current branch in this folder. Run the project's tests. "
         "Commit your work. Never push. If a doubt blocks you, stop and make your last line "
         "`DOUBT: <your question>`. End with a 3-line summary.")
_DOUBT = re.compile(r"^\s*DOUBT:\s*(\S.*?)\s*$", re.M)


def doubt_of(text: str) -> str:
    """The question in the last `DOUBT:` line of a job's final text, or ''."""
    found = _DOUBT.findall(text or "")
    return _one_line(found[-1])[:300] if found else ""


def _claude_binary() -> str:
    found = shutil.which("claude")
    if found:
        return found
    fallback = Path.home() / ".local" / "bin" / "claude"
    return str(fallback) if fallback.exists() else "claude"


_ENV_KEEP = ("HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG", "LC_ALL", "TERM")


def _job_env() -> dict[str, str]:
    """Allowlist env: no provider keys, so claude uses the owner's login."""
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    front = [str(Path.home() / ".local" / "bin"), "/opt/homebrew/bin"]
    env["PATH"] = os.pathsep.join(front + [p for p in os.environ.get("PATH", "").split(os.pathsep) if p])
    return env


def _re_escape_sbpl(path: Path) -> str:
    return re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", str(path))


def claude_sandbox_rules() -> list[str]:
    """Extra Seatbelt rules so the claude CLI itself runs inside the build sandbox.

    The dispatch profile hides the whole home dir. claude needs its own state
    dir, its config file, its binary and the login keychain. Settings, hooks
    and other files that the owner's later UNSANDBOXED claude would load and
    run stay unwritable (same reasoning as git hooks in the base profile).
    """
    home = Path.home().resolve()
    q = dispatch._sbpl_string
    rules = [
        f'(allow file-read* file-write* (subpath "{q(home / ".claude")}"))',
        f'(allow file-read* file-write* (regex #"^{_re_escape_sbpl(home)}/\\.claude\\.json"))',
        f'(allow file-read* (subpath "{q(home / ".local/share/claude")}"))',
        f'(allow file-read* file-write* (subpath "{q(home / "Library/Keychains")}"))',
        f'(allow file-read* file-write* (subpath "{q(home / "Library/Caches/claude-cli-nodejs")}"))',
        # claude keeps its own scratch dir here, whatever TMPDIR says.
        f'(allow file-read* file-write* (subpath "/private/tmp/claude-{os.getuid()}"))',
    ]
    for name in ("hooks", "commands", "agents", "skills", "plugins", "output-styles"):
        rules.append(f'(deny file-write* (subpath "{q(home / ".claude" / name)}"))')
    for name in ("settings.json", "settings.local.json", "CLAUDE.md", "keybindings.json"):
        rules.append(f'(deny file-write* (literal "{q(home / ".claude" / name)}"))')
    return rules


def sandboxed_build_command(job: Job, brief: str) -> tuple[list[str], dict[str, str]]:
    """(argv, env) for the build run, confined to the job's worktree.

    Network is web-only (HTTPS, DNS, loopback): claude must reach its API, and
    nothing else a build needs is more than HTTPS. ssh and odd ports are refused.
    """
    argv, sandbox_tmp = dispatch.confined_argv(
        build_command(job, brief), Path(job.worktree),
        extra_rules=claude_sandbox_rules(), network=dispatch.NETWORK_WEB)
    env = _job_env()
    env["TMPDIR"] = str(sandbox_tmp)
    env["UV_CACHE_DIR"] = str(sandbox_tmp / "uv-cache")
    env["PIP_CACHE_DIR"] = str(sandbox_tmp / "pip-cache")
    env["npm_config_cache"] = str(sandbox_tmp / "npm-cache")
    # An empty value resets the helper list: git cannot use the keychain to push.
    env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="credential.helper",
               GIT_CONFIG_VALUE_0="", GIT_TERMINAL_PROMPT="0")
    return argv, env


def build_command(job: Job, brief: str) -> list[str]:
    return [_claude_binary(), "-p", brief, "--model", job.model,
            "--max-budget-usd", str(CAPS[job.model]),
            "--permission-mode", "acceptEdits",
            "--allowedTools", *ALLOWED_TOOLS,
            "--disallowedTools", *DENIED_TOOLS,
            "--output-format", "json"]


def _brief(request: str) -> str:
    return f"{request}\n\n{RULES}"


def _slug(request: str) -> str:
    words = re.findall(r"[a-z0-9]+", request.lower())
    return "-".join(words)[:30].strip("-") or "build"


def start_job(brain_root: Path, project: str, request: str, model: str, now: str,
              spawn=subprocess.Popen, folder: str | None = None) -> Job:
    _check_name(project)
    if model not in CAPS:
        raise ValueError(f"unknown model {model!r}")
    if managers.is_een(brain_root, project):
        raise PermissionError(f"{project} is a work project; Kai does not build it")
    path = folder or managers.project_paths(brain_root).get(project)
    if not path:  # no Path line: the same resolver the proposal step uses (import avoids a cycle)
        from . import room_router
        path = room_router.project_folder(brain_root, project)
    if not path:
        raise ValueError(f"no folder known for project {project}")
    if not dispatch.is_allowed_project_path(Path(path)):
        raise PermissionError(f"{path} is not in the build allowlist")
    if open_jobs(brain_root, project):
        raise RuntimeError(f"{project} already has an open build job")
    running = [j for j in list_jobs(brain_root)
               if j.status == "running" and _alive(j.pid)]
    if len(running) >= MAX_RUNNING:
        raise RuntimeError(f"{MAX_RUNNING} builds already running")
    if shutil.disk_usage(Path.home()).free < MIN_FREE_BYTES:
        raise RuntimeError("less than 20 GB free on disk")
    job_id = uuid.uuid4().hex[:8]
    branch = f"kai/{_slug(request)}-{job_id}"
    worktree = dispatch.create_dispatch_worktree(Path(path), job_id, branch=branch)
    job = Job(id=job_id, project=project, request=_one_line(request), status="running",
              model=model, cap_usd=float(CAPS[model]), branch=branch, worktree=str(worktree),
              pid=os.getpid(), started=now)
    save_job(brain_root, job)
    try:
        proc = spawn([sys.executable, "-m", "agentic_os.builds", "run", project, job_id],
                     start_new_session=True, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except BaseException as e:
        job.status = "failed"
        job.summary = f"could not start runner: {type(e).__name__}"
        try:
            save_job(brain_root, job)
        finally:
            _cleanup_worktree(Path(path), worktree, branch)
        raise
    fresh = next((j for j in list_jobs(brain_root, project) if j.id == job_id), job)
    if fresh.status == "running":
        fresh.pid = proc.pid
        save_job(brain_root, fresh)
    return fresh


def _cleanup_worktree(project_path: Path, worktree: Path, branch: str) -> None:
    for argv in (["git", "-C", str(project_path), "worktree", "remove", "--force", str(worktree)],
                 ["git", "-C", str(project_path), "branch", "-D", branch]):
        try:
            subprocess.run(argv, capture_output=True, text=True)
        except Exception:
            pass


def _command_of(pid: int) -> str:
    try:
        r = subprocess.run(["ps", "-o", "command=", "-p", str(pid)],
                           capture_output=True, text=True)
    except OSError:
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def _find(brain_root: Path, project: str, job_id: str) -> Job:
    for j in list_jobs(brain_root, project):
        if j.id == job_id:
            return j
    raise ValueError(f"no job {project}-{job_id}")


def run_job(brain_root: Path, project: str, job_id: str, notify) -> int:
    job = _find(brain_root, project, job_id)
    doubt = ""
    try:
        argv, env = sandboxed_build_command(job, _brief(job.request))
        r = subprocess.run(argv, cwd=job.worktree, capture_output=True, text=True, env=env)
    except RuntimeError as e:  # no sandbox-exec: fail closed, never run unconfined
        job.status, job.summary, code = "failed", _one_line(f"build not confined: {e}")[:300], 125
    except FileNotFoundError:
        job.status, job.summary, code = "failed", "claude binary not found", 127
    except OSError as e:
        job.status, job.summary, code = "failed", f"could not run claude: {type(e).__name__}", 126
    else:
        code = r.returncode
        out = r.stdout or ""
        try:
            data = json.loads(out)
            text = str(data.get("result", out)) if isinstance(data, dict) else out
        except ValueError:
            text = out
        doubt = doubt_of(text)
        text = _one_line(text)[-300:]
        if code == 0:
            job.status, job.summary = "finished", text
        else:
            job.status = "failed"
            job.summary = _one_line(f"claude exited with code {code}: {text}")[-300:]
    save_job(brain_root, job)
    if doubt:  # the job has a question: it comes back as the manager's ask, in the room
        try:
            managers.set_ask(brain_root, project, f"My build has a doubt: {doubt}")
        except (OSError, ValueError):
            pass
    try:
        notify(f"Kai: {project}", f"Build needs you: {doubt}" if doubt
               else f"Build {job.status}: {job.request[:80]}")
    except Exception:
        pass
    try:
        from . import ntfy
        if doubt:
            ntfy.alert_ask()
        elif job.status == "failed":
            ntfy.alert_failed()
        else:
            ntfy.alert_done()
    except Exception:
        pass
    return code


# ---- room v2: a plan waits for his yes, then it becomes a real job --------------
def waiting_jobs(brain_root: Path, project: str | None = None) -> list[Job]:
    return [j for j in list_jobs(brain_root, project) if j.status == WAITING]


def propose_job(brain_root: Path, project: str, change: str, plan: str, now: str) -> Job:
    """Save a plan as a job file with status "waiting for you". Nothing runs. An older
    waiting plan of the same project is replaced. The request holds the change and the plan."""
    _check_name(project)
    for old in waiting_jobs(brain_root, project):
        old.status, old.summary = "stopped", "replaced by a newer plan"
        save_job(brain_root, old)
    job = Job(id=uuid.uuid4().hex[:8], project=project,
              request=_one_line(f"{change} | Plan: {plan}")[:1500], status=WAITING,
              model="sonnet", cap_usd=float(CAPS["sonnet"]), started=now)
    save_job(brain_root, job)
    return job


def drop_proposal(brain_root: Path, project: str) -> bool:
    jobs = waiting_jobs(brain_root, project)
    for j in jobs:
        j.status, j.summary = "stopped", "he said no"
        save_job(brain_root, j)
    return bool(jobs)


def start_waiting(brain_root: Path, project: str, now: str, spawn=None,
                  folder: str | None = None) -> Job:
    """He said yes: start the waiting plan through start_job (branch only, $5 cap, all its
    checks). Raises what start_job raises, and then the plan stays waiting."""
    jobs = waiting_jobs(brain_root, project)
    if not jobs:
        raise ValueError(f"no plan is waiting for {project}")
    plan = jobs[-1]
    if spawn is None:
        spawn = lambda *a, **k: subprocess.Popen(*a, **k)  # looked up at call time
    job = start_job(brain_root, project, plan.request, "sonnet", now, spawn=spawn, folder=folder)
    for j in jobs:  # the proposal file is spent
        try:
            _path(brain_root, j.project, j.id).unlink()
        except OSError:
            pass
    return job


def _open_one(brain_root: Path, project: str, status: str) -> Job | None:
    for j in open_jobs(brain_root, project):
        if j.status == status:
            return j
    return None


def stop_job(brain_root: Path, project: str) -> str:
    job = _open_one(brain_root, project, "running")
    if job is None:
        failed = _open_one(brain_root, project, "failed")
        if failed is None:
            return f"no running build for {project}"
        failed.status = "stopped"
        save_job(brain_root, failed)
        return f"{project}: failed build dismissed."
    pid = job.pid
    if pid <= 1 or pid == os.getpid() or pid == os.getpgrp():
        return f"build {project}-{job.id} has no safe pid ({pid}); nothing signalled"
    try:
        if os.getpgid(pid) != pid:
            return f"build {project}-{job.id} pid {pid} is not a runner group leader; nothing signalled"
    except ProcessLookupError:
        pass
    else:
        if "agentic_os.builds" not in _command_of(pid):
            job.status = "failed"
            job.summary = "pid no longer our runner"
            save_job(brain_root, job)
            return f"build {project}-{job.id}: pid no longer our runner; nothing signalled"
        try:
            os.killpg(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
    job.status = "stopped"
    job.summary = job.summary or "stopped by user"
    save_job(brain_root, job)
    return f"stopped build {project}-{job.id}"


def mark_ready(brain_root: Path, project: str) -> str:
    jobs = open_jobs(brain_root, project)
    if not jobs:
        return "no build job to mark ready"
    for status, msg in (("running", f"build for {project} is still running; not ready"),
                        ("failed", f"build for {project} failed; not ready")):
        if any(j.status == status for j in jobs):
            return msg
    job = next(j for j in jobs if j.status == "finished")
    job.status = "ready"
    save_job(brain_root, job)
    return f"build {project}-{job.id} marked ready"


# ---- phone cards (A5): Start or Drop a plan, Ready or Not yet for a finished build ------
CARD_PLAN = "New branch, run tests, never pushed. Sonnet, $5 cap."  # fixed text on every plan card
CARD_TTL_S = 3600  # a card nobody taps within an hour is dead; ask Kai again by voice
_CARD_KEEP_S = 7 * 24 * 3600


def _cards_file(brain_root: Path) -> Path:
    return builds_dir(brain_root) / "cards.json"  # not *.md: list_jobs never reads it


def _load_cards(brain_root: Path) -> dict:
    try:
        data = json.loads(_cards_file(brain_root).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_cards(brain_root: Path, cards: dict) -> None:
    p = _cards_file(brain_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(cards))
    os.replace(tmp, p)


def card_text(job: Job, kind: str) -> str:
    if kind == "build_start":
        return f"{job.request.split(' | Plan:')[0][:200]}\n{CARD_PLAN}"
    return f"Build finished: {job.summary[:200] or job.request[:100]}\nMark it ready for review?"


def card_question(card: dict) -> str:
    """The question Kai speaks with a card. Short, one sentence."""
    from . import hands_spoken
    q = (f"Start the build for {card['to']}?" if card["kind"] == "build_start"
         else f"{card['to']} build is done. Mark it ready?")
    return hands_spoken.for_question(q)


def issue_cards(brain_root: Path, now: float) -> list[dict]:
    """New cards to send: one per waiting plan and one per finished job that has none yet.
    Each is saved as issued, so a plan or job never gets a second card. Caller sends them and
    calls forget_card for any it could not send."""
    cards = _load_cards(brain_root)
    cards = {k: v for k, v in cards.items() if now - float(v.get("issued", 0)) < _CARD_KEEP_S}
    have = {(v.get("kind"), v.get("job_id"), v.get("project")) for v in cards.values()}
    out = []
    for job in list_jobs(brain_root):
        kind = {WAITING: "build_start", "finished": "build_ready"}.get(job.status)
        if kind is None or (kind, job.id, job.project) in have:
            continue
        cid = uuid.uuid4().hex[:8]
        cards[cid] = {"kind": kind, "project": job.project, "job_id": job.id,
                      "issued": now, "expires": now + CARD_TTL_S, "used": False}
        out.append({"kind": kind, "to": job.project, "text": card_text(job, kind), "id": cid})
    _save_cards(brain_root, cards)
    return out


def forget_card(brain_root: Path, card_id: str) -> None:
    cards = _load_cards(brain_root)
    if cards.pop(card_id, None) is not None:
        _save_cards(brain_root, cards)


def has_card(brain_root: Path, card_id: str) -> bool:
    return card_id in _load_cards(brain_root)


def answer_card(brain_root: Path, card_id: str, answer: str, now_iso: str, now: float,
                spawn=None) -> tuple[bool, str, str, str]:
    """A signed phone tap on a build card. Returns (ok, line, say, spoken).
    Start or Ready = yes, Drop or Not yet = no. Unknown, used, expired or changed cards are refused."""
    from . import hands_spoken
    spk = lambda t: hands_spoken.cap(t, "")
    refuse = lambda t: (False, t, t, hands_spoken.cap(t, "I could not do that."))
    cards = _load_cards(brain_root)
    c = cards.get(card_id)
    if c is None or c.get("used") or now > float(c.get("expires", 0)):
        return refuse("That build card is old.")
    project, job_id, kind = c["project"], c["job_id"], c["kind"]
    if kind == "build_start":
        plans = waiting_jobs(brain_root, project)
        if not plans or plans[-1].id != job_id:
            return refuse("That plan changed. Ask me again.")
        try:
            if answer == "yes":
                kw = {} if spawn is None else {"spawn": spawn}
                start_waiting(brain_root, project, now_iso, **kw)
                msg = f"Build started for {project}."
            else:
                drop_proposal(brain_root, project)
                msg = f"Plan dropped for {project}."
        except (PermissionError, RuntimeError, ValueError) as e:
            return refuse(_one_line(str(e))[:200])  # the plan stays waiting, the card stays live
    else:
        job = next((j for j in list_jobs(brain_root, project) if j.id == job_id), None)
        if job is None or job.status != "finished":
            return refuse("That build changed. Ask me again.")
        if answer == "yes":
            msg = mark_ready(brain_root, project)
            if "marked ready" not in msg:
                return refuse(msg)
            msg = f"{project} build is ready for review."
        else:
            msg = f"{project} build left as finished."
    c["used"] = True  # spent after the action, so a refused start can be tapped again
    _save_cards(brain_root, cards)
    return True, msg, msg, spk(msg)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "run":
        from agentic_os.config import brain_root as _brain_root
        from agentic_os.digest import send_notification
        sys.exit(run_job(_brain_root(), sys.argv[2], sys.argv[3], send_notification))
    print("usage: python -m agentic_os.builds run <project> <job_id>", file=sys.stderr)
    sys.exit(2)
