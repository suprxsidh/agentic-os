"""The un-forgetter: pure-Python, zero-LLM scan producing scored Findings.
Sources (spec §1.3): project-file staleness (mtime; human-waiting doubles),
overdue tasks (via build_plate), hard sentinels (work-key death 2026-07-31,
CREDS-PENDING-ROTATION age, Masters-27 deadline countdown), imminent
calendar events. dispatches.json is Phase 3. Writers (loops.md sync,
notifications) live in heartbeat.py — scan() never mutates anything.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from .plate import build_plate


WORK_KEY_DEATH = date(2026, 7, 31)
_WAITING_RE = re.compile(r"blocked on|waiting (?:on|for)", re.IGNORECASE)
_STALE_DAYS_MIN = 3
_EVENT_HORIZON = timedelta(hours=2)
_MASTERS_TAG = "masters"
_MASTERS_URGENT_DAYS = 7
_MASTERS_HORIZON_DAYS = 30


@dataclass
class Finding:
    key: str
    text: str
    score: float
    urgent: bool = False


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


def _scan_projects(brain_root: Path, today: date) -> list[Finding]:
    projects_dir = brain_root / "projects"
    if not projects_dir.exists():
        return []
    findings = []
    for p in sorted(projects_dir.glob("*.md")):
        days = (today - date.fromtimestamp(p.stat().st_mtime)).days
        if days < _STALE_DAYS_MIN:
            continue
        text = p.read_text(errors="replace")
        waiting = bool(_WAITING_RE.search(text))
        score = float(days) * (2.0 if waiting else 1.0)
        suffix = " (someone is waiting on him)" if waiting else ""
        findings.append(
            Finding(f"proj-{p.stem}", f"{p.stem} untouched {days} days{suffix}", score)
        )
    return findings


def _scan_tasks(store, brain_root: Path, today: date) -> list[Finding]:
    plate = build_plate(store, brain_root, [], today)
    findings = []
    for _cat, _idx, task in plate.overdue:
        days = (today - task.due).days
        findings.append(
            Finding(f"task-{_slug(task.text)}", f"overdue {days}d: {task.text}", float(days + 1))
        )
    return findings


def _scan_sentinels(now: datetime) -> list[Finding]:
    findings = []

    # Work-key death sentinel
    days_left = (WORK_KEY_DEATH - now.date()).days
    if days_left >= 0:
        findings.append(
            Finding(
                "work-key-death",
                f"work Anthropic key dies in {days_left} days (2026-07-31) — provider swap must be live",
                score=float(max(1, 31 - days_left) * 2),
                urgent=days_left <= 7,
            )
        )

    # CREDS-PENDING-ROTATION sentinel
    creds_dir_str = os.environ.get("AGENTIC_CREDS_DIR")
    if creds_dir_str:
        creds_dir = Path(creds_dir_str)
        if creds_dir.exists() and any(creds_dir.iterdir()):
            age = (now.date() - date.fromtimestamp(creds_dir.stat().st_mtime)).days
            findings.append(
                Finding(
                    "creds-rotation",
                    f"CREDS-PENDING-ROTATION is {age} days old",
                    float(age),
                )
            )

    return findings


def _scan_masters(store, today: date) -> list[Finding]:
    findings = []
    for _cat, _idx, task in store.list(include_done=False):
        if _MASTERS_TAG not in {t.lower() for t in task.tags} or task.due is None:
            continue
        days_left = (task.due - today).days
        if days_left < 0 or days_left > _MASTERS_HORIZON_DAYS:
            continue
        findings.append(
            Finding(
                f"masters-{_slug(task.text)}",
                f"masters: {task.text} due in {days_left}d ({task.due.isoformat()})",
                score=float(_MASTERS_HORIZON_DAYS - days_left),
                urgent=days_left <= _MASTERS_URGENT_DAYS,
            )
        )
    return findings


def _scan_events(events, now: datetime) -> list[Finding]:
    findings = []
    for e in events:
        if now <= e.start <= now + _EVENT_HORIZON:
            findings.append(
                Finding(
                    f"event-{_slug(e.title)}",
                    f"up next {e.start:%H:%M}: {e.title}",
                    score=1.0,
                    urgent=True,
                )
            )
    return findings


def scan(
    store, brain_root: Path, now: datetime, events=()
) -> list[Finding]:
    today = now.date()
    return (
        _scan_projects(brain_root, today)
        + _scan_tasks(store, brain_root, today)
        + _scan_sentinels(now)
        + _scan_masters(store, today)
        + _scan_events(events, now)
    )
