from __future__ import annotations

import subprocess
import time
from pathlib import Path

DEBOUNCE_SECONDS = 900


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True
    )


def maybe_commit(
    root: Path,
    state_file: Path,
    message: str,
    paths: tuple[str, ...] = ("tasks",),
    now: float | None = None,
    force: bool = False,
) -> bool:
    now = time.time() if now is None else now
    try:
        last = float(state_file.read_text().strip())
    except (OSError, ValueError):
        last = 0.0
    if not force and now - last < DEBOUNCE_SECONDS:
        return False

    dirty = _git(root, "status", "--porcelain", "--", *paths)
    if dirty.returncode != 0 or not dirty.stdout.strip():
        return False
    if _git(root, "add", "--", *paths).returncode != 0:
        return False
    if _git(root, "commit", "-m", message).returncode != 0:
        return False
    try:
        state_file.write_text(str(now))
    except OSError:
        pass
    return True
