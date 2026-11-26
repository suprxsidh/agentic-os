"""Mac client of the extension: token files, localhost calls, plain reasons."""
import os

import pytest

from agentic_os import antigravity_link as ag


def test_terminals_listed_with_token(ext):
    ext.terminals = [{"name": "zsh", "pid": 400}, {"name": "node", "pid": 401}]
    got = ag.terminals()
    assert [(t["pid"], t["name"]) for t in got] == [(400, "zsh"), (401, "node")]
    assert got[0]["ep"] == "4242"


def test_no_token_file_is_off(ext):
    ext.file.unlink()
    with pytest.raises(ag.AntigravityError, match="off or its token is stale"):
        ag.terminals()


def test_open_token_file_is_skipped(ext):
    ext.write_file(mode=0o644)
    with pytest.raises(ag.AntigravityError, match="off or its token is stale"):
        ag.terminals()


def test_stale_token_is_refused_with_plain_reason(ext):
    ext.write_file(token="a" * 64)
    with pytest.raises(ag.AntigravityError, match="off or its token is stale"):
        ag.terminals()


def test_dead_port_is_off(ext):
    ext.write_file(port=9)
    with pytest.raises(ag.AntigravityError, match="off or its token is stale"):
        ag.terminals()


def test_garbage_file_is_skipped(ext):
    ext.file.write_text("not json")
    os.chmod(ext.file, 0o600)
    with pytest.raises(ag.AntigravityError):
        ag.terminals()


def test_one_dead_window_does_not_hide_a_live_one(ext):
    dead = ext.dir / "1111.json"
    dead.write_text('{"port": 9, "token": "%s"}' % ("b" * 64))
    os.chmod(dead, 0o600)
    assert [t["pid"] for t in ag.terminals()] == [400]


def test_send_and_key_bodies(ext):
    ag.send("4242", 400, "hello", True)
    ag.key("4242", 400, "esc")
    assert ext.sent() == [("/send", {"pid": 400, "text": "hello", "newline": True}),
                          ("/key", {"pid": 400, "key": "esc"})]


def test_server_refusal_becomes_error(ext):
    ext.fail = 400
    with pytest.raises(ag.AntigravityError, match="refused"):
        ag.send("4242", 400, "x", False)


def test_only_localhost_is_called(ext):
    ext.file.write_text('{"host": "10.0.0.5", "port": %d, "token": "%s"}' % (ext.port, ext.token))
    os.chmod(ext.file, 0o600)
    assert ag.terminals()      # the host field is ignored: the call still goes to 127.0.0.1
