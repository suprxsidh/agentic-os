from __future__ import annotations

import subprocess
import time
from pathlib import Path

DEBOUNCE_SECONDS = 900


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True
    )


def porcelain_files(root: Path, paths: tuple[str, ...] = ()) -> set[str]:
    """Set of repo-relative paths git currently sees as dirty (untracked or
    modified), optionally scoped to `paths`. Used to diff before/after an
    action so we commit only what the action touched — never unrelated edits
    a background session left sitting in the tree."""
    # -uall so untracked files list individually; without it git collapses an
    # untracked directory to a single "dir/" entry and the before/after diff
    # can't tell which file an action touched.
    args = ["status", "--porcelain", "-uall"]
    if paths:
        args += ["--", *paths]
    result = _git(root, *args)
    if result.returncode != 0:
        return set()
    files: set[str] = set()
    for line in result.stdout.splitlines():
        entry = line[3:]  # strip the two status chars + space
        if " -> " in entry:  # rename: "old -> new"
            entry = entry.split(" -> ", 1)[1]
        entry = entry.strip().strip('"')
        if entry:
            files.add(entry)
    return files


def commit_files(root: Path, message: str, files: list[str]) -> bool:
    """Stage and commit exactly `files` (pathspec-scoped, so nothing else that
    happens to be staged rides along). No debounce — callers pass a precise,
    already-diffed file list."""
    files = [f for f in files if f]
    if not files:
        return False
    if _git(root, "add", "--", *files).returncode != 0:
        return False
    if _git(root, "commit", "-m", message, "--", *files).returncode != 0:
        return False
    return True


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
