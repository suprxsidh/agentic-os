from datetime import date, datetime

import pytest

from agentic_os.board import BoardModel, TimelineEntry, WeekDay
from agentic_os.task_model import Task


# ---- real-state isolation (set 2026-11-26) ---------------------------------------------
# A test once marked the REAL phone build card as issued. Two layers stop that:
#  1. every test gets a fresh brain, state dir and the other home paths (fixture below);
#  2. any WRITE under the real ~/brain or ~/.config/agentic-os raises (guard below), no allowlist.
# The end-of-session check compares a few real files that live agentd does not touch in a quiet run:
# builds/cards.json, builds/*.md job files, phone/pair.json, hands_pending.json (a running build or
# a phone tap during the run can trip it; the write guard is the exact check).
import builtins
import io
import os
import pwd
import stat as _stat
from pathlib import Path

_REAL_HOME = Path(pwd.getpwuid(os.getuid()).pw_dir)
REAL_ROOTS = tuple(os.path.realpath(p) for p in (_REAL_HOME / "brain", _REAL_HOME / ".config" / "agentic-os"))


class RealStateWriteError(AssertionError):
    pass


def _under_real(path) -> bool:
    if isinstance(path, int):
        return False
    try:
        rp = os.path.realpath(os.fspath(path))
    except (TypeError, ValueError):
        return False
    return any(rp == r or rp.startswith(r + os.sep) for r in REAL_ROOTS)


def _refuse(path, how):
    raise RealStateWriteError(f"test tried to {how} real state: {path}. Use tmp_path / AGENTIC_BRAIN.")


def _guard_open(orig):
    def guarded(file, mode="r", *a, **k):
        if any(c in str(mode) for c in "wax+") and _under_real(file):
            _refuse(file, "open for writing")
        return orig(file, mode, *a, **k)
    return guarded


def _guard_os_open(orig):
    def guarded(path, flags, *a, **k):
        wr = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
        if flags & wr and _under_real(path):
            _refuse(path, "os.open for writing")
        return orig(path, flags, *a, **k)
    return guarded


def _guard_paths(orig, how, n=1):
    def guarded(*a, **k):
        for target in a[:n]:
            if _under_real(target):
                _refuse(target, how)
        return orig(*a, **k)
    return guarded


@pytest.fixture(scope="session", autouse=True)
def _no_writes_to_real_state():
    mp = pytest.MonkeyPatch()
    mp.setattr(builtins, "open", _guard_open(builtins.open))
    mp.setattr(io, "open", _guard_open(io.open))
    mp.setattr(os, "open", _guard_os_open(os.open))
    for name, n in (("replace", 2), ("rename", 2), ("remove", 1), ("unlink", 1), ("mkdir", 1),
                    ("rmdir", 1), ("utime", 1), ("truncate", 1), ("chmod", 1)):
        mp.setattr(os, name, _guard_paths(getattr(os, name), f"os.{name}", n))
    yield
    mp.undo()


def _watched_files():
    files = [_REAL_HOME / ".config" / "agentic-os" / "phone" / "pair.json",
             _REAL_HOME / "brain" / "kai" / "hands_pending.json",
             _REAL_HOME / "brain" / "kai" / "builds" / "cards.json"]
    builds = _REAL_HOME / "brain" / "kai" / "builds"
    if builds.is_dir():
        files += sorted(builds.glob("*.md"))
    return files


def _snapshot():
    snap = {}
    for f in _watched_files():
        try:
            st = f.stat()
            snap[str(f)] = (st.st_size, st.st_mtime_ns)
        except OSError:
            snap[str(f)] = None
    return snap


_SNAP = {}


def pytest_sessionstart(session):
    if not hasattr(session.config, "workerinput"):
        _SNAP.update(_snapshot())


def pytest_sessionfinish(session, exitstatus):
    if hasattr(session.config, "workerinput") or not _SNAP:
        return
    now = _snapshot()
    changed = [k for k in _SNAP if _SNAP[k] != now.get(k)] + [k for k in now if k not in _SNAP]
    if not changed:
        return
    # Live agentd rewrites pair.json and cards.json every few seconds, so with it up the change proves
    # nothing: the write guard above is the exact check, and it raised nowhere. Without agentd, fail.
    import subprocess
    # pgrep exits 1 for "no match". Any other result (the build sandbox blocks process listing, exit 3 or an
    # OSError) means "cannot tell": warn, never fail. Only a clean "no agentd" is a breach.
    try:
        rc = subprocess.run(["pgrep", "-f", "bin/agentd"], capture_output=True).returncode
    except OSError:
        rc = -1
    # Confined build runs cannot see agentd and cannot write real files; a changed file there came from agentd.
    breach = rc == 1 and not os.environ.get("AGENTIC_BUILD_SANDBOX")
    head = "ISOLATION BREACH" if breach else "ISOLATION WARNING (agentd running or not checkable, not failing)"
    print(f"\n{head}: real files changed while pytest ran:\n  " + "\n  ".join(changed))
    if breach:
        session.exitstatus = 1


@pytest.fixture(autouse=True)
def _isolated_state_dir(tmp_path, monkeypatch, request):
    """hands.run takes a lock and a seen-ids file in the state dir: no test may use the real one.
    Brain, creds, ~/.kai and the Claude event log also move to tmp. Brain-derived paths (build cards,
    jobs, hands pending/aliases/log, ledger, phone log) follow AGENTIC_BRAIN; pair.json follows
    AGENTIC_STATE. A test that must read the real brain carries @pytest.mark.real_brain_readonly."""
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "agentic-state"))
    monkeypatch.setenv("AGENTIC_PHONE_DIR", str(tmp_path / "agentic-state" / "phone"))
    if request.node.get_closest_marker("real_brain_readonly") is None:
        monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "agentic-brain"))
    monkeypatch.setenv("AGENTIC_CREDS_DIR", str(tmp_path / "agentic-creds"))
    monkeypatch.setenv("KAI_HOME", str(tmp_path / "kai-home"))
    monkeypatch.setenv("KAI_MORNING_FOLDER", str(tmp_path / "morning-folder"))
    from agentic_os import claude_transcripts
    monkeypatch.setattr(claude_transcripts, "EVENTS_PATH", tmp_path / "claude_events.jsonl")
    monkeypatch.setattr(claude_transcripts, "PROJECTS_DIR", tmp_path / "claude-projects")


@pytest.fixture(autouse=True)
def _clean_process_env():
    """Some code sets or loads process env (hands.run sets CLAUDE_CLI_TIMEOUT_S, .env loading sets
    NTFY_TOPIC). Each test starts without them and leaves without them, so order does not matter and
    no test can send a real phone alert."""
    names = ("CLAUDE_CLI_TIMEOUT_S", "NTFY_TOPIC")
    saved = {n: os.environ.pop(n, None) for n in names}
    yield
    for n in names:
        os.environ.pop(n, None)
        if saved[n] is not None:
            os.environ[n] = saved[n]


@pytest.fixture(autouse=True)
def _no_real_proxy_check(monkeypatch, request):
    """run_job checks :5588/:8787 and may start the real proxies. Tests never do."""
    if request.node.get_closest_marker("real_proxy_check"):
        return
    from agentic_os import builds
    monkeypatch.setattr(builds, "ensure_proxies", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _no_real_app_list(monkeypatch):
    """hands.run reads the running apps around each step (lsappinfo). Tests never ask the real Mac."""
    from agentic_os import hands
    monkeypatch.setattr(hands, "RUNNING_APPS", lambda: None)


def _dt(h, m=0):
    return datetime(2026, 7, 6, h, m)


@pytest.fixture
def minimal_model():
    # one task text carries <script> so escaping tests are meaningful
    return BoardModel(
        timeline=[
            TimelineEntry("free", _dt(8), _dt(9), "", ""),
            TimelineEntry("event", _dt(9), _dt(10), "standup", "Work"),
            TimelineEntry("free", _dt(10), _dt(20), "", ""),
        ],
        span_start=_dt(8),
        span_end=_dt(20),
        calendar_error=False,
        overdue=[
            ("work", 1, Task(text="fix <script>alert(1)</script>", due=date(2026, 7, 1)))
        ],
        due_today=[("personal", 2, Task(text="call dentist", due=date(2026, 7, 6)))],
        upcoming=[("work", 3, Task(text="ship panel", due=date(2026, 7, 10)))],
        project_actions=[("agentic-os", "agentic-os", ["board UI"])],
        all_projects=[("agentic-os", "agentic-os", False), ("boardom", "boardom", True)],
        week=[
            WeekDay(date=date(2026, 7, 6), label="Today", event_count=1),
            WeekDay(date=date(2026, 7, 7), label="Tmrw", event_count=0),
        ],
        tomorrow_peek="free all day",
        week_error=False,
    )


@pytest.fixture(autouse=True)
def _always_present(monkeypatch, request):
    """Manager ticks default to the real screen probe. Tests must not depend on it."""
    from agentic_os import presence

    if request.module.__name__.endswith("test_presence"):
        return
    monkeypatch.setattr(presence, "is_present", lambda run=None: True)


@pytest.fixture(autouse=True)
def _room_log_dir(tmp_path_factory, monkeypatch):
    """Keep the chat log of tests out of the real ~/brain."""
    monkeypatch.setenv("KAI_ROOM_LOG_DIR", str(tmp_path_factory.mktemp("roomlog")))


@pytest.fixture(autouse=True)
def _no_real_whatsapp_db(monkeypatch):
    """No test reads WhatsApp's real message list: the check says "unknown" unless a test sets it."""
    from agentic_os import hands_whatsapp

    monkeypatch.setattr(hands_whatsapp, "SENT_CHECK", lambda text, since: None)
    monkeypatch.setattr(hands_whatsapp, "FREQ_READER", lambda: {})
    monkeypatch.setattr(hands_whatsapp, "USE_AX_SEND", False)  # tests that cover the button turn it on


@pytest.fixture(autouse=True)
def _no_real_now_playing(monkeypatch):
    """Tests never ask the real Mac what plays. A test that wants a reading replaces now_playing.READER."""
    from agentic_os import now_playing
    monkeypatch.setattr(now_playing, "READER", lambda: {"sonora": "unknown", "browser": "unknown", "other_audio": False})
    monkeypatch.setenv("NOW_PLAYING", "0")


@pytest.fixture(autouse=True)
def _run_status_dir(tmp_path, monkeypatch):
    """Stage files go to a tmp dir, never the real ~/.claude/run-status."""
    d = tmp_path / "run-status"
    monkeypatch.setenv("KAI_RUN_STATUS_DIR", str(d))
    return d


@pytest.fixture(autouse=True)
def _ardia_off(monkeypatch):
    """Kai's browser hand must never touch the real Ardia in tests. test_hands_ardia.py turns it on with fakes."""
    monkeypatch.setenv("HANDS_ARDIA", "off")
