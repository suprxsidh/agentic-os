import json
from datetime import date, datetime, timedelta

from agentic_os import activity


def test_categorize():
    assert activity.categorize("Antigravity IDE") == "editor"
    for n in ("iTerm2", "Terminal", "Ghostty", "WezTerm"):
        assert activity.categorize(n) == "terminal"
    for n in ("Arc", "Google Chrome", "Safari"):
        assert activity.categorize(n) == "browser"
    for n in ("Slack", "Microsoft Teams"):
        assert activity.categorize(n) == "chat"
    assert activity.categorize("Finder") == "other"


def test_append_event_writes_json_lines(tmp_path):
    now = datetime(2026, 11, 4, 9, 30, 0)
    activity.append_event(tmp_path, now, "app", name="Arc", category="browser")
    activity.append_event(tmp_path, now, "sleep")
    f = tmp_path / "kai" / "activity" / "2026-11-04.jsonl"
    lines = f.read_text().splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["kind"] == "app" and first["name"] == "Arc" and first["t"].startswith("2026-11-04T09:30")
    assert json.loads(lines[1])["kind"] == "sleep"


def test_prune_removes_old_files(tmp_path):
    d = tmp_path / "kai" / "activity"
    d.mkdir(parents=True)
    today = date(2026, 11, 4)
    old = today - timedelta(days=91)
    new = today - timedelta(days=89)
    (d / f"{old.isoformat()}.jsonl").write_text("{}\n")
    (d / f"{new.isoformat()}.jsonl").write_text("{}\n")
    (d / "notes.txt").write_text("keep")
    assert activity.prune(tmp_path, today) == 1
    assert not (d / f"{old.isoformat()}.jsonl").exists()
    assert (d / f"{new.isoformat()}.jsonl").exists()
    assert (d / "notes.txt").exists()
