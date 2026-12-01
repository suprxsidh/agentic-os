"""Data directory layout and location safety checks."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path


class UnsafeLocation(Exception):
    """The data dir is in a place that syncs, backs up to cloud, or is in git."""


def data_dir() -> Path:
    env = os.environ.get("FRICTION_ENGINE_HOME")
    if env:
        return Path(env)
    return Path.home() / "Library" / "Application Support" / "friction-engine"


def outbox_dir() -> Path:
    return data_dir() / "outbox"


def flags_dir() -> Path:
    return data_dir() / "flags"


def spool_dir() -> Path:
    return data_dir() / "spool"


def _blocked_roots() -> list[Path]:
    home = Path.home()
    roots = [
        home / "brain",
        home / "Library" / "Mobile Documents",
        home / "Dropbox",
        home / "Google Drive",
    ]
    return [r.resolve() for r in roots]


def _inside(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def _in_git_tree(path: Path) -> bool:
    for p in [path, *path.parents]:
        if (p / ".git").exists():
            return True
    return False


def check_location(path: Path) -> Path:
    resolved = Path(path).expanduser().resolve()
    for root in _blocked_roots():
        if _inside(resolved, root):
            raise UnsafeLocation(f"data dir inside blocked location: {root}")
    if _in_git_tree(resolved):
        raise UnsafeLocation("data dir inside a git work tree")
    return resolved


def _tmutil_exclude(path: Path) -> None:
    subprocess.run(["tmutil", "addexclusion", str(path)], check=False,
                   capture_output=True)


def ensure_dirs() -> Path:
    base = check_location(data_dir())
    for d in (base, base / "outbox", base / "flags", base / "spool"):
        d.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(d, 0o700)
    if os.environ.get("FRICTION_ENGINE_NO_TMUTIL") != "1":
        _tmutil_exclude(base)
    return base


def is_backup_excluded(path: Path) -> bool:
    r = subprocess.run(["tmutil", "isexcluded", str(path)],
                       capture_output=True, text=True, check=False)
    return "[Excluded]" in r.stdout
