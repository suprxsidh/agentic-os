"""Block U4: the Mac sends the running line (stage, step, minutes) over the phone link."""
import time

from agentic_os import phone_link as pl
from agentic_os import progress

STAGES = ["Plan", "Code", "Test", "Done"]


def _setup(monkeypatch, tmp_path):
    status = tmp_path / "status"
    monkeypatch.setenv("KAI_RUN_STATUS_DIR", str(status))
    monkeypatch.setenv("AGENTIC_PHONE_DIR", str(tmp_path / "phone"))
    sent = []
    monkeypatch.setattr(pl, "send", lambda msg, ttl=0, private=False: sent.append((msg, ttl)) or 1)
    # F1: the running line shows only jobs that run now. These tests use the stage key "k" as a live job.
    from agentic_os import builds
    monkeypatch.setattr(builds, "live_stage_keys", lambda brain: {"k"})
    return status, sent


def test_idle_and_never_sent_stays_silent(monkeypatch, tmp_path):
    _, sent = _setup(monkeypatch, tmp_path)
    assert pl.send_progress() is False
    assert sent == []


def test_running_job_is_sent_once_until_it_changes(monkeypatch, tmp_path):
    status, sent = _setup(monkeypatch, tmp_path)
    progress.start(status, "k", "kai-build", "fix the thing", STAGES, "Plan", time.time())
    assert pl.send_progress() is True
    msg, ttl = sent[0]
    assert msg["type"] == "progress" and msg["running"] is True
    assert msg["stage"] == "Plan" and msg["step"] == 1 and msg["steps"] == 4 and msg["mins"] == 0
    assert ttl == pl.PROGRESS_TTL_S
    assert pl.send_progress() is False  # unchanged
    progress.move(status, "k", "Code", time.time())
    assert pl.send_progress() is True
    assert sent[1][0]["stage"] == "Code"


def test_finish_sends_running_false_once(monkeypatch, tmp_path):
    status, sent = _setup(monkeypatch, tmp_path)
    progress.start(status, "k", "kai-build", "x", STAGES, "Plan", time.time())
    pl.send_progress()
    progress.finish(status, "k", "done", time.time())
    assert pl.send_progress() is True
    assert sent[-1][0]["running"] is False
    assert pl.send_progress() is False


def test_force_sends_even_when_idle(monkeypatch, tmp_path):
    _, sent = _setup(monkeypatch, tmp_path)
    assert pl.send_progress(force=True) is True
    assert sent[0][0]["running"] is False


def test_send_failure_never_raises(monkeypatch, tmp_path):
    status, _ = _setup(monkeypatch, tmp_path)

    def boom(msg, ttl=0, private=False):
        raise OSError("down")
    monkeypatch.setattr(pl, "send", boom)
    monkeypatch.setattr(pl, "log_event", lambda *a, **k: None)
    progress.start(status, "k", "kai-build", "x", STAGES, "Plan", time.time())
    assert pl.send_progress() is False
