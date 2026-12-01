import json
import re
import time
from friction_engine.findings import Finding
from friction_engine.offers import Offers

RAW = "secret-project-name"
TOK = "tok_" + "ab12" * 3


def at(day, hour):
    return time.mktime((2026, 3, day, hour, 0, 0, 0, 0, -1))


class Clk:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def F(prim="open-loop", tokens=(TOK,), score=1.0):
    return Finding(prim, score, tokens=tokens, actions=("SEND",),
                   counts={"gap_hours": 3, "touches": 3})


def mk(tmp_path, t):
    sent = []
    clk = Clk(t)
    return Offers(tmp_path, sent.append, clk), sent, clk


def test_one_live_per_day(tmp_path):
    o, sent, clk = mk(tmp_path, at(3, 10))
    o.handle([F(tokens=("tok_" + "1" * 12,)), F("poll-check", ("tok_" + "2" * 12,))])
    assert len(sent) == 1
    clk.t = at(4, 10)
    o.handle([F(tokens=("tok_" + "3" * 12,))])
    assert len(sent) == 2


def test_repeat_block_7_days(tmp_path):
    o, sent, clk = mk(tmp_path, at(3, 10))
    o.handle([F()])
    clk.t = at(5, 10)
    o.handle([F()])
    assert len(sent) == 1
    clk.t = at(12, 10)
    o.handle([F()])
    assert len(sent) == 2


def test_repeat_block_survives_restart(tmp_path):
    o, sent, clk = mk(tmp_path, at(3, 10))
    o.handle([F()])
    o2, sent2, _ = mk(tmp_path, at(4, 10))
    o2.handle([F()])
    assert sent2 == []


def test_mute_forever(tmp_path):
    o, sent, clk = mk(tmp_path, at(3, 10))
    o.mute(F().key)
    clk.t = at(20, 10)
    o.handle([F()])
    assert sent == []
    o2, s2, _ = mk(tmp_path, at(30, 10))
    o2.handle([F()])
    assert s2 == []


def test_digest_at_19_max_3(tmp_path):
    o, sent, clk = mk(tmp_path, at(3, 10))
    o.handle([F("carry", ("tok_" + str(i) * 12,), score=i) for i in range(1, 6)])
    assert sent == []
    clk.t = at(3, 19)
    o.tick()
    assert len(sent) == 1 and sent[0].startswith("3 ")
    o.tick()
    assert len(sent) == 1
    lines = [json.loads(x) for x in (tmp_path / "offers.jsonl").read_text().splitlines()]
    assert sum(1 for r in lines if r["state"] == "digested") == 3
    assert {"t", "key", "primitive", "score", "payload", "state"} <= set(lines[0])


def test_text_has_no_token_or_raw(tmp_path):
    o, sent, clk = mk(tmp_path, at(3, 10))
    o.handle([F()])
    clk.t = at(3, 20)
    o.handle([F("re-type", (TOK, "tok_" + "9" * 12))])
    o.tick()
    assert sent
    for s in sent:
        assert not re.search(r"tok_[0-9a-f]{12}", s) and RAW not in s
        assert "3" in s or "pattern" in s
    assert "waited about 3 h" in sent[0]


def test_notify_failure_is_swallowed(tmp_path):
    def boom(t):
        raise RuntimeError
    o = Offers(tmp_path, boom, Clk(at(3, 10)))
    o.handle([F()])
