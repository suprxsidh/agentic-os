import os
import pytest
from friction_engine.tokens import Tokenizer
from friction_engine.collect_files import FileCollector, dir_shape


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(tmp_path / "fe"))


def mk(tmp_path, **kw):
    root = tmp_path / "w"
    root.mkdir(exist_ok=True)
    tok = Tokenizer(b"k" * 32)
    return root, tok, FileCollector(tok, roots=[root], exclude=[], **kw)


def test_first_poll_silent_then_create(tmp_path):
    root, tok, c = mk(tmp_path)
    (root / "a.txt").write_text("x")
    assert c.poll(1.0) == []
    (root / "b.txt").write_text("y")
    ev = c.poll(2.0)
    assert [e.action for e in ev] == ["CREATE"]
    e = ev[0]
    e.validate()
    assert tok.lookup(e.object) == str(root / "b.txt")
    assert tok.lookup(e.shape) == dir_shape(str(root))


def test_move_across_dirs_and_rename(tmp_path):
    root, tok, c = mk(tmp_path)
    (root / "d1").mkdir()
    (root / "d2").mkdir()
    (root / "d1" / "f.txt").write_text("x")
    c.poll(1.0)
    os.rename(root / "d1" / "f.txt", root / "d2" / "f.txt")
    ev = c.poll(2.0)
    assert [e.action for e in ev] == ["MOVE"]
    assert tok.lookup(ev[0].shape) == dir_shape(str(root / "d1"))
    assert tok.lookup(ev[0].value) == dir_shape(str(root / "d2"))
    os.rename(root / "d2" / "f.txt", root / "d2" / "g.txt")
    ev = c.poll(3.0)
    assert [e.action for e in ev] == ["MOVE"]
    assert tok.lookup(ev[0].object) == str(root / "d2" / "g.txt")
    assert c.poll(4.0) == []


def test_digits_shape():
    assert dir_shape("/a/2026-11/b12") == "/a/{N}-{N}/b{N}"


def test_hidden_git_depth_and_exclude(tmp_path):
    root, tok, c = mk(tmp_path)
    c.exclude = [str(root / "brain")]
    c.poll(1.0)
    for p in [".hid/x", ".git/x", "brain/x", "a/b/c/deep"]:
        (root / p).parent.mkdir(parents=True, exist_ok=True)
        (root / p).write_text("x")
    (root / "a" / "ok").write_text("x")
    ev = c.poll(2.0)
    got = {tok.lookup(e.object) for e in ev}
    assert got == {str(root / "a" / "ok")}


def test_cap(tmp_path):
    root, tok, c = mk(tmp_path, max_files=3)
    for i in range(5):
        (root / f"f{i}").write_text("x")
    assert c.poll(1.0) == []
    assert c.last_error == "too_many_files"
    (root / "new").write_text("x")
    assert c.poll(2.0) == []


def test_kill_and_missing_root(tmp_path):
    from friction_engine import killswitch, paths
    tok = Tokenizer(b"k" * 32)
    c = FileCollector(tok, roots=[tmp_path / "nope"], exclude=[])
    assert c.poll(1.0) == [] and c.poll(2.0) == []
    killswitch.kill(paths.flags_dir(), "t")
    assert c.poll(3.0) == []
