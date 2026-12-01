import re

import pytest

from friction_engine import collect_focus as cf
from friction_engine import killswitch, paths
from friction_engine.collect_focus import FocusCollector, title_shape
from friction_engine.tokens import Tokenizer

TOK = re.compile(r"^tok_[0-9a-f]{12}$")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(tmp_path))
    return tmp_path


def make(monkeypatch, seq):
    """seq: list of (app, title) or Exception, consumed one per poll."""
    it = iter(seq)
    cur = {}

    def nxt():
        v = next(it)
        cur["v"] = v
        if isinstance(v, Exception):
            raise v
        return v

    monkeypatch.setattr(cf, "_read_app", lambda: nxt()[0])
    monkeypatch.setattr(cf, "_read_title", lambda: cur["v"][1])
    return FocusCollector(Tokenizer(b"k" * 32))


def test_shapes():
    assert title_shape("Invoice 1234 - Mail") == title_shape("Invoice 987 - Mail")
    assert title_shape("Invoice 1234 - Mail") == "Invoice {N} - Mail"
    assert title_shape("Fix a1b2c3d4e5 now") == "Fix {ID} now"
    assert title_shape("id 123e4567-e89b-12d3-a456-426614174000") == "id {ID}"
    assert title_shape("From bob@example.com") == "From {E}"
    assert title_shape('Open "secret plan.txt" now') == "Open {Q} now"
    assert title_shape("Don't stop 5") == "Don't stop {N}"
    assert title_shape("Plain") == "Plain"
    assert "1" not in title_shape("a 1 b 22 c 3.5")
    assert title_shape("x" * 500) == "x" * 200


def test_spans_and_dwell(home, monkeypatch):
    c = make(monkeypatch, [("Mail", "Invoice 1234 - Mail"),
                           ("Mail", "Invoice 1234 - Mail"),
                           ("Mail", "Invoice 987 - Mail"),
                           ("Code", "main.py")])
    assert c.poll(100.0) == []
    assert c.poll(110.0) == []
    ev = c.poll(130.0)
    assert len(ev) == 1
    e = ev[0]
    assert (e.action, e.source, e.t, e.dwell) == ("FOCUS", "focus", 100.0, 30.0)
    e.validate()
    ev2 = c.poll(140.0)
    assert ev2[0].t == 130.0 and ev2[0].dwell == 10.0
    assert ev[0].shape == ev2[0].shape
    assert ev[0].object != ev2[0].object


def test_short_span_dropped(home, monkeypatch):
    c = make(monkeypatch, [("A", "x"), ("B", "y"), ("C", "z")])
    c.poll(0.0)
    assert c.poll(0.5) == []
    out = c.poll(3.0)
    assert len(out) == 1 and out[0].dwell == 2.5


def test_no_raw_strings(home, monkeypatch):
    c = make(monkeypatch, [("SecretApp", "Quote \"hidden\" 42"), ("B", None)])
    c.poll(0.0)
    e = c.poll(5.0)[0]
    for k, v in e.to_dict().items():
        if k in ("t", "dwell", "action", "source"):
            continue
        assert v is None or TOK.match(v)
    assert c.tok.lookup(e.shape) == "Quote {Q} {N}"


def test_no_title(home, monkeypatch):
    c = make(monkeypatch, [("A", None), ("B", None)])
    c.poll(0.0)
    e = c.poll(5.0)[0]
    assert e.object is None and e.shape is None
    e.validate()


def test_title_truncated(home, monkeypatch):
    long = "a" * 500
    c = make(monkeypatch, [("A", long), ("B", "x")])
    c.poll(0.0)
    e = c.poll(5.0)[0]
    assert c.tok.lookup(e.object) == "a" * 200


def test_kill_switch(home, monkeypatch):
    c = make(monkeypatch, [("A", "x"), ("B", "y")])
    killswitch.kill(paths.flags_dir(), "test")
    assert c.poll(0.0) == []
    assert c.poll(9.0) == []


def test_permission_failure(home, monkeypatch):
    c = make(monkeypatch, [PermissionError("no_permission")])
    assert c.poll(0.0) == []
    assert c.last_error == "no_permission"


def test_other_failure_no_raw_text(home, monkeypatch):
    c = make(monkeypatch, [RuntimeError("secret title")])
    assert c.poll(0.0) == []
    assert c.last_error == "read_failed"
