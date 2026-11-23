"""Which code is this process running? A git short hash plus a dirty flag, computed once per process.
Without git: the mtime of the newest source file. Also tells whether the code on disk is newer
than a process that started earlier (agentd keeps old code after a change until it restarts)."""
from __future__ import annotations

import subprocess
import time
from pathlib import Path

SRC = Path(__file__).resolve().parent
REPO = SRC.parent.parent
_cache: dict = {}


def newest_src_mtime() -> float:
    best = 0.0
    for p in SRC.rglob("*.py"):
        try:
            best = max(best, p.stat().st_mtime)
        except OSError:
            pass
    return best


def _git(*a: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(REPO), *a], capture_output=True, text=True, timeout=2,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def current() -> str:
    """e.g. "a1b2c3d" or "a1b2c3d-dirty"; "mtime-1766000000" when git is missing."""
    if "v" not in _cache:
        h = _git("rev-parse", "--short", "HEAD")
        if h:
            dirty = _git("status", "--porcelain", "--", "src")
            _cache["v"] = h + ("-dirty" if dirty else "")
        else:
            _cache["v"] = f"mtime-{int(newest_src_mtime())}"
    return _cache["v"]


def recorded() -> str:
    """The version agentd recorded at its start (env AGENTD_CODE_VERSION wins). Never runs git or any
    subprocess, so short-lived `agentic hands` processes use it. "unknown" when nothing is recorded."""
    import os

    env = os.environ.get("AGENTD_CODE_VERSION")
    if env:
        return env
    rec = read_record()
    return str(rec.get("version") or "unknown") if isinstance(rec, dict) else "unknown"


def is_stale(started_at: float, slack: float = 2.0) -> bool:
    """True when a source file changed after the process started."""
    return newest_src_mtime() > started_at + slack


def _record_path() -> Path:
    from .config import state_dir

    return state_dir() / "agentd_version.json"


def record_start(path: Path | None = None) -> dict:
    """agentd calls this once at start: it writes the version and start time it runs."""
    import json
    import os

    rec = {"version": current(), "started": time.time(), "pid": os.getpid()}
    try:
        (path or _record_path()).write_text(json.dumps(rec))
    except OSError:
        pass
    return rec


def read_record(path: Path | None = None) -> dict | None:
    import json

    try:
        return json.loads((path or _record_path()).read_text())
    except (OSError, ValueError):
        return None
