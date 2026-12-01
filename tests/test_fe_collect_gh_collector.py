import json

import pytest

from friction_engine.collect_gh import GhCollector
from friction_engine.tokens import Tokenizer


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("FRICTION_ENGINE_HOME", str(tmp_path / "home"))


def snap(spool, n, requested=(), reviews=(), comments=(), updated="2026-01-01T00:00:00Z"):
    d = {"fetched": float(n), "me": "me", "prs": [{
        "repo": "acme/secretrepo", "number": 5, "updated_at": updated,
        "requested": list(requested),
        "reviews": [{"login": l, "state": "APPROVED", "submitted_at": t} for l, t in reviews],
        "comments": [{"login": l, "at": t} for l, t in comments]}]}
    (spool / f"gh-{n}.json").write_text(json.dumps(d))


def mk(tmp_path):
    spool = tmp_path / "spool"
    spool.mkdir()
    return spool, Tokenizer(b"k" * 32)


def test_first_snapshot_send_and_cleanup(tmp_path):
    spool, tok = mk(tmp_path)
    snap(spool, 100, requested=["bobby"])
    snap(spool, 200, requested=["bobby"])
    c = GhCollector(tok, spool_dir=spool)
    ev = c.poll(300)
    assert [e.action for e in ev] == ["SEND"]
    ev[0].validate()
    assert ev[0].actor == tok.tok("person", "bobby")
    assert not (spool / "gh-100.json").exists()
    assert c.poll(301) == []


def test_receive_and_edit_and_no_raw(tmp_path):
    spool, tok = mk(tmp_path)
    snap(spool, 100, requested=["bobby"])
    c = GhCollector(tok, spool_dir=spool)
    c.poll(150)
    snap(spool, 200, requested=["bobby"], reviews=[("amy", "2026-01-02T00:00:00Z")],
         comments=[("me", "2026-01-02T01:00:00Z")], updated="2026-01-02T01:00:00Z")
    ev = c.poll(250)
    assert [e.action for e in ev] == ["RECEIVE"]
    snap(spool, 300, requested=["bobby"], reviews=[("amy", "2026-01-02T00:00:00Z")],
         updated="2026-01-05T00:00:00Z")
    ev2 = c.poll(350)
    assert [e.action for e in ev2] == ["EDIT"]
    blob = json.dumps([e.to_dict() for e in ev + ev2])
    for raw in ("amy", "bobby", "secretrepo", "acme"):
        assert raw not in blob


def test_missing_and_kill(tmp_path):
    spool, tok = mk(tmp_path)
    c = GhCollector(tok, spool_dir=spool)
    assert c.poll(1) == [] and c.last_error == "no_snapshot"
    snap(spool, 100, requested=["b"])
    from friction_engine import killswitch, paths
    killswitch.kill(paths.flags_dir(), "t")
    assert c.poll(2) == []
