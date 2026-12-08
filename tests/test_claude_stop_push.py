"""A Claude Stop event pushes "Your job finished" to the phone through ntfy (no content)."""
import json

from agentic_os import claude_alerts, ntfy


def _write(p, *rows):
    with open(p, "a") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def _watcher(tmp_path):
    p = tmp_path / "events.jsonl"
    p.write_text("")
    w = claude_alerts.AlertWatcher(path=p)
    w.poll()  # first look: start at end of file
    return w, p


def test_stop_event_pushes_done(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(ntfy, "alert", lambda text, force=False: sent.append((text, force)) or True)
    w, p = _watcher(tmp_path)
    _write(p, {"event": "Stop", "session_id": "s1", "cwd": "/x/y"})
    w.poll()
    assert sent == [(ntfy.DONE_TEXT, True)]


def test_other_events_and_empty_session_push_nothing(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(ntfy, "alert", lambda text, force=False: sent.append(text) or True)
    w, p = _watcher(tmp_path)
    _write(p, {"event": "Notification", "session_id": "s1", "text": "Claude is waiting for your input"},
           {"event": "Stop", "session_id": ""}, {"event": "SubagentStop", "session_id": "s1"})
    w.poll()
    assert sent == []


def test_old_stop_events_do_not_fire_on_first_look(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(ntfy, "alert", lambda text, force=False: sent.append(text) or True)
    p = tmp_path / "events.jsonl"
    _write(p, {"event": "Stop", "session_id": "old"})
    claude_alerts.AlertWatcher(path=p).poll()
    assert sent == []


def test_ntfy_failure_never_raises(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(ntfy, "alert", boom)
    w, p = _watcher(tmp_path)
    _write(p, {"event": "Stop", "session_id": "s1"})
    assert w.poll() == 0
