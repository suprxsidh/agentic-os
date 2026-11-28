import os
"""Tests for Kai hands v3 block 1: mac_control, timer, reminder, run_shortcut.
Spec: docs/superpowers/specs/2026-11-18-kai-hands-v3-design.md

INTERFACE CONTRACT (the coder implements exactly this)

New module src/agentic_os/hands_mac.py. It must NOT import hands.py (hands_tools, hands_store,
brain, task_model, config are fine). All failures raise hands_store.HandsError. Every handler takes
one dict (the args) and returns a short str for the banner.

Injection points (module attributes, tests replace them):
  RUNNER(argv: list[str], timeout=10) -> subprocess.CompletedProcess   every outside command goes
      through it; code never calls subprocess itself. rc != 0 -> HandsError.
  NOW() -> datetime                naive local wall time.

Tasks live in brain_root()/tasks/<category>.md (env AGENTIC_BRAIN), written with
brain.BrainStore / task_model.to_line (format "- [ ] text !YYYY-MM-DD").

ACTIONS: tuple of the 8 allowed mac_control action names:
  volume, mute, unmute, dark_mode, brightness, sleep_display, wifi, screenshot.

mac_control(args: {"action": str, "value": str (optional)}) -> str
  The action is checked against ACTIONS and the value is validated BEFORE any RUNNER call.
  Exactly one RUNNER call per success (argv exact):
    volume  value "0".."100"   ["osascript","-e","set volume output volume <n>"]
    mute                       ["osascript","-e","set volume output muted true"]
    unmute                     ["osascript","-e","set volume output muted false"]
    dark_mode on|off|toggle    ["osascript","-e",'tell application "System Events" to tell appearance preferences to set dark mode to true']
                               (off: ... to false ; toggle: ... to not dark mode)
    brightness "up"|"down" optionally followed by " <n>", n 1..8, default 1. One osascript call:
       ["osascript","-e",'tell application "System Events"\nrepeat <n> times\nkey code <144 up|145 down>\nend repeat\nend tell']
    sleep_display              ["pmset","displaysleepnow"]
    wifi on|off                ["networksetup","-setairportpower","en0","on"|"off"]
    screenshot                 ["screencapture","-x",f"{Path.home()}/Desktop/kai-screenshot-{NOW():%Y%m%d-%H%M%S}.png"]
  Return text for volume contains the number.

timer(args: {"minutes": int, "label": str (optional)}) -> str
  1..600 (bool and out of range rejected, no RUNNER call). One call:
  ["terminal-notifier","-title","Kai","-message",<label or "Timer done">,"-in",f"{minutes}m"]
  Return text contains the minutes.

reminder(args: {"text": str, "when": str ISO naive date-time}) -> str
  when <= NOW() or not ISO -> HandsError, nothing written, no RUNNER call. text empty or holding a
  control character/newline -> HandsError.
  0 < delta <= 24 h: one call ["terminal-notifier","-title","Kai","-message",text,"-in",f"{m}m"]
      with m = ceil(delta seconds / 60) (at least 1). Writes no task.
  delta > 24 h: no RUNNER call; appends exactly one line
      to_line(Task(text=text, due=when.date())) + "\n" to brain_root()/tasks/personal.md.
      Existing content is kept byte for byte as a prefix. A missing file is created by
      BrainStore (header + line). Return text contains the date YYYY-MM-DD.

run_shortcut(args: {"name": str}) -> str
  Call 1: ["shortcuts","list"]. Names are its stdout lines (stripped). The name must match one
  line case-insensitively after strip. Unknown -> HandsError whose message contains the name; no
  second call. Match -> ["shortcuts","run",<name exactly as listed>]; return contains that name.

Logs: these handlers write no hands-log row; if HANDS_LOG exists it must not hold the text or label.

hands.py (edit, block 4): REGISTRY gains:
  "mac_control": ({"action": (str, True), "value": (str, False)}, hands_mac.mac_control)
  "timer": ({"minutes": (int, True), "label": (str, False)}, hands_mac.timer)
  "reminder": ({"text": (str, True), "when": (str, True)}, hands_mac.reminder)
  "run_shortcut": ({"name": (str, True)}, hands_mac.run_shortcut)
"""
import ast
import subprocess
from datetime import date, datetime
from pathlib import Path

import pytest

from agentic_os import hands, hands_tools
from agentic_os import hands_mac as hm
from agentic_os.brain import BrainStore
from agentic_os.hands_store import HandsError
from agentic_os.task_model import Task, to_line

FAKE_NOW = datetime(2026, 11, 18, 10, 0, 0)


class Runner:
    """Fake for hands_mac.RUNNER. Records argv; answers from replies (argv prefix -> rc,out,err)."""

    def __init__(self):
        self.calls, self.replies = [], []

    def on(self, *prefix, rc=0, out="", err=""):
        self.replies.append((list(prefix), (rc, out, err)))

    def __call__(self, argv, timeout=10):
        self.calls.append(list(argv))
        rc, out, err = next((r for p, r in reversed(self.replies) if argv[:len(p)] == p), (0, "", ""))
        return subprocess.CompletedProcess(argv, rc, out, err)


@pytest.fixture(autouse=True)
def no_real_tools(monkeypatch):
    def no_real(*a, **k):
        raise AssertionError(f"real tool call attempted: {a!r}")
    monkeypatch.setattr(hm, "RUNNER", no_real)
    monkeypatch.setattr(hands_tools, "RUNNER", no_real)
    monkeypatch.setattr(subprocess, "run", no_real)
    monkeypatch.setattr(subprocess, "Popen", no_real)
    monkeypatch.setattr(hm, "NOW", lambda: FAKE_NOW)


def test_guard_blocks_real_calls():
    with pytest.raises(AssertionError, match="real tool call"):
        hm.RUNNER(["osascript", "-e", "x"])
    with pytest.raises(AssertionError, match="real tool call"):
        subprocess.run(["open", "x"])


@pytest.fixture
def run(tmp_path, monkeypatch):
    r = Runner()
    monkeypatch.setattr(hm, "RUNNER", r)
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "brain"))
    monkeypatch.setenv("HANDS_LOG", str(tmp_path / "hands_log.jsonl"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return r


def personal(tmp_path) -> Path:
    return tmp_path / "brain" / "tasks" / "personal.md"


def test_module_does_not_import_hands():
    tree = ast.parse(Path(hm.__file__).read_text())
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            assert not (n.level >= 1 and n.module == "hands"), "hands_mac imports hands"
            assert not (n.module is None and any(a.name == "hands" for a in n.names)), "imports hands"
            assert n.module != "agentic_os.hands"
        if isinstance(n, ast.Import):
            assert all(a.name != "agentic_os.hands" for a in n.names)


# ---- mac_control ----
def test_actions_constant_is_the_allowlist():
    assert set(hm.ACTIONS) == {"volume", "mute", "unmute", "dark_mode", "brightness",
                               "sleep_display", "wifi", "screenshot"}


@pytest.mark.parametrize("n", ["0", "1", "40", "100"])
def test_volume_argv(run, n):
    out = hm.mac_control({"action": "volume", "value": n})
    (call,) = run.calls  # one osascript call: read the old level, set the new one
    assert call[:2] == ["osascript", "-e"] and f"set volume output volume {n}\n" in call[2]
    assert n in out


@pytest.mark.parametrize("bad", ["-1", "101", "1000", "abc", "", "40.5", " ", "1e2"])
def test_volume_rejects_out_of_range_before_any_command(run, bad):
    with pytest.raises(HandsError):
        hm.mac_control({"action": "volume", "value": bad})
    assert run.calls == []


def test_volume_needs_value(run):
    with pytest.raises(HandsError):
        hm.mac_control({"action": "volume"})
    assert run.calls == []


def test_mute_and_unmute(run):
    hm.mac_control({"action": "mute"})
    hm.mac_control({"action": "unmute"})
    assert [c[2].splitlines()[1] for c in run.calls] == ["set volume output muted true",
                                                         "set volume output muted false"]


@pytest.mark.parametrize("value,tail", [("on", "to true"), ("off", "to false"), ("toggle", "to not dark mode")])
def test_dark_mode_argv(run, value, tail):
    hm.mac_control({"action": "dark_mode", "value": value})
    (call,) = run.calls  # one call: read the old mode, set the new one
    assert 'tell application "System Events" to tell appearance preferences' in call[2]
    assert f"set dark mode {tail}\n" in call[2]


@pytest.mark.parametrize("value", ["", "maybe", "dark"])
def test_dark_mode_rejects_bad_value(run, value):
    with pytest.raises(HandsError):
        hm.mac_control({"action": "dark_mode", "value": value})
    assert run.calls == []


@pytest.mark.parametrize("value,steps,n,code", [("up", 3, 3, 144), ("down", 8, 8, 145), ("up", None, 1, 144),
                                                ("down", None, 1, 145), ("up", 1, 1, 144)])
def test_brightness_argv(run, value, steps, n, code):
    hm.mac_control({"action": "brightness", "value": value, "steps": steps})
    assert run.calls == [["osascript", "-e",
                          f'tell application "System Events"\nrepeat {n} times\nkey code {code}\n'
                          "end repeat\nend tell"]]


@pytest.mark.parametrize("value,steps", [("up", 0), ("up", 9), ("down", 100), ("up", -1), ("up", "x"),
                                         ("up", True), ("sideways", 2), ("", None), ("3", None),
                                         ("up 2", None)])
def test_brightness_rejects(run, value, steps):
    with pytest.raises(HandsError):
        hm.mac_control({"action": "brightness", "value": value, "steps": steps})
    assert run.calls == []


def test_sleep_display_argv(run):
    hm.mac_control({"action": "sleep_display"})
    assert run.calls == [["pmset", "displaysleepnow"]]


@pytest.mark.parametrize("value", ["on", "off"])
def test_wifi_argv(run, value):
    hm.mac_control({"action": "wifi", "value": value})
    assert run.calls == [["networksetup", "-setairportpower", "en0", value]]


@pytest.mark.parametrize("value", ["toggle", "", "reset"])
def test_wifi_rejects_bad_value(run, value):
    with pytest.raises(HandsError):
        hm.mac_control({"action": "wifi", "value": value})
    assert run.calls == []


def test_screenshot_saves_to_desktop(run, tmp_path):
    hm.mac_control({"action": "screenshot"})
    assert run.calls == [["screencapture", "-x",
                          f"{tmp_path / 'home'}/Desktop/kai-screenshot-20261118-100000.png"]]


@pytest.mark.parametrize("action", ["empty_trash", "shutdown", "restart", "delete", "logout", "sleep",
                                    "lock", "rm", "quit", "format", "VOLUME ", "", "volume; rm -rf ~",
                                    "run", "shell", "open"])
def test_unknown_action_rejected_before_any_command(run, action):
    with pytest.raises(HandsError):
        hm.mac_control({"action": action, "value": "10"})
    assert run.calls == []


def test_command_failure_raises(run):
    run.on("osascript", rc=1, err="not allowed")
    with pytest.raises(HandsError):
        hm.mac_control({"action": "mute"})


# ---- timer ----
@pytest.mark.parametrize("n", [1, 10, 600])
def test_timer_argv(run, n):
    out = hm.timer({"minutes": n, "label": "tea"})
    assert run.calls == [["terminal-notifier", "-title", "Kai", "-message", "tea", "-in", f"{n}m"]]
    assert str(n) in out


def test_timer_default_label(run):
    hm.timer({"minutes": 5})
    assert run.calls == [["terminal-notifier", "-title", "Kai", "-message", "Timer done", "-in", "5m"]]


@pytest.mark.parametrize("n", [0, -5, 601, 10000, True])
def test_timer_rejects_out_of_range(run, n):
    with pytest.raises(HandsError):
        hm.timer({"minutes": n})
    assert run.calls == []


# ---- reminder ----
def test_reminder_within_a_day_schedules_notification(run, tmp_path):
    hm.reminder({"text": "call mum", "when": "2026-11-18T10:30:00"})
    assert run.calls == [["terminal-notifier", "-title", "Kai", "-message", "call mum", "-in", "30m"]]
    assert not personal(tmp_path).exists()


def test_reminder_rounds_up_to_whole_minutes(run):
    hm.reminder({"text": "x", "when": "2026-11-18T10:00:30"})
    assert run.calls[0][-1] == "1m"
    run.calls.clear()
    hm.reminder({"text": "x", "when": "2026-11-18T10:01:01"})
    assert run.calls[0][-1] == "2m"


def test_reminder_exactly_24h_is_a_notification(run, tmp_path):
    hm.reminder({"text": "edge", "when": "2026-11-19T10:00:00"})
    assert run.calls == [["terminal-notifier", "-title", "Kai", "-message", "edge", "-in", "1440m"]]
    assert not personal(tmp_path).exists()


def test_reminder_later_appends_one_task_line(run, tmp_path):
    store = BrainStore(tmp_path / "brain")
    store.ensure_files()
    before = personal(tmp_path).read_text()
    out = hm.reminder({"text": "renew passport", "when": "2026-11-25T09:00:00"})
    assert run.calls == []
    after = personal(tmp_path).read_text()
    assert after == before + to_line(Task(text="renew passport", due=date(2026, 11, 25))) + "\n"
    assert after.splitlines()[-1] == "- [ ] renew passport !2026-11-25"
    assert "2026-11-25" in out
    for cat in ("work", "freelance"):
        assert (tmp_path / "brain" / "tasks" / f"{cat}.md").read_text() == "# " + cat.capitalize() + " tasks\n\n"


def test_reminder_just_past_24h_is_a_task(run, tmp_path):
    hm.reminder({"text": "edge", "when": "2026-11-19T10:00:01"})
    assert run.calls == []
    assert personal(tmp_path).read_text().splitlines()[-1] == "- [ ] edge !2026-11-19"


def test_reminder_keeps_existing_lines_and_creates_missing_file(run, tmp_path):
    p = personal(tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text("# Personal tasks\n\n- [ ] old one !2026-12-01\n- [x] done one\nfree note without newline")
    hm.reminder({"text": "new", "when": "2026-12-05T08:00:00"})
    lines = p.read_text().splitlines()
    assert lines[:5] == ["# Personal tasks", "", "- [ ] old one !2026-12-01", "- [x] done one",
                         "free note without newline"]
    assert lines[5:] == ["- [ ] new !2026-12-05"]


def test_reminder_creates_missing_task_file(run, tmp_path):
    hm.reminder({"text": "fresh", "when": "2026-12-05T08:00:00"})
    assert personal(tmp_path).read_text() == "# Personal tasks\n\n- [ ] fresh !2026-12-05\n"


@pytest.mark.parametrize("when", ["2026-11-18T10:00:00", "2026-11-18T09:59:00", "2025-01-01T00:00:00",
                                  "tomorrow", "", "2026-13-45T00:00:00", "next week"])
def test_reminder_rejects_past_equal_or_bad_time(run, tmp_path, when):
    with pytest.raises(HandsError):
        hm.reminder({"text": "x", "when": when})
    assert run.calls == []
    assert not personal(tmp_path).exists()


@pytest.mark.parametrize("text", ["", "   ", "two\nlines", "tab\there"])
def test_reminder_rejects_bad_text(run, tmp_path, text):
    for when in ("2026-11-18T11:00:00", "2026-12-18T11:00:00"):
        with pytest.raises(HandsError):
            hm.reminder({"text": text, "when": when})
    assert run.calls == []
    assert not personal(tmp_path).exists()


# ---- run_shortcut ----
def test_run_shortcut_runs_listed_name(run):
    run.on("shortcuts", "list", out="Morning Routine\nFocus Mode\nSend Location\n")
    out = hm.run_shortcut({"name": "Focus Mode"})
    assert run.calls == [["shortcuts", "list"], ["shortcuts", "run", "Focus Mode"]]
    assert "Focus Mode" in out


def test_run_shortcut_matches_case_insensitively_and_uses_listed_spelling(run):
    run.on("shortcuts", "list", out="Morning Routine\nFocus Mode\n")
    hm.run_shortcut({"name": "  focus mode "})
    assert run.calls[-1] == ["shortcuts", "run", "Focus Mode"]


def test_run_shortcut_unknown_name_runs_nothing(run):
    run.on("shortcuts", "list", out="Morning Routine\nFocus Mode\n")
    with pytest.raises(HandsError, match="Wipe Disk"):
        hm.run_shortcut({"name": "Wipe Disk"})
    assert run.calls == [["shortcuts", "list"]]


@pytest.mark.parametrize("name", ["Focus", "Focus Mode; rm -rf ~", "Focus Mode\n", "", "Mode"])
def test_run_shortcut_no_partial_or_injected_names(run, name):
    run.on("shortcuts", "list", out="Morning Routine\nFocus Mode\n")
    if name == "Focus Mode\n":  # trailing whitespace is stripped, so this one is a valid match
        hm.run_shortcut({"name": name})
        assert run.calls[-1] == ["shortcuts", "run", "Focus Mode"]
        return
    with pytest.raises(HandsError):
        hm.run_shortcut({"name": name})
    assert all(c[:2] != ["shortcuts", "run"] for c in run.calls)


def test_run_shortcut_empty_list_runs_nothing(run):
    run.on("shortcuts", "list", out="")
    with pytest.raises(HandsError):
        hm.run_shortcut({"name": "Anything"})
    assert run.calls == [["shortcuts", "list"]]


def test_run_shortcut_failure_raises(run):
    run.on("shortcuts", "list", out="A\n")
    run.on("shortcuts", "run", rc=1, err="boom")
    with pytest.raises(HandsError):
        hm.run_shortcut({"name": "A"})


# ---- logs ----
def test_no_log_row_holds_text_or_label(run, tmp_path):
    hm.timer({"minutes": 3, "label": "SECRETLABEL"})
    hm.reminder({"text": "SECRETREMIND", "when": "2026-11-18T10:20:00"})
    hm.reminder({"text": "SECRETTASK", "when": "2026-12-20T10:20:00"})
    log = tmp_path / "hands_log.jsonl"
    if log.exists():
        body = log.read_text()
        assert "SECRET" not in body


# ---- registry ----
def test_registry_has_new_tools_with_schemas():
    want = {
        "mac_control": {"action": (str, True), "value": (str, False), "steps": (int, False)},
        "timer": {"minutes": (int, False), "seconds": (int, False), "label": (str, False)},
        "reminder": {"text": (str, True), "when": (str, False), "deadline": (str, False),
                     "effort": (str, False), "first_step": (str, False)},
        "run_shortcut": {"name": (str, True)},
    }
    for name, schema in want.items():
        assert hands.REGISTRY[name][0] == schema
        assert callable(hands.REGISTRY[name][1])


def test_parse_reply_accepts_new_mac_steps():
    import json
    steps = [{"tool": "mac_control", "args": {"action": "volume", "value": "30"}},
             {"tool": "timer", "args": {"minutes": 10}},
             {"tool": "reminder", "args": {"text": "x", "when": "2026-12-01T09:00:00"}},
             {"tool": "run_shortcut", "args": {"name": "Focus Mode"}}]
    out = hands.parse_reply(json.dumps({"steps": steps, "say": "", "actions_heard": 4}))
    assert [s["tool"] for s in out["steps"]] == ["mac_control", "timer", "reminder", "run_shortcut"]


def test_tool_path_gets_homebrew_when_launchd_path_is_short(monkeypatch):
    from agentic_os import hands_tools
    monkeypatch.setenv("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
    hands_tools.ensure_tool_path()
    assert "/opt/homebrew/bin" in os.environ["PATH"].split(os.pathsep)
