"""Listen-only voice test mode: hear and log, run nothing."""
import json
from pathlib import Path

import pytest

from agentic_os import hands, private_io
from agentic_os.config import brain_root


def _flag():
    return Path(brain_root()) / "kai" / "listen_only"


def _log():
    return Path(brain_root()) / "kai" / "listen_only_log.jsonl"


def _rows():
    return [json.loads(x) for x in _log().read_text().splitlines()] if _log().exists() else []


@pytest.fixture
def boom(monkeypatch):
    """Any model call or tool run fails the test."""
    def bad(*a, **k):
        raise AssertionError("touched model or tools in listen-only mode")
    monkeypatch.setattr(hands, "model_call", bad)
    monkeypatch.setattr(hands, "decide", bad)
    monkeypatch.setattr(hands, "_run", bad)
    monkeypatch.setattr(hands, "_run_once", bad)
    monkeypatch.setattr(hands, "TOOLS", type("T", (), {"__getitem__": bad, "get": bad, "__contains__": bad})(), raising=False)


def _on():
    _flag().parent.mkdir(parents=True, exist_ok=True)
    _flag().write_text("")


def test_on_records_and_replies(boom, capsys, monkeypatch):
    monkeypatch.setenv("HANDS_SOURCE", "phone")
    _on()
    rc = hands.run("close all the tabs", utterance_id="phone-7", alts=["close the tabs"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "Heard: close all the tabs" in out
    assert "PHONE_SAY: Heard: close all the tabs" in out
    row = _rows()[0]
    assert row["heard"] == "close all the tabs" and row["utterance_id"] == "phone-7"
    assert row["alts"] == ["close the tabs"] and row["chars"] == 18 and row["ts"]


def test_on_does_not_enter_learning_log(boom, capsys):
    _on()
    hands.run("hello there")
    assert not (Path(brain_root()) / "kai" / "hands_log.jsonl").exists()


def test_off_old_behaviour(monkeypatch, capsys):
    called = []
    monkeypatch.setattr(hands, "_run_once", lambda t, u: called.append(t) or 0)
    assert hands.run("hi") == 0
    assert called == ["hi"] and not _log().exists()


def test_env_zero_beats_file(monkeypatch):
    called = []
    monkeypatch.setattr(hands, "_run_once", lambda t, u: called.append(t) or 0)
    _on()
    monkeypatch.setenv("LISTEN_ONLY", "0")
    hands.run("hi")
    assert called == ["hi"] and not _log().exists()


def test_env_one_turns_on(boom, capsys, monkeypatch):
    monkeypatch.setenv("LISTEN_ONLY", "1")
    assert hands.run("yo") == 0
    assert "Heard: yo" in capsys.readouterr().out


def test_write_failure_still_replies(boom, capsys, monkeypatch):
    _on()
    monkeypatch.setattr(private_io, "append_private", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    assert hands.run("still here") == 0
    assert "Heard: still here" in capsys.readouterr().out


def test_read_every_call(boom, capsys, monkeypatch):
    _on()
    assert hands.listen_only_on()
    _flag().unlink()
    assert not hands.listen_only_on()
