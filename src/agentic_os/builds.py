"""Kai build jobs. One `key: value` file per job in <brain_root>/kai/builds/
named <project>-<id>.md. Open jobs (running, finished, failed) block Kai from
saying a project is done. No network."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, fields
from pathlib import Path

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
