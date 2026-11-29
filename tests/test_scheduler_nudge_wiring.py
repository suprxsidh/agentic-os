"""ManagerScheduler._run_tick must pass phone_link.send_nudge_card into managers.tick."""
import pytest

pytest.importorskip("Foundation")

from agentic_os import managers, phone_link  # noqa: E402
from agentic_os.ui import scheduler  # noqa: E402


def test_run_tick_passes_send_nudge_card(monkeypatch):
    seen = {}

    def fake_tick(*args, **kwargs):
        seen["args"], seen["kwargs"] = args, kwargs
        return []

    monkeypatch.setattr(managers, "tick", fake_tick)
    monkeypatch.setattr(scheduler, "_release_tick", lambda *a, **k: None)
    monkeypatch.setattr(scheduler, "_evening_tick", lambda *a, **k: None)
    monkeypatch.setattr(scheduler, "_inbox_tick", lambda *a, **k: None)

    sched = scheduler.ManagerScheduler.alloc().init()
    sched._busy = True
    sched._run_tick()

    assert seen["kwargs"].get("nudge_send_card") is phone_link.send_nudge_card
    assert sched._busy is False


def test_phone_link_has_tap_route_and_resend():
    # the drain re-sends open reminder cards; a signed tap on one is routed to run_nudge_tap
    assert callable(phone_link.resend_nudge_cards)
    assert callable(phone_link.run_nudge_tap)
    assert callable(phone_link.has_nudge_card)
