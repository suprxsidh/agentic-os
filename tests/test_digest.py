from datetime import date, datetime, time

import pytest

from agentic_os import digest
from agentic_os.brain import BrainStore
from agentic_os.calendar_types import CalendarEvent
from agentic_os.digest import build_digest_text, load_last_fired, save_last_fired, should_fire
from agentic_os.task_model import Task


def test_load_last_fired_missing_file_returns_none(tmp_path):
    assert load_last_fired(tmp_path) is None


def test_save_then_load_round_trips(tmp_path):
    save_last_fired(tmp_path, date(2026, 7, 4))
    assert load_last_fired(tmp_path) == date(2026, 7, 4)


def test_load_last_fired_corrupt_file_returns_none(tmp_path):
    (tmp_path / "digest_state.json").write_text("not json")
    assert load_last_fired(tmp_path) is None


def test_load_last_fired_non_dict_json_returns_none(tmp_path):
    (tmp_path / "digest_state.json").write_text('"not a dict"')
    assert load_last_fired(tmp_path) is None


def test_should_fire_false_before_digest_time():
    now = datetime(2026, 7, 4, 7, 59)
    assert should_fire(now, time(8, 0), last_fired=None) is False


def test_should_fire_true_at_digest_time_when_not_yet_fired_today():
    now = datetime(2026, 7, 4, 8, 0)
    assert should_fire(now, time(8, 0), last_fired=None) is True


def test_should_fire_false_if_already_fired_today():
    now = datetime(2026, 7, 4, 9, 0)
    assert should_fire(now, time(8, 0), last_fired=date(2026, 7, 4)) is False


def test_should_fire_true_next_day_even_if_fired_before():
    now = datetime(2026, 7, 5, 8, 30)
    assert should_fire(now, time(8, 0), last_fired=date(2026, 7, 4)) is True


def test_should_fire_catches_up_after_overslept_wake():
    # Mac was asleep through 8am and only ticks again at 9am — must still fire once.
    now = datetime(2026, 7, 4, 9, 0)
    assert should_fire(now, time(8, 0), last_fired=date(2026, 7, 3)) is True


TODAY = date(2026, 7, 4)


def test_build_digest_text_summarizes_counts(tmp_path):
    store = BrainStore(tmp_path)
    store.add(Task(text="renew license", due=date(2026, 7, 1)), "personal")
    store.add(Task(text="standup notes", due=TODAY), "work")
    text = build_digest_text(store, tmp_path, events=[], today=TODAY)
    assert text.startswith("1 overdue, 1 due today, 0 events")


def test_build_digest_text_includes_task_highlights(tmp_path):
    store = BrainStore(tmp_path)
    store.add(Task(text="renew license", due=date(2026, 7, 1)), "personal")
    text = build_digest_text(store, tmp_path, events=[], today=TODAY)
    assert "renew license" in text


def test_build_digest_text_includes_event_highlights(tmp_path):
    store = BrainStore(tmp_path)
    event = CalendarEvent(
        title="Dentist",
        start=datetime(2026, 7, 4, 14, 0),
        end=datetime(2026, 7, 4, 15, 0),
        calendar_name="Personal",
    )
    text = build_digest_text(store, tmp_path, events=[event], today=TODAY)
    assert "14:00 Dentist" in text


def test_build_digest_text_no_highlights_is_just_summary(tmp_path):
    store = BrainStore(tmp_path)
    text = build_digest_text(store, tmp_path, events=[], today=TODAY)
    assert text == "0 overdue, 0 due today, 0 events"


def _reset_state(monkeypatch):
    monkeypatch.setattr(digest, "_warned_missing", False)
    monkeypatch.setattr(digest, "_warned_unauthorized", False)
    monkeypatch.setattr(digest, "_authorized_cache", {})


def _no_binary(monkeypatch):
    monkeypatch.setattr(digest.shutil, "which", lambda name: None)
    monkeypatch.setattr(digest.os.path, "exists", lambda path: False)
    _reset_state(monkeypatch)


def _fake_binary(monkeypatch):
    monkeypatch.setattr(digest.shutil, "which", lambda name: "/bin/terminal-notifier")
    _reset_state(monkeypatch)


def test_notification_command_project_title(monkeypatch):
    _fake_binary(monkeypatch)
    argv = digest.notification_command("Kai: boardom", "hi")
    assert argv == [
        "/bin/terminal-notifier", "-title", "Kai: boardom", "-message", "hi",
        "-group", "kai-boardom", "-open", "kairoom://boardom",
    ]


def test_notification_command_plain_title_opens_room(monkeypatch):
    _fake_binary(monkeypatch)
    argv = digest.notification_command("Kai", "hi")
    assert argv[-2:] == ["-open", "kairoom://room"]


def test_notification_command_percent_encodes_project(monkeypatch):
    _fake_binary(monkeypatch)
    argv = digest.notification_command("Kai: my proj/x", "hi")
    assert argv[-1] == "kairoom://my%20proj%2Fx"


def test_notification_command_none_when_missing(monkeypatch):
    _no_binary(monkeypatch)
    assert digest.notification_command("Kai", "hi") is None


def _diagnose(monkeypatch, value="authorized", run_calls=None, timeout=False):
    def fake_run(argv, **kwargs):
        if run_calls is not None:
            run_calls.append((argv, kwargs))
        if argv[-1] == "-diagnose":
            if timeout:
                raise digest.subprocess.TimeoutExpired(argv, 5)
            out = f"terminal-notifier 3.1.0\n  authorization       {value}\n  alert style  x\n"
            return digest.subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")
        return digest.subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(digest.subprocess, "run", fake_run)


def test_notification_command_group_for_project_and_room(monkeypatch):
    _fake_binary(monkeypatch)
    argv = digest.notification_command("Kai: boardom", "hi")
    assert argv[argv.index("-group") + 1] == "kai-boardom"
    argv = digest.notification_command("Kai", "hi")
    assert argv[argv.index("-group") + 1] == "kai-room"


def test_send_notification_popen_does_not_wait(monkeypatch):
    _fake_binary(monkeypatch)
    _diagnose(monkeypatch, "authorized")
    popens = []
    monkeypatch.setattr(
        digest.subprocess, "Popen", lambda *a, **k: popens.append((a, k)) or object()
    )
    digest.send_notification("Kai: boardom", "hi")
    assert len(popens) == 1
    (argv,), kw = popens[0]
    assert argv == digest.notification_command("Kai: boardom", "hi")
    assert kw == {
        "stdin": digest.subprocess.DEVNULL,
        "stdout": digest.subprocess.DEVNULL,
        "stderr": digest.subprocess.DEVNULL,
        "start_new_session": True,
    }


def test_send_notification_popen_oserror_falls_back_to_osascript(monkeypatch, capsys):
    _fake_binary(monkeypatch)
    runs = []
    _diagnose(monkeypatch, "authorized", runs)

    def boom(*a, **k):
        raise OSError("nope")

    monkeypatch.setattr(digest.subprocess, "Popen", boom)
    digest.send_notification("Kai", "hi")
    assert runs[-1][0][0] == "osascript"
    assert "warning" in capsys.readouterr().out.lower()


def test_send_notification_denied_uses_osascript_warns_once(monkeypatch, capsys):
    _fake_binary(monkeypatch)
    runs = []
    _diagnose(monkeypatch, "denied", runs)
    monkeypatch.setattr(
        digest.subprocess, "Popen", lambda *a, **k: pytest.fail("Popen must not run")
    )
    digest.send_notification("Kai", "one")
    digest.send_notification("Kai", "two")
    assert [r[0][0] for r in runs if r[0][-1] != "-diagnose"] == ["osascript", "osascript"]
    out = capsys.readouterr().out
    assert out.count("not allowed for terminal-notifier") == 1
    assert "System Settings > Notifications > terminal-notifier" in out


def test_send_notification_provisional_counts_as_authorized(monkeypatch):
    _fake_binary(monkeypatch)
    _diagnose(monkeypatch, "Provisional")
    popens = []
    monkeypatch.setattr(digest.subprocess, "Popen", lambda *a, **k: popens.append(a))
    digest.send_notification("Kai", "hi")
    assert len(popens) == 1


def test_send_notification_diagnose_timeout_uses_osascript(monkeypatch):
    _fake_binary(monkeypatch)
    runs = []
    _diagnose(monkeypatch, timeout=True, run_calls=runs)
    monkeypatch.setattr(
        digest.subprocess, "Popen", lambda *a, **k: pytest.fail("Popen must not run")
    )
    digest.send_notification("Kai", "hi")
    assert runs[-1][0][0] == "osascript"


def test_diagnose_call_shape_and_cached(monkeypatch):
    _fake_binary(monkeypatch)
    runs = []
    _diagnose(monkeypatch, "authorized", runs)
    monkeypatch.setattr(digest.subprocess, "Popen", lambda *a, **k: object())
    digest.send_notification("Kai", "one")
    digest.send_notification("Kai", "two")
    diag = [r for r in runs if r[0][-1] == "-diagnose"]
    assert len(diag) == 1
    assert diag[0][0] == ["/bin/terminal-notifier", "-diagnose"]
    assert diag[0][1] == {
        "capture_output": True,
        "text": True,
        "timeout": 5,
        "stdin": digest.subprocess.DEVNULL,
    }


def test_send_notification_missing_binary_falls_back_and_warns_once(monkeypatch, capsys):
    _no_binary(monkeypatch)
    calls = []
    monkeypatch.setattr(digest.subprocess, "run", lambda *a, **k: calls.append(a))
    digest.send_notification("Kai", "one")
    digest.send_notification("Kai", "two")
    assert [c[0][0] for c in calls] == ["osascript", "osascript"]
    assert capsys.readouterr().out.count("terminal-notifier not found") == 1


def test_send_notification_calls_osascript_with_escaped_strings(monkeypatch):
    _no_binary(monkeypatch)
    calls = []
    monkeypatch.setattr(
        digest.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs))
    )
    digest.send_notification('Title "quoted"', "plain body")
    assert len(calls) == 1
    (command,), kwargs = calls[0]
    assert command == [
        "osascript",
        "-e",
        'display notification "plain body" with title "Title \\"quoted\\""',
    ]
    assert kwargs == {"check": True, "capture_output": True}


def test_send_notification_escapes_backslashes(monkeypatch):
    _no_binary(monkeypatch)
    calls = []
    monkeypatch.setattr(
        digest.subprocess, "run", lambda *args, **kwargs: calls.append((args, kwargs))
    )
    digest.send_notification("back\\slash", "plain body")
    assert len(calls) == 1
    (command,), kwargs = calls[0]
    assert command == [
        "osascript",
        "-e",
        'display notification "plain body" with title "back\\\\slash"',
    ]
    assert kwargs == {"check": True, "capture_output": True}
