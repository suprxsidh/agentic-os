import os
import re
import subprocess
from pathlib import Path
from unittest import mock

import nacl.exceptions
import pytest

from friction_engine import keys, paths
from friction_engine.events import ACTIONS, Event, InvalidEvent
from friction_engine.store import Store
from friction_engine.tokens import Tokenizer

KEY = bytes(range(32))
BOX = bytes(range(32, 64))
RAW = ["Alice Example", "alice@example.com", "/Users/someone/secret.txt"]


def test_token_format_and_determinism():
    t = Tokenizer(KEY)
    a = t.tok("person", "Alice Example")
    assert re.match(r"^tok_[0-9a-f]{12}$", a)
    assert a == Tokenizer(KEY).tok("person", "Alice Example")
    assert a != t.tok("file", "Alice Example")
    assert a != Tokenizer(BOX).tok("person", "Alice Example")


def test_tokenizer_callbacks_and_lookup():
    seen = []
    t = Tokenizer(KEY, on_new=lambda *a: seen.append(a))
    x = t.tok("person", "Bob")
    t.tok("person", "Bob")
    assert len(seen) == 1 and seen[0] == (x, "person", "Bob")
    assert t.lookup(x) == "Bob" and t.lookup("tok_000000000000") is None
    assert t.raw_strings() == {"Bob"}
    t2 = Tokenizer(KEY)
    t2.load({x: ("person", "Bob")})
    assert t2.lookup(x) == "Bob"


def test_keys_env_override(monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_TEST_KEY", "ab" * 32)
    with mock.patch("subprocess.run") as run:
        assert keys.load_or_create_key("x") == bytes.fromhex("ab" * 32)
        run.assert_not_called()


def test_keys_keychain_find_and_create(monkeypatch):
    monkeypatch.delenv("FRICTION_ENGINE_TEST_KEY", raising=False)
    ok = subprocess.CompletedProcess([], 0, stdout="cd" * 32 + "\n", stderr="")
    with mock.patch("subprocess.run", return_value=ok) as run:
        assert keys.load_or_create_key("n") == bytes.fromhex("cd" * 32)
        assert run.call_args[0][0] == ["security", "find-generic-password",
                                       "-s", "friction-engine", "-a", "n", "-w"]
    miss = subprocess.CompletedProcess([], 44, stdout="", stderr="")
    added = subprocess.CompletedProcess([], 0, stdout="", stderr="")
    with mock.patch("subprocess.run", side_effect=[miss, added]) as run:
        k = keys.load_or_create_key("n")
        argv = run.call_args_list[1][0][0]
        assert len(k) == 32
        assert argv[:6] == ["security", "add-generic-password", "-s",
                            "friction-engine", "-a", "n"]
        assert argv[-1] == k.hex()


def mk_event(t, tk, **kw):
    return Event(t=t, app=tk.tok("app", "Mail"), action="SEND", source="ax", **kw)


def test_event_validation():
    t = Tokenizer(KEY)
    good = mk_event(1.0, t, object=t.tok("file", "x"))
    good.validate()
    assert Event.from_dict(good.to_dict()) == good
    bad = [
        Event(1.0, "Mail", "SEND", "ax"),
        Event(1.0, t.tok("a", "b"), "DELETE", "ax"),
        Event(1.0, t.tok("a", "b"), "SEND", "Bad Source!"),
        Event(1.0, t.tok("a", "b"), "SEND", "ax", object="/Users/x/secret"),
        Event(1.0, t.tok("a", "b"), "SEND", "ax", value="hello"),
    ]
    for e in bad:
        with pytest.raises(InvalidEvent):
            e.validate()
    assert "SEND" in ACTIONS and len(ACTIONS) == 9


def test_store_roundtrip_and_no_plaintext(tmp_path):
    db = tmp_path / "s.db"
    s = Store(db, BOX)
    tk = Tokenizer(KEY, on_new=s.put_token)
    for i, raw in enumerate(RAW):
        s.append(mk_event(10.0 - i, tk, object=tk.tok("obj", raw),
                          actor=tk.tok("person", raw)))
    evs = s.events(0, 100)
    assert [e.t for e in evs] == sorted(e.t for e in evs)
    assert len(s.events(9.5, 100)) == 1
    assert {v[1] for v in s.load_tokens().values()} >= set(RAW)
    assert oct(db.stat().st_mode & 0o777) == "0o600"
    s.close()
    for f in tmp_path.iterdir():
        data = f.read_bytes()
        for raw in RAW:
            assert raw.encode() not in data, f.name
    s2 = Store(db, BOX)
    assert len(s2.events()) == 3
    s2.close()


def test_store_rejects_invalid_and_wrong_key(tmp_path):
    db = tmp_path / "s.db"
    s = Store(db, BOX)
    with pytest.raises(InvalidEvent):
        s.append(Event(1.0, "Mail", "SEND", "ax"))
    s.append(mk_event(1.0, Tokenizer(KEY)))
    s.put_token("tok_000000000000", "k", "r")
    s.close()
    bad = Store(db, KEY)
    with pytest.raises(nacl.exceptions.CryptoError):
        bad.events()
    with pytest.raises(nacl.exceptions.CryptoError):
        bad.load_tokens()
    bad.close()


@pytest.fixture
def fehome(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    monkeypatch.setenv("FRICTION_ENGINE_NO_TMUTIL", "1")
    return tmp_path


def test_ensure_dirs_ok(fehome, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(fehome / "fe"))
    base = paths.ensure_dirs()
    for d in (base, paths.outbox_dir(), paths.flags_dir(), paths.spool_dir()):
        assert d.is_dir() and (d.stat().st_mode & 0o777) == 0o700


def test_default_data_dir(fehome, monkeypatch):
    monkeypatch.delenv("FRICTION_ENGINE_HOME", raising=False)
    assert str(paths.data_dir()).endswith(
        "Library/Application Support/friction-engine")


@pytest.mark.parametrize("sub", ["brain/x", "Library/Mobile Documents/fe",
                                 "Dropbox/fe", "Google Drive/fe"])
def test_ensure_dirs_refuses_synced(fehome, monkeypatch, sub):
    target = fehome / "home" / sub
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(target))
    with pytest.raises(paths.UnsafeLocation):
        paths.ensure_dirs()
    assert not target.exists()


def test_ensure_dirs_refuses_git_repo(fehome, monkeypatch):
    repo = fehome / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(repo / "data"))
    with pytest.raises(paths.UnsafeLocation):
        paths.ensure_dirs()


def test_tmutil_flag_and_argv(fehome, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(fehome / "fe"))
    with mock.patch("friction_engine.paths.subprocess.run") as run:
        paths.ensure_dirs()
        run.assert_not_called()
        monkeypatch.delenv("FRICTION_ENGINE_NO_TMUTIL")
        base = paths.ensure_dirs()
        assert run.call_args[0][0] == ["tmutil", "addexclusion", str(base)]


def test_is_backup_excluded():
    out = subprocess.CompletedProcess([], 0, stdout="[Excluded]   /x\n")
    with mock.patch("friction_engine.paths.subprocess.run",
                    return_value=out) as run:
        assert paths.is_backup_excluded(Path("/x")) is True
        assert run.call_args[0][0] == ["tmutil", "isexcluded", "/x"]
