from datetime import datetime

from agentic_os import activity, audio, cli, office


def test_activity_status_prints_summary(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path))
    monkeypatch.setattr(office, "current_fingerprints", lambda: {"en0": "11:22:33:44:55:66"})
    monkeypatch.setattr(audio, "read_audio",
                        lambda root: audio.AudioState(50, False, "MacBook Pro Speakers", False))
    activity.append_event(tmp_path, datetime.now(), "app", name="Arc", category="browser")
    assert cli.main(["activity", "status"]) == 0
    out = capsys.readouterr().out
    for needle in ("place: other", "MacBook Pro Speakers", "mode: observe", "observe_until:",
                   "fires: 0", "would_fires: 0", "overrides: 0", "events today: 1"):
        assert needle in out, needle
