from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from .plate import build_plate


WORK_KEY_DEATH = date(2026, 7, 31)
_WAITING_RE = re.compile(r"blocked on|waiting (?:on|for)|stalled", re.IGNORECASE)
_STALE_DAYS_MIN = 3
_EVENT_HORIZON = timedelta(hours=2)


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
        match = _WAITING_RE.search(text)
        waiting = bool(match)
        score = float(days) * (2.0 if waiting else 1.0)
        suffix = f" ({match.group()})" if waiting and match else ""
        findings.append(
            Finding(f"proj-{p.stem}", f"{p.stem} untouched {days} days{suffix}", score)
        )
    return findings


def _scan_tasks(store, brain_root: Path, today: date) -> list[Finding]:
    plate = build_plate(store, brain_root, [], today)
    findings = []
    for _cat, _idx, task in plate.overdue:
        score = (today - task.due).days + 1
        findings.append(
            Finding(
                f"task-{_slug(task.text)}",
                f"{task.text} is {(today - task.due).days} days overdue",
                float(score),
            )
        )
    return findings


def _scan_sentinels(now: datetime) -> list[Finding]:
    findings = []

    # Work-key death sentinel
    days_until_death = (WORK_KEY_DEATH - now.date()).days
    if days_until_death >= 0:
        urgent = days_until_death <= 7
        findings.append(
            Finding(
                "work-key-death",
                f"work key expires {WORK_KEY_DEATH.isoformat()} ({days_until_death} days)",
                float(days_until_death),
                urgent=urgent,
            )
        )

    # CREDS-PENDING-ROTATION sentinel
    creds_dir_str = os.environ.get("AGENTIC_CREDS_DIR")
    if creds_dir_str:
        creds_dir = Path(creds_dir_str)
        if creds_dir.exists() and any(creds_dir.iterdir()):
            age_seconds = datetime.now().timestamp() - creds_dir.stat().st_mtime
            age_days = int(age_seconds / 86400)
            findings.append(
                Finding(
                    "creds-pending",
                    f"CREDS-PENDING-ROTATION is {age_days} days old",
                    float(age_days),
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
        + _scan_events(events, now)
    )
