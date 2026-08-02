from __future__ import annotations

import os
from datetime import date, datetime, timedelta
from pathlib import Path

from agentic_os.brain import BrainStore
from agentic_os.calendar_types import CalendarEvent
from agentic_os.noticer import WORK_KEY_DEATH, Finding, scan


NOW = datetime(2026, 7, 12, 12, 0)


def _brain(tmp_path, monkeypatch) -> Path:
    brain = tmp_path / "brain"
    (brain / "projects").mkdir(parents=True)
    (brain / "tasks").mkdir()
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    monkeypatch.setenv("AGENTIC_CREDS_DIR", str(tmp_path / "no-such-dir"))
    return brain


def _age(path: Path, days: int) -> None:
    ts = (NOW - timedelta(days=days)).timestamp()
    os.utime(path, (ts, ts))


def test_stale_project_scores_days_times_waiting(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    p = brain / "projects" / "vyoma.md"
    p.write_text("# vyoma\nBlocked on: API schema answer from Rahul\n")
    _age(p, 5)
    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW)}
    assert findings["proj-vyoma"].score == 10.0  # 5 days x 2 (human-waiting)
    assert "vyoma" in findings["proj-vyoma"].text


def test_fresh_project_produces_no_finding(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    p = brain / "projects" / "fresh.md"
    p.write_text("# fresh\n")
    _age(p, 1)
    keys = [f.key for f in scan(BrainStore(brain), brain, NOW)]
    assert "proj-fresh" not in keys


def test_overdue_task_finding(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    (brain / "tasks" / "personal.md").write_text("- [ ] renew passport !2026-07-09\n")
    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW)}
    task_findings = [f for k, f in findings.items() if k.startswith("task-")]
    assert task_findings and task_findings[0].score == 4.0  # 3 days overdue + 1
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
    assert findings["creds-rotation"].score == 10.0


def test_imminent_event_is_urgent(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    soon = CalendarEvent(
        title="standup", start=NOW + timedelta(minutes=45),
        end=NOW + timedelta(minutes=75), calendar_name="work",
    )
    later = CalendarEvent(
        title="dinner", start=NOW + timedelta(hours=6),
        end=NOW + timedelta(hours=7), calendar_name="personal",
    )
    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW, [soon, later])}
    assert findings["event-standup"].urgent
    assert "event-dinner" not in findings


def test_masters_task_urgent_within_7_days(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = (NOW.date() + timedelta(days=5)).isoformat()
    (brain / "tasks" / "personal.md").write_text(
        f"- [ ] submit SOP draft !{due} #masters\n"
    )
    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW)}
    masters_findings = [f for k, f in findings.items() if k.startswith("masters-")]
    assert masters_findings and masters_findings[0].urgent
    assert "submit SOP draft" in masters_findings[0].text
    assert "due in 5d" in masters_findings[0].text
    assert masters_findings[0].score == 25.0


def test_masters_task_not_urgent_beyond_7_days(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = (NOW.date() + timedelta(days=20)).isoformat()
    (brain / "tasks" / "personal.md").write_text(
        f"- [ ] pick recommenders !{due} #masters\n"
    )
    findings = [f for f in scan(BrainStore(brain), brain, NOW) if f.key.startswith("masters-")]
    assert findings and not findings[0].urgent


def test_masters_task_beyond_horizon_produces_no_finding(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = (NOW.date() + timedelta(days=45)).isoformat()
    (brain / "tasks" / "personal.md").write_text(
        f"- [ ] far off thing !{due} #masters\n"
    )
    keys = [f.key for f in scan(BrainStore(brain), brain, NOW)]
    assert not any(k.startswith("masters-") for k in keys)


def test_masters_task_without_due_date_ignored(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    (brain / "tasks" / "personal.md").write_text("- [ ] think about masters #masters\n")
    keys = [f.key for f in scan(BrainStore(brain), brain, NOW)]
    assert not any(k.startswith("masters-") for k in keys)


def test_non_masters_task_ignored(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = (NOW.date() + timedelta(days=3)).isoformat()
    (brain / "tasks" / "personal.md").write_text(f"- [ ] renew passport !{due}\n")
    keys = [f.key for f in scan(BrainStore(brain), brain, NOW)]
    assert not any(k.startswith("masters-") for k in keys)


def test_overdue_masters_task_produces_no_masters_finding(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = (NOW.date() - timedelta(days=2)).isoformat()
    (brain / "tasks" / "personal.md").write_text(
        f"- [ ] late thing !{due} #masters\n"
    )
    keys = [f.key for f in scan(BrainStore(brain), brain, NOW)]
    assert not any(k.startswith("masters-") for k in keys)


def test_masters_task_due_today_is_peak_urgency(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = NOW.date().isoformat()
    (brain / "tasks" / "personal.md").write_text(
        f"- [ ] final submission !{due} #masters\n"
    )
    findings = {f.key: f for f in scan(BrainStore(brain), brain, NOW)}
    masters_findings = [f for k, f in findings.items() if k.startswith("masters-")]
    assert masters_findings and masters_findings[0].urgent
    assert masters_findings[0].score == 30.0
    assert "due in 0d" in masters_findings[0].text


def test_masters_task_exactly_7_days_is_urgent(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = (NOW.date() + timedelta(days=7)).isoformat()
    (brain / "tasks" / "personal.md").write_text(
        f"- [ ] recommender reminder !{due} #masters\n"
    )
    findings = [f for f in scan(BrainStore(brain), brain, NOW) if f.key.startswith("masters-")]
    assert findings and findings[0].urgent


def test_masters_task_exactly_30_days_is_included_and_not_urgent(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = (NOW.date() + timedelta(days=30)).isoformat()
    (brain / "tasks" / "personal.md").write_text(
        f"- [ ] far boundary thing !{due} #masters\n"
    )
    findings = [f for f in scan(BrainStore(brain), brain, NOW) if f.key.startswith("masters-")]
    assert findings and not findings[0].urgent


def test_masters_tag_is_case_insensitive(tmp_path, monkeypatch):
    brain = _brain(tmp_path, monkeypatch)
    due = (NOW.date() + timedelta(days=5)).isoformat()
    (brain / "tasks" / "personal.md").write_text(
        f"- [ ] hand-typed tag !{due} #Masters\n"
    )
    keys = [f.key for f in scan(BrainStore(brain), brain, NOW) if f.key.startswith("masters-")]
    assert keys
