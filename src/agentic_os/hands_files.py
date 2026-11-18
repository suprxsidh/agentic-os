"""Kai hands v3: find a file with Spotlight and open it. Handlers write no log row.

A file opens only inside the home folder, and only with `open`. Apps and scripts are shown, never opened.
"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

from .hands_store import HandsError, set_pending


def _default_run(argv: list[str], timeout: float = 10) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                          stdin=subprocess.DEVNULL)


def _mtime(path: str) -> float:
    return os.stat(path).st_mtime


RUNNER = _default_run  # tests replace these three
MTIME = _mtime
NOW = time.time

NOT_OPENED = {".app", ".command", ".sh", ".scpt"}
TOP = 3
_DAY_S = 86400


def _run(argv: list[str]) -> subprocess.CompletedProcess:
    try:
        r = RUNNER(argv, 10)
    except subprocess.TimeoutExpired:
        raise HandsError(f"{argv[0]} timed out") from None
    except OSError as exc:
        raise HandsError(f"could not run {argv[0]}: {exc.strerror or exc}") from None
    if r.returncode != 0:
        text = (r.stderr or "").strip()
        raise HandsError(f"{argv[0]} failed: {text.splitlines()[0] if text else f'exit code {r.returncode}'}")
    return r


def _hits(output: str, home: str) -> list[str]:
    seen: dict[str, None] = {}
    for line in output.splitlines():
        path = os.path.normpath(line.strip()) if line.strip() else ""
        if path.startswith(home + os.sep):
            seen[path] = None
    return list(seen)


def _dated(paths: list[str], days: int | None) -> list[tuple[float, str]]:
    found = []
    for path in paths:
        try:
            found.append((MTIME(path), path))
        except OSError:
            continue
    if days is not None:
        cutoff = NOW() - days * _DAY_S
        found = [(m, p) for m, p in found if m >= cutoff]
    return sorted(found, key=lambda x: (-x[0], x[1]))


def find_file(args: dict) -> str:
    query = (args.get("query") or "").strip()
    if not query or any(ord(c) < 32 or ord(c) == 127 for c in query):
        raise HandsError("find_file: query is empty or has control characters")
    days = args.get("days")
    if days is not None and (not isinstance(days, int) or isinstance(days, bool) or days < 1):
        raise HandsError("find_file: days must be a whole number, 1 or more")
    home = os.path.normpath(str(Path.home()))
    out = _run(["mdfind", "-onlyin", str(Path.home()), "-name", query]).stdout or ""
    found = [p for _, p in _dated(_hits(out, home), days)]
    if not found:
        return f"No file found for {query}"
    if len(found) > 1:
        question = "Which one?\n" + "\n".join(f"{i}. {os.path.basename(p)}" for i, p in enumerate(found[:TOP], 1))
        set_pending(question)
        return question
    name = os.path.basename(found[0])
    if Path(found[0]).suffix.lower() in NOT_OPENED:
        return f"Found {name}, not opened (apps and scripts are never opened)"
    _run(["open", found[0]])
    return f"Opened {name}"
