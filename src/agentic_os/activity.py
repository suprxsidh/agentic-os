"""Kai activity log: append-only JSONL per day in ~/brain/kai/activity/.
Stores app names and categories only. Never window titles, URLs or file contents."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

_CATEGORIES = (
    ("editor", ("antigravity", "code", "xcode", "cursor", "zed", "sublime", "pycharm", "intellij")),
    ("terminal", ("iterm", "terminal", "ghostty", "warp", "kitty", "alacritty", "wezterm")),
    ("browser", ("arc", "chrome", "safari", "firefox", "brave", "edge")),
    ("chat", ("slack", "teams", "discord", "messages", "whatsapp", "telegram", "zoom")),
)


def categorize(app_name: str) -> str:
    low = (app_name or "").lower()
    for cat, needles in _CATEGORIES:
        for n in needles:
            if low == n or low.startswith(n + " ") or (len(n) > 4 and n in low):
                return cat
    return "other"


def _dir(brain_root: Path) -> Path:
    return brain_root / "kai" / "activity"


def append_event(brain_root: Path, now: datetime, kind: str, **fields) -> None:
    d = _dir(brain_root)
    d.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"t": now.isoformat(timespec="seconds"), "kind": kind, **fields})
    with (d / f"{now.date().isoformat()}.jsonl").open("a") as f:
        f.write(line + "\n")


def prune(brain_root: Path, today: date, keep_days: int = 90) -> int:
    cutoff = today - timedelta(days=keep_days)
    removed = 0
    for p in _dir(brain_root).glob("*.jsonl"):
        try:
            day = date.fromisoformat(p.stem)
        except ValueError:
            continue
        if day < cutoff:
            p.unlink(missing_ok=True)
            removed += 1
    return removed


def count_events(brain_root: Path, day: date) -> int:
    try:
        with (_dir(brain_root) / f"{day.isoformat()}.jsonl").open() as f:
            return sum(1 for ln in f if ln.strip())
    except OSError:
        return 0
