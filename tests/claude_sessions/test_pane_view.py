"""The phone view of a pane: clean transcript body plus the live bottom of the screen."""
import json

from agentic_os import claude_sessions as cs
from agentic_os import claude_transcripts as ct

SID = "0e56c21b-63d2-4946-b1bf-3f353170613a"
OLD_SCREEN = "\n".join(["11. Is an alarm set for six fifteen", "12. Was the meeting at three",
                        "3. Also running now", "Do you want to proceed?", " ❯ 1. Yes", "   2. No", "Esc to cancel"])


def _write(tmp_path, monkeypatch, text):
    proj = tmp_path / "projects" / "p"
    proj.mkdir(parents=True)
    entry = {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}
    (proj / f"{SID}.jsonl").write_text(json.dumps(entry) + "\n")
    ev = tmp_path / "events.jsonl"
    ev.write_text(json.dumps({"pane_id": "1", "session_id": SID}) + "\n")
    monkeypatch.setattr(ct, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(ct, "EVENTS_PATH", ev)


def test_transcript_keeps_list_lines_and_ends_with_live_screen(fake, tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, "Answers:\n1. first\n2. second\n\n3. third")
    fake.panes[1]["screen"] = OLD_SCREEN
    lines = cs.pane_view_lines(1, 60)
    plain = [cs.strip_escapes(x) for x in lines]
    assert plain[:4] == ["claude: Answers:", "  1. first", "  2. second", "  3. third"]
    assert "screen now" in plain[4]
    assert plain[-1] == "Esc to cancel" and "   2. No" in plain


def test_no_transcript_falls_back_to_screen(fake):
    fake.panes[1]["screen"] = OLD_SCREEN
    lines = cs.pane_view_lines(1, 60)
    assert [cs.strip_escapes(x) for x in lines][:2] == OLD_SCREEN.splitlines()[:2]
    assert not any("screen now" in x for x in lines)


def test_view_never_exceeds_n_and_hides_secrets(fake, tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, "\n".join(f"line {i}" for i in range(100)) + "\nkey sk-ant-api03-" + "A1b2C3d4E5" * 5)
    lines = cs.pane_view_lines(1, 20)
    assert len(lines) <= 20
    assert not any("sk-ant" in x for x in lines)
