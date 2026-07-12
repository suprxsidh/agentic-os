from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

from agentic_os.brain import BrainStore
from agentic_os.calendar_types import CalendarEvent
from agentic_os.noticer import WORK_KEY_DEATH, Finding, scan


NOW = datetime(2026, 7, 12, 12, 0)


def _brain(tmp_path, monkeypatch) -> Path:
    brain = tmp_path / "brain"
    brain.mkdir()
    (brain / "tasks").mkdir()
    (brain / "projects").mkdir()
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    return brain


def _age(path: Path, days: int) -> None:
    """Age a file back by days using os.utime."""
    import os
    import time
    now = time.time()
    then = now - (days * 86400)
    os.utime(path, (then, then))


def test_scan_stale_project(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    (brain / "projects" / "proj-stale.md").write_text("Progress: stalled on upstream API\n")
    _age(brain / "projects" / "proj-stale.md", 5)

    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW)}
    keys = [f.key for f in scan(BrainStore(brain), brain, NOW)]
    assert "proj-proj-stale" in keys
    assert findings["proj-proj-stale"].score == 10.0  # 5 days × 2 (waiting)
    assert "blocked on" in findings["proj-proj-stale"].text.lower() or "stalled" in findings["proj-proj-stale"].text.lower()


def test_scan_fresh_project(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    (brain / "projects" / "proj-fresh.md").write_text("Recently updated.\n")
    _age(brain / "projects" / "proj-fresh.md", 2)

    keys = [f.key for f in scan(BrainStore(brain), brain, NOW)]
    assert "proj-fresh" not in keys


def test_overdue_task_finding(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    (brain / "tasks" / "personal.md").write_text("- [ ] renew passport !2026-07-09\n")
    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW)}
    task_findings = [f for k, f in findings.items() if k.startswith("task-")]
    assert task_findings
    assert task_findings[0].score == 4.0  # 3 days overdue + 1
    assert "renew passport" in task_findings[0].text


def test_work_key_sentinel_urgent_within_7_days(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    near = datetime.combine(WORK_KEY_DEATH, NOW.time()) - timedelta(days=5)
    findings = {f.key: f for f in scan(BrainStore(brain), brain, near)}
    assert findings["work-key-death"].urgent

    far = scan(BrainStore(brain), brain, NOW)  # 19 days out
    assert not {f.key: f for f in far}["work-key-death"].urgent

    after = datetime.combine(WORK_KEY_DEATH, NOW.time()) + timedelta(days=1)
    assert "work-key-death" not in {f.key for f in scan(BrainStore(brain), brain, after)}


def test_creds_dir_sentinel(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    creds = tmp_path / "CREDS-PENDING-ROTATION"
    creds.mkdir()
    (creds / "old.txt").write_text("x")
    _age(creds, 10)
    monkeypatch.setenv("AGENTIC_CREDS_DIR", str(creds))

    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW)}
    assert findings["creds-pending"].score == 10.0


def test_event_within_2h(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    event = CalendarEvent(
        title="Team sync", start=NOW + timedelta(minutes=30), end=NOW + timedelta(minutes=60), calendar_name="work"
    )
    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW, [event])}
    assert "event-team-sync" in findings
    assert findings["event-team-sync"].urgent
    assert findings["event-team-sync"].score == 1.0
