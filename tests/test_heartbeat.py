import json
from datetime import date, datetime

from agentic_os.heartbeat import in_brief_window, load_state, run_tick, save_state, should_tick

EVENING = datetime(2026, 7, 12, 19, 30)
NOON = datetime(2026, 7, 12, 12, 0)


def test_should_tick_gates_30_minutes():
    assert should_tick(NOON, {})
    assert not should_tick(NOON, {"last_tick": "2026-07-12T11:45:00"})
    assert should_tick(NOON, {"last_tick": "2026-07-12T11:29:00"})


def test_brief_window_default_and_override(monkeypatch):
    assert in_brief_window(EVENING)
    assert not in_brief_window(NOON)
    monkeypatch.setenv("KAI_BRIEF_WINDOW", "11:00-13:00")
    assert in_brief_window(NOON)


def test_brief_window_falls_back_to_default_on_malformed_env(monkeypatch):
    monkeypatch.setenv("KAI_BRIEF_WINDOW", "garbage")
    assert in_brief_window(EVENING)
    assert not in_brief_window(NOON)


def test_should_tick_treats_corrupt_last_tick_as_no_last_tick():
    assert should_tick(NOON, {"last_tick": "not-a-date"})


def test_state_roundtrip(tmp_path):
    save_state(tmp_path, {"last_brief": "2026-07-12"})
    assert load_state(tmp_path)["last_brief"] == "2026-07-12"
    assert load_state(tmp_path / "missing") == {}


def _wire(monkeypatch, tmp_path, findings, brief_result="- a brief\n- Recommendation: x"):
    brain = tmp_path / "brain"
    (brain / "kai").mkdir(parents=True)
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    state = tmp_path / "state"
    state.mkdir()
    notifications = []
    monkeypatch.setattr("agentic_os.heartbeat.scan", lambda *a, **k: findings)
    monkeypatch.setattr(
        "agentic_os.heartbeat.send_notification", lambda t, b: notifications.append((t, b))
    )
    briefs = []
    def fake_brief(chain, brain_root, state_dir, fnd, today):
        briefs.append(fnd)
        return brief_result
    monkeypatch.setattr("agentic_os.heartbeat.run_brief", fake_brief)
    return brain, state, notifications, briefs


def test_urgent_finding_notifies_once_per_day(tmp_path, monkeypatch):
    from agentic_os.noticer import Finding

    findings = [Finding("event-standup", "up next 12:45: standup", 1.0, urgent=True)]
    brain, state, notifications, _ = _wire(monkeypatch, tmp_path, findings)
    run_tick(NOON, store=None, brain_root=brain, state_dir=state, chain=None)
    run_tick(NOON, store=None, brain_root=brain, state_dir=state, chain=None)
    assert len(notifications) == 1  # deduped via state["notified"]
    assert "standup" in notifications[0][1]


def test_brief_fires_once_in_window(tmp_path, monkeypatch):
    from agentic_os.noticer import Finding

    findings = [Finding("proj-vyoma", "vyoma untouched 5 days", 10.0)]
    brain, state, _, briefs = _wire(monkeypatch, tmp_path, findings)
    run_tick(NOON, store=None, brain_root=brain, state_dir=state, chain=None)
    assert briefs == []  # outside window
    run_tick(EVENING, store=None, brain_root=brain, state_dir=state, chain=None)
    run_tick(EVENING, store=None, brain_root=brain, state_dir=state, chain=None)
    assert len(briefs) == 1  # once per day
    assert json.loads((state / "kai_state.json").read_text())["last_brief"] == "2026-07-12"


def test_findings_sync_into_loops(tmp_path, monkeypatch):
    from agentic_os.loops import read_loops
    from agentic_os.noticer import Finding

    findings = [Finding("proj-vyoma", "vyoma untouched 5 days", 10.0)]
    brain, state, _, _ = _wire(monkeypatch, tmp_path, findings)
    run_tick(NOON, store=None, brain_root=brain, state_dir=state, chain=None)
    assert [l.key for l in read_loops(brain)] == ["proj-vyoma"]


def test_run_tick_purges_sessions_older_than_7_days(tmp_path, monkeypatch):
    from agentic_os.sessions import append_exchange

    findings = []
    brain, state, _, _ = _wire(monkeypatch, tmp_path, findings)
    append_exchange(brain, date(2026, 6, 1), "old q", "old a")  # way stale
    append_exchange(brain, NOON.date(), "today q", "today a")
    run_tick(NOON, store=None, brain_root=brain, state_dir=state, chain=None)
    sessions_dir = brain / "kai" / "sessions"
    remaining = {p.name for p in sessions_dir.glob("*.md")}
    assert remaining == {f"{NOON.date().isoformat()}.md"}


def test_run_tick_survives_purge_failure(tmp_path, monkeypatch):
    findings = []
    brain, state, _, _ = _wire(monkeypatch, tmp_path, findings)
    monkeypatch.setattr(
        "agentic_os.heartbeat.purge_old_sessions",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    # must not raise — heartbeat degrades gracefully on any failure here
    run_tick(NOON, store=None, brain_root=brain, state_dir=state, chain=None)
    assert json.loads((state / "kai_state.json").read_text())["last_tick"]


def test_tick_expires_loops_past_deadline(tmp_path, monkeypatch):
    from agentic_os.loops import Loop, read_loops, write_loops

    brain, state, _, _ = _wire(monkeypatch, tmp_path, [])
    write_loops(brain, [Loop("old", "dead date", until=date(2026, 7, 11)), Loop("live", "fine")])
    run_tick(NOON, store=None, brain_root=brain, state_dir=state, chain=None)
    assert {l.key: l.status for l in read_loops(brain)} == {"old": "done", "live": "open"}
