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

STATUSES = ("running", "finished", "failed", "ready", "stopped")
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
DENIED_TOOLS = ("Bash(git push*)", "Bash(git checkout main*)", "Bash(git switch main*)",
                "Bash(git branch -f*)", "Bash(git reset --hard*)", "Bash(git worktree*)",
                "Bash(rm -rf*)")
RULES = ("Rules: work only on the current branch in this folder. Run the project's tests. "
         "Commit your work. Never push. End with a 3-line summary.")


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
              spawn=subprocess.Popen) -> Job:
    _check_name(project)
    if model not in CAPS:
        raise ValueError(f"unknown model {model!r}")
    if managers.is_een(brain_root, project):
        raise PermissionError(f"{project} is a work project; Kai does not build it")
    path = managers.project_paths(brain_root).get(project)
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
    try:
        r = subprocess.run(build_command(job, _brief(job.request)), cwd=job.worktree,
                           capture_output=True, text=True, env=_job_env())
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
        text = _one_line(text)[-300:]
        if code == 0:
            job.status, job.summary = "finished", text
        else:
            job.status = "failed"
            job.summary = _one_line(f"claude exited with code {code}: {text}")[-300:]
    save_job(brain_root, job)
    try:
        notify(f"Kai: {project}", f"Build {job.status}: {job.request[:80]}")
    except Exception:
        pass
    return code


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


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "run":
        from agentic_os.config import brain_root as _brain_root
        from agentic_os.digest import send_notification
        sys.exit(run_job(_brain_root(), sys.argv[2], sys.argv[3], send_notification))
    print("usage: python -m agentic_os.builds run <project> <job_id>", file=sys.stderr)
    sys.exit(2)
