"""Kai stage 1, Part 3 (security for phone sessions). Written from the spec only.

All wezterm and process calls are stubbed by the `fake` fixture in conftest.py.
"""
import json
import pathlib

import pytest

from agentic_os import claude_sessions as cs
from agentic_os import phone_link
from .conftest import CLAUDE_PROMPT, IDLE_CLAUDE, SHELL

SECRET = "sk-ant-api03-" + "A1b2C3d4E5f6G7h8I9j0" * 2
ZW = "​"


# 1. work filter ---------------------------------------------------------------------------
REFUSED = [
    "rm -rf build", "rm -fr build", "rm -Rf build", "rm -r -f build", "rm -f -r build",
    "rm --recursive --force build", "rm -rfv build", "sudo rm -rf /",
    "ｒｍ -ｒｆ build",            # fullwidth letters
    "r" + ZW + "m -rf build", "rm -r" + ZW + "f build",   # zero-width inside the word
    "find . -delete", "find /tmp -name x -delete", "find . -exec rm {} ;",
    "git push --force", "git push -f", "git push origin +main", "git push --force-with-lease origin main",
    "scp f host:path", "scp f user@host:/x", "rsync -a d user@host:/x",
    "ls && rm -rf x",
]
ALLOWED = ["rm -r x", "rm -f x", "git push origin main", "scp a b", "rsync a b", "rsync -a d1 d2", "git status"]


@pytest.mark.parametrize("text", REFUSED)
def test_work_filter_refuses(text):
    assert cs.work_filter(text), text


@pytest.mark.parametrize("text", ALLOWED)
def test_work_filter_allows(text):
    assert cs.work_filter(text) is None, text


def test_work_say_refused_sends_no_keys(fake):
    fake.panes[3]["screen"] = IDLE_CLAUDE
    with pytest.raises(cs.SessionError):
        cs.say(3, "rm -fr build")
    assert fake.sent() == []


# 2. tap binding ---------------------------------------------------------------------------
def tap(**kw):
    return cs.handle_phone_message({"type": "say", "pane": 1, "key": "1", "tap": True, **kw})


def test_tap_stale_hash_refused_no_keys(fake):
    r = tap(screen_hash=cs.screen_hash("some older screen"))
    assert r["ok"] is False and fake.sent() == []


def test_tap_no_hash_refused_no_keys(fake):
    r = tap()
    assert r["ok"] is False and fake.sent() == []


def test_tap_empty_hash_refused_no_keys(fake):
    r = tap(screen_hash="")
    assert r["ok"] is False and fake.sent() == []


def test_mismatch_reply_carries_new_screen_and_hash(fake):
    r = tap(screen_hash="000000000000")
    assert r["ok"] is False
    assert r["screen_hash"] == cs.screen_hash(CLAUDE_PROMPT)
    assert any("Do you want to proceed" in ln for ln in r["lines"])
    assert r["pane_id"] == 1


def test_matching_hash_sends_keys(fake):
    r = tap(screen_hash=cs.screen_hash(CLAUDE_PROMPT))
    assert r["ok"] is True and fake.sent()


def test_screen_changes_between_check_and_send_sends_nothing(fake):
    """The first read matches, every later read shows another screen. Spec: act only if it still matches."""
    first = CLAUDE_PROMPT
    other = "Do you want to delete everything?\n ❯ 1. Yes\n   2. No\n\nEsc to cancel"
    reads = {"n": 0}
    orig = fake.wezterm

    def flaky(*args, input_text=None):
        if args[0] == "get-text":
            reads["n"] += 1
            fake.panes[1]["screen"] = first if reads["n"] == 1 else other
        return orig(*args, input_text=input_text)

    cs._wezterm = flaky
    try:
        r = tap(screen_hash=cs.screen_hash(first))
    finally:
        cs._wezterm = orig
    assert fake.sent() == [], "tap sent keys although the screen changed after the check"
    assert r["ok"] is False


def test_tail_reply_carries_screen_hash(fake):
    r = cs.handle_phone_message({"type": "tail", "pane": 1, "n": 20})
    assert r["ok"] and r["screen_hash"] == cs.screen_hash(CLAUDE_PROMPT)


def test_tail_hash_then_tap_roundtrip(fake):
    h = cs.handle_phone_message({"type": "tail", "pane": 1})["screen_hash"]
    assert tap(screen_hash=h)["ok"] is True


# 3. hash algorithm (Kotlin only echoes the hash; see report) -------------------------------
def test_hash_ignores_trailing_spaces_and_crlf():
    a = "hello\nworld\n"
    assert cs.screen_hash(a) == cs.screen_hash("hello   \r\nworld  \r\n")
    assert cs.screen_hash(a) == cs.screen_hash("hello\nworld\n\n\n")


def test_hash_changes_with_content_and_is_hex_stable():
    h = cs.screen_hash(CLAUDE_PROMPT)
    assert h == cs.screen_hash(CLAUDE_PROMPT) and len(h) >= 8
    int(h, 16)
    assert h != cs.screen_hash(CLAUDE_PROMPT.replace("Yes", "Yep"))


def test_hash_unicode_stable():
    assert cs.screen_hash("❯ 1. Ja é 日本") == cs.screen_hash("❯ 1. Ja é 日本  ")


def test_kotlin_only_echoes_hash():
    root = pathlib.Path(__file__).resolve().parents[2] / "phone/android/app/src/main/kotlin/kai/phone"
    src = "\n".join(p.read_text() for p in root.glob("*.kt"))
    assert 'fun screenHashOf(m: JsonObject): String = m.str("screen_hash")' in src
    assert "SHA-256" not in src and "sha256" not in src.lower()


# 4. logs ----------------------------------------------------------------------------------
ONE_MB = 1024 * 1024


def test_phone_log_rotates_at_1mb_keeps_one_backup(fake, monkeypatch):
    log = fake.log
    log.write_bytes(b"x" * ONE_MB)
    phone_link.log_event("t", n=1)
    bak = log.with_name(log.name + ".1")
    assert bak.exists() and bak.stat().st_size >= ONE_MB
    assert log.stat().st_size < 1000
    # second rotation replaces the old backup
    log.write_bytes(b"y" * ONE_MB)
    phone_link.log_event("t", n=2)
    assert bak.read_bytes()[:1] == b"y"
    assert not log.with_name(log.name + ".2").exists()


def test_phone_log_small_file_not_rotated(fake):
    fake.log.write_text('{"a":1}\n')
    phone_link.log_event("t")
    assert not fake.log.with_name(fake.log.name + ".1").exists()


def test_events_log_rotates(tmp_path):
    import subprocess, sys
    state = tmp_path / "state"
    state.mkdir()
    ev = state / "claude_events.jsonl"
    ev.write_bytes(b"x" * ONE_MB)
    script = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "claude_hook_emit.py"
    payload = json.dumps({"hook_event_name": "Stop", "session_id": "abc", "cwd": "/tmp/x"})
    subprocess.run([sys.executable, str(script)], input=payload, text=True, timeout=20,
                   env={"AGENTIC_STATE": str(state), "PATH": "/usr/bin:/bin"}, check=False)
    bak = state / "claude_events.jsonl.1"
    assert bak.exists() and bak.stat().st_size >= ONE_MB
    assert ev.stat().st_size < 5000


def test_secret_screen_line_logged_redacted(fake):
    fake.panes[1]["screen"] = f"token: {SECRET}\n" + CLAUDE_PROMPT
    with pytest.raises(cs.SessionError):
        cs.say(1, "hello")   # refused: an approval menu is open, so the screen is logged
    raw = fake.log.read_text()
    assert SECRET not in raw and "[redacted]" in raw


def test_secret_in_sent_text_logged_redacted(fake):
    with pytest.raises(cs.SessionError):
        cs.say(3, f"use {SECRET}")   # work pane refuses
    raw = fake.log.read_text()
    assert SECRET not in raw and "[redacted]" in raw


def test_tail_logs_line_count_not_text(fake):
    fake.panes[1]["screen"] = "line one secret-ish\nline two\n❯ 1. Yes\nEsc to cancel"
    cs.tail(1, 10)
    row = [json.loads(x) for x in fake.log.read_text().splitlines() if '"claude_tail"' in x][-1]
    assert isinstance(row["lines"], int) and row["lines"] == 4
    assert "line one" not in fake.log.read_text()


def test_phone_tail_message_logs_no_text(fake):
    cs.handle_phone_message({"type": "tail", "pane": 1})
    assert "Do you want to proceed" not in fake.log.read_text().split("claude_tail")[-1]


# 5. unknown folder is work ----------------------------------------------------------------
@pytest.mark.parametrize("cwd", ["", None])
def test_empty_cwd_is_work(cwd):
    assert cs.is_work_cwd(cwd or "") is True


def test_unknown_pane_folder_gets_work_filter(fake):
    fake.panes[1]["cwd"] = ""
    fake.panes[1]["screen"] = IDLE_CLAUDE
    with pytest.raises(cs.SessionError):
        cs.say(1, "rm -rf x")
    assert fake.sent() == []


def test_known_personal_folder_not_work():
    assert cs.is_work_cwd("/Users/x/coding-projects/app") is False


def test_hash_ignores_ticking_status_line_but_not_the_question():
    """Live 2026-11-22: a ticking timer and progress bar refused every tap."""
    a = "Delete it?\n ❯ 1. Yes\n   2. No\n  Opus 5.5 [█░░] 12% 124k est ░░ 5/150m\n ✻ Working (12s)"
    b = "Delete it?\n ❯ 1. Yes\n   2. No\n  Opus 5.5 [██░] 13% 125k est █░ 6/150m\n ✽ Working (13s)"
    c = a.replace("Delete it?", "Push it?")
    assert cs.screen_hash(a) == cs.screen_hash(b)
    assert cs.screen_hash(a) != cs.screen_hash(c)


def test_tap_without_hash_sends_screen_and_hash_so_next_tap_works(fake):
    """Live 2026-11-22: the first tap on a new session came before the first screen read."""
    r = tap()
    assert r["ok"] is False and fake.sent() == []
    assert r["screen_hash"] == cs.screen_hash(CLAUDE_PROMPT) and r["lines"]
    assert tap(screen_hash=r["screen_hash"])["ok"] is True
