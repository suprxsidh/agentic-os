import hashlib
import json

import pytest

from friction_engine import killswitch, paths
from friction_engine.collect_shell import ShellCollector
from friction_engine.tokens import Tokenizer


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(tmp_path / "fe"))
    (tmp_path / "spool").mkdir()
    return tmp_path


def H(s):
    return hashlib.sha256(s.encode()).hexdigest()


def line(t, cmd="git status", first="git"):
    return json.dumps({"t": t, "h": H(cmd), "c": H(first)}) + "\n"


def test_emits_edit_events(home):
    f = home / "spool" / "shell.jsonl"
    f.write_text(line(1.5) + line(2.5, "ls -la", "ls"))
    tk = Tokenizer(b"k")
    col = ShellCollector(tk, spool_dir=home / "spool")
    evs = col.poll(3.0)
    assert [e.t for e in evs] == [1.5, 2.5]
    for e in evs:
        e.validate()
        assert e.action == "EDIT" and e.source == "shell"
        assert tk.lookup(e.app) == "terminal"
    assert tk.lookup(evs[0].value) == H("git status")
    assert tk.lookup(evs[0].shape) == H("git")


def test_offset_and_partial_line(home):
    f = home / "spool" / "shell.jsonl"
    col = ShellCollector(Tokenizer(b"k"), spool_dir=home / "spool")
    f.write_text(line(1))
    assert len(col.poll(0)) == 1
    assert col.poll(0) == []
    with open(f, "a") as fh:
        fh.write(line(2)[:20])
    assert col.poll(0) == []
    with open(f, "a") as fh:
        fh.write(line(2)[20:])
    assert len(col.poll(0)) == 1


def test_schema_filter_drops_raw_text(home):
    f = home / "spool" / "shell.jsonl"
    good = line(1)
    f.write_text(
        "rm -rf / --secret\n"
        + json.dumps({"t": 1, "h": "git status", "c": H("git")}) + "\n"
        + json.dumps({"t": 1, "h": H("a")[:60], "c": H("g")}) + "\n"
        + json.dumps({"t": 1, "h": H("a"), "c": H("g"), "raw": "x"}) + "\n"
        + json.dumps({"t": "1", "h": H("a"), "c": H("g")}) + "\n"
        + json.dumps({"t": 1, "h": H("a").upper(), "c": H("g")}) + "\n"
        + good)
    tk = Tokenizer(b"k")
    col = ShellCollector(tk, spool_dir=home / "spool")
    evs = col.poll(0)
    assert len(evs) == 1
    assert col.dropped == 6
    assert not any("secret" in r or "git status" in r for r in tk.raw_strings())


def test_truncate_over_1mb(home):
    f = home / "spool" / "shell.jsonl"
    n = 1_000_000 // len(line(1)) + 10
    f.write_text("".join(line(i) for i in range(n)))
    col = ShellCollector(Tokenizer(b"k"), spool_dir=home / "spool")
    assert len(col.poll(0)) == n
    assert f.stat().st_size == 0
    with open(f, "a") as fh:
        fh.write(line(9))
    assert len(col.poll(0)) == 1


def test_missing_file(home):
    col = ShellCollector(Tokenizer(b"k"), spool_dir=home / "none")
    assert col.poll(0) == []
    assert col.last_error == "no_spool"


def test_kill_switch(home):
    f = home / "spool" / "shell.jsonl"
    f.write_text(line(1))
    col = ShellCollector(Tokenizer(b"k"), spool_dir=home / "spool")
    killswitch.kill(paths.flags_dir(), "t")
    assert col.poll(0) == []
    killswitch.clear(paths.flags_dir())
    assert len(col.poll(0)) == 1
