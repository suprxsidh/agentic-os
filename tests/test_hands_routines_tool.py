"""The routine tool: status and dry run nothing; run needs a confirm. Fakes only, no live routine."""
import pytest

from agentic_os import hands, hands_tools as ht
from agentic_os.hands_store import ArgError, HandsError


@pytest.fixture(autouse=True)
def fakes(tmp_path, monkeypatch):
    monkeypatch.setenv("HANDS_PENDING_FILE", str(tmp_path / "pending.json"))
    calls = {"run": 0}
    monkeypatch.setattr(ht, "_routine_status_text", lambda: "mode: DRY\nat office: True")

    def fake_run():
        calls["run"] += 1
        return "outcome: ran"

    monkeypatch.setattr(ht, "_routine_live_run", fake_run)
    return calls


def test_registered():
    assert "routine" in hands.REGISTRY and "routine" in hands.MAY_LAUNCH


def test_status_returns_text_and_runs_nothing(fakes):
    assert "mode: DRY" in ht.routine({"action": "status"})
    assert fakes["run"] == 0


def test_dry_returns_text_and_runs_nothing(fakes):
    out = ht.routine({"action": "dry"})
    assert "nothing launched" in out and "OpenVPN" in out
    assert fakes["run"] == 0


def test_run_without_confirmation_asks_and_does_not_run(fakes):
    with pytest.raises(HandsError) as e:
        ht.routine({"action": "run"})
    assert str(e.value).endswith("?")
    assert fakes["run"] == 0


def test_run_with_confirmation_runs_once(fakes):
    assert ht.routine({"action": "run", "_confirmed": True}) == "outcome: ran"
    assert fakes["run"] == 1


def test_bad_action_rejected(fakes):
    with pytest.raises(ArgError):
        ht.routine({"action": "nuke"})
    assert fakes["run"] == 0


def test_spoken_yes_runs_the_held_routine(fakes):
    from agentic_os import hands_whatsapp as hw

    with pytest.raises(HandsError):
        ht.routine({"action": "run"})  # asks and saves the pending payload
    assert fakes["run"] == 0
    assert "ran" in hw.confirm({"answer": "yes"})
    assert fakes["run"] == 1


def test_spoken_no_drops_the_held_routine(fakes):
    from agentic_os import hands_whatsapp as hw

    with pytest.raises(HandsError):
        ht.routine({"action": "run"})
    hw.confirm({"answer": "no"})
    assert fakes["run"] == 0
