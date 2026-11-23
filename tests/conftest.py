from datetime import date, datetime

import pytest

from agentic_os.board import BoardModel, TimelineEntry, WeekDay
from agentic_os.task_model import Task


@pytest.fixture(autouse=True)
def _isolated_state_dir(tmp_path, monkeypatch):
    """hands.run takes a lock and a seen-ids file in the state dir: no test may use the real one."""
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "agentic-state"))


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
