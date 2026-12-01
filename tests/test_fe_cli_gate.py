"""Gate tests for the friction engine CLI: self-test, kill switch, audit, no cloud sending."""
import sys

import pytest

from friction_engine import __main__ as cli
from friction_engine import killswitch, paths
from friction_engine.outbox import Outbox
from friction_engine.sender import SenderDisabled, send_approved


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(tmp_path / "fe"))
    monkeypatch.setenv("FRICTION_ENGINE_NO_TMUTIL", "1")
    return tmp_path


@pytest.mark.skipif(sys.platform != "darwin", reason="sandbox-exec is macOS only")
def test_selftest_passes_and_shows_both_sides(capsys):
    assert cli.main(["selftest"]) == 0
    out = capsys.readouterr().out
    assert "control (no sandbox): OPEN" in out
    assert "engine  (sandboxed):  DENIED" in out
    assert not killswitch.is_killed(paths.flags_dir())


def test_kill_stops_proposals_and_unkill_restores():
    tok = "tok_" + "a" * 12
    payload = {"v": 1, "primitive": "open-loop", "tokens": [tok], "actions": ["SEND"], "counts": {"runs": 3}}
    assert cli.main(["kill", "test"]) == 0
    ob = Outbox(paths.outbox_dir(), set, lambda: killswitch.is_killed(paths.flags_dir()))
    assert ob.propose(payload) is None
    assert cli.main(["unkill"]) == 0
    assert ob.propose(payload) is not None


def test_audit_and_status_run(capsys):
    assert cli.main(["status"]) == 0
    assert "cloud sending: OFF" in capsys.readouterr().out
    assert cli.main(["audit"]) == 0


def test_sender_stays_disabled():
    ob = Outbox(paths.outbox_dir(), set, lambda: False)
    with pytest.raises(SenderDisabled):
        send_approved(ob)


def test_default_detector_table_has_all_nine_primitives():
    from friction_engine.engine import build_default
    from friction_engine.tokens import Tokenizer
    _, detectors = build_default(Tokenizer(b"k" * 32))
    assert len(detectors) == 9, sorted(detectors)
