"""Stubs for phone block 4 step 1. Written from the spec only.

No real wezterm, no real process lookup, no real pane. The log and the events
file go to a tmp dir through PHONE_LOG_PATH and AGENTIC_STATE.
"""
import json
from pathlib import Path

import pytest

from agentic_os import claude_sessions as cs

CLAUDE_PROMPT = "Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\nEsc to cancel"
IDLE_CLAUDE = "╭──────────────╮\n│ >            │\n╰──────────────╯\n  ? for shortcuts"
SHELL = "suprasidh@mac ~ % "
VIM = "~\n~\n-- INSERT --"

PANES = {
    1: dict(tty="/dev/ttys001", procs=["claude"], cwd="file://mac.local/Users/x/coding-projects/app", screen=CLAUDE_PROMPT),
    2: dict(tty="/dev/ttys002", procs=["zsh"], cwd="file://mac.local/Users/x/coding-projects/app", screen=SHELL),
    3: dict(tty="/dev/ttys003", procs=["claude"], cwd="file://mac.local" + str(Path.home()).replace(" ", "%20") + "/Intern%20Projects/Blue%20Ocean", screen=CLAUDE_PROMPT),
    4: dict(tty="/dev/ttys004", procs=["claude"], cwd="file://mac.local/Users/x/coding-projects/app", screen=VIM),
}


class Fake:
    def __init__(self):
        self.panes = {k: dict(v) for k, v in PANES.items()}
        self.calls = []

    def sent(self):
        return [c for c in self.calls if c and c[0] == "send-text"]

    def wezterm(self, *args, input_text=None):
        self.calls.append(args)
        if args[0] == "list":
            return json.dumps([{"pane_id": k, "title": f"t{k}", "cwd": v["cwd"], "tty_name": v["tty"]}
                               for k, v in self.panes.items()])
        if args[0] == "get-text":
            pid = int(args[args.index("--pane-id") + 1])
            return self.panes[pid]["screen"]
        if args[0] == "send-text":
            return ""
        raise AssertionError(f"unexpected wezterm call {args}")

    def fg(self, tty):
        for v in self.panes.values():
            if v["tty"] == tty:
                return list(v["procs"])
        return []


@pytest.fixture
def fake(monkeypatch, tmp_path):
    f = Fake()
    monkeypatch.setattr(cs, "_wezterm", f.wezterm)
    monkeypatch.setattr(cs, "_foreground_commands", f.fg)
    monkeypatch.setattr(cs, "_process_table", lambda: [])     # no real ps: no other terminals
    monkeypatch.setenv("PHONE_LOG_PATH", str(tmp_path / "phone_log.jsonl"))
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    f.log = tmp_path / "phone_log.jsonl"
    f.tmp = tmp_path
    return f


@pytest.fixture(autouse=True)
def _no_real_transcripts(tmp_path, monkeypatch):
    """Keep the machine's real ~/.claude transcripts out of the pane tests."""
    from agentic_os import claude_transcripts as ct
    monkeypatch.setattr(ct, "PROJECTS_DIR", tmp_path / "no-projects")
    monkeypatch.setattr(ct, "EVENTS_PATH", tmp_path / "no-events.jsonl")
